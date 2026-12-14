"""Running the local models on the CPU (ADR-0012): meanings of passages, and names in text.

Nothing here guesses facts: the first model gives numbers to compare texts with, the second points
at words that look like a person, a company, an address or a date of birth. What is done with that
is always shown to the person first.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from .tokenizer import Tokenizer

THREADS = max(1, min(4, (os.cpu_count() or 2) - 1))
BATCH = 8
LONGEST = 512  # tokens of one passage


def _session(path: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.log_severity_level = 3  # MuPDF-like quiet: no warnings on the console
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class Meanings:
    """bge-m3: one normalised vector per passage; similar meaning, similar direction."""

    def __init__(self, folder: Path):
        self.tokens = Tokenizer(folder / "tokenizer.json")
        self.session = _session(folder / "model.onnx")
        self._inputs = {i.name for i in self.session.get_inputs()}

    def vectors(self, texts: list[str]) -> np.ndarray:
        out = []
        order = sorted(range(len(texts)), key=lambda n: len(texts[n]))  # less padding
        for start in range(0, len(order), BATCH):
            chosen = order[start : start + BATCH]
            encoded = [self.tokens.encode(texts[n], LONGEST) for n in chosen]
            width = max(len(e) for e in encoded)
            ids = np.full((len(encoded), width), 1, np.int64)  # 1: padding
            mask = np.zeros((len(encoded), width), np.int64)
            for row, e in enumerate(encoded):
                ids[row, : len(e)] = e
                mask[row, : len(e)] = 1
            feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            hidden = self.session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
            first = hidden[:, 0].astype(np.float32)  # bge-m3 takes the first token
            first /= np.linalg.norm(first, axis=1, keepdims=True) + 1e-12
            out.extend(zip(chosen, first, strict=True))
        out.sort(key=lambda pair: pair[0])
        return np.stack([v for _, v in out]) if out else np.zeros((0, 1024), np.float32)


LABELS = {"person": "person", "organisation": "organization", "address": "address",
          "birth": "date of birth"}  # fmt: skip
WIDTH = 12  # words in one finding at most
WINDOW, OVERLAP = 220, 30  # words per run of the model, and shared with the next run


class Names:
    """GLiNER multi PII: spans of words that are a person, a company, an address, a birth date."""

    def __init__(self, folder: Path):
        self.tokens = Tokenizer(folder / "tokenizer.json")
        self.session = _session(folder / "model.onnx")

    def find(self, words: list[str], kinds: list[str], threshold: float = 0.5) -> list[dict]:
        """Findings as ``{"kind", "first", "last", "score"}``, word numbers inclusive, no overlaps."""
        found: list[tuple[float, int, int, str]] = []
        start = 0
        while start < len(words):
            part = words[start : start + WINDOW]
            for score, a, b, kind in self._window(part, kinds, threshold):
                found.append((score, a + start, b + start, kind))
            if start + WINDOW >= len(words):
                break
            start += WINDOW - OVERLAP
        found.sort(reverse=True)
        kept: list[tuple[float, int, int, str]] = []
        for item in found:  # the surest first; nothing that overlaps it
            if all(item[2] < k[1] or item[1] > k[2] for k in kept):
                kept.append(item)
        kept.sort(key=lambda k: k[1])
        return [{"kind": k, "first": a, "last": b, "score": round(s, 3)} for s, a, b, k in kept]

    def _window(self, words: list[str], kinds: list[str], threshold: float):
        prompt: list[str] = []
        for kind in kinds:
            prompt += ["<<ENT>>", LABELS[kind]]
        prompt.append("<<SEP>>")
        ids, owners = self.tokens.encode_words(prompt + words)
        ids, owners = ids[: LONGEST - 1] + ids[-1:], owners[: LONGEST - 1] + owners[-1:]
        words_mask = np.zeros((1, len(ids)), np.int64)
        last = None
        for at, owner in enumerate(owners):
            if owner is not None and owner != last and owner >= len(prompt):
                words_mask[0, at] = owner - len(prompt) + 1
            last = owner
        n = int(words_mask.max())  # words that fitted
        if n == 0:
            return []
        spans = np.array([[[i, i + j] for i in range(n) for j in range(WIDTH)]], np.int64)
        span_mask = spans[..., 1] < n
        logits = self.session.run(["logits"], {
            "input_ids": np.array([ids], np.int64), "attention_mask": np.ones((1, len(ids)), np.int64),
            "words_mask": words_mask, "text_lengths": np.array([[n]], np.int64),
            "span_idx": spans * span_mask[..., None], "span_mask": span_mask,
        })[0][0]  # fmt: skip
        sure = 1 / (1 + np.exp(-logits.astype(np.float32)))
        out = []
        for i, j, k in zip(*np.where(sure > threshold), strict=True):
            if i + j < n:
                out.append((float(sure[i, j, k]), int(i), int(i + j), kinds[k]))
        return out


# ---------------------------------------------------------------- writing (ADR-0013)
WRITER_THREADS = max(1, min(8, (os.cpu_count() or 2) - 1))
CHUNK = 64  # prompt tokens per run: the model gives scores for every token it reads
REPEATED = 16  # tokens: a stretch that comes back is a model going round in circles


class Stop(Exception):
    """The person stopped the answer."""


class Writer:
    """Qwen3.5 (a small language model) writing an answer, token by token, greedily.

    The prompt is built from ids: special tokens never come from text, so a document cannot end
    the instructions or speak for the person.
    """

    def __init__(self, folder: Path):
        import onnxruntime as ort

        from .tokenizer import ByteBpe

        options = ort.SessionOptions()
        options.intra_op_num_threads = WRITER_THREADS
        options.log_severity_level = 3

        def session(name: str):
            return ort.InferenceSession(str(folder / name), options,
                                        providers=["CPUExecutionProvider"])  # fmt: skip

        self.tokens = ByteBpe(folder / "tokenizer.json")
        self._embed = session("embed_tokens_q4.onnx")
        self._model = session("decoder_model_merged_q4.onnx")
        self._inputs = {i.name: i for i in self._model.get_inputs()}
        self._outputs = [o.name for o in self._model.get_outputs()]
        t = self.tokens
        self._start, self._end = t.special("<|im_start|>"), t.special("<|im_end|>")
        self._stop = {self._end, t.special("<|endoftext|>")}

    def prompt(self, system: str, user: str) -> list[int]:
        t, newline = self.tokens, self.tokens.encode("\n")
        return [
            self._start, *t.encode("system\n" + system), self._end, *newline,
            self._start, *t.encode("user\n" + user), self._end, *newline,
            self._start, *t.encode("assistant\n"),
            # an empty thought: answer at once, without thinking aloud first
            t.special("<think>"), *t.encode("\n\n"), t.special("</think>"), *t.encode("\n\n"),
        ]  # fmt: skip

    def _empty(self) -> dict[str, np.ndarray]:
        state = {}
        for name, i in self._inputs.items():
            if name.startswith("past"):
                shape = [
                    1 if d == "batch_size" else 0 if isinstance(d, str) else d for d in i.shape
                ]
                state[name] = np.zeros(shape, np.float32)
        return state

    def _read(self, ids: list[int], state: dict, seen: int, stopped) -> tuple[np.ndarray, int]:
        """Feed tokens; the scores of the next token, and how many tokens have been read."""
        scores = None
        for a in range(0, len(ids), CHUNK):
            if stopped():
                raise Stop
            part = np.array([ids[a : a + CHUNK]], np.int64)
            k = part.shape[1]
            feed = dict(state)
            feed["inputs_embeds"] = self._embed.run(None, {"input_ids": part})[0]
            feed["attention_mask"] = np.ones((1, seen + k), np.int64)
            positions = np.arange(seen, seen + k, dtype=np.int64)[None]
            if "position_ids" in self._inputs:
                rank = len(self._inputs["position_ids"].shape)
                feed["position_ids"] = (
                    np.broadcast_to(positions, (3, 1, k)).copy() if rank == 3 else positions
                )
            out = dict(zip(self._outputs, self._model.run(None, feed), strict=True))
            scores = out["logits"][0, -1]
            for name, value in out.items():
                if name.startswith("present"):
                    state[
                        name.replace("present.", "past_key_values.").replace("present_", "past_")
                    ] = value
            seen += k
        return scores, seen

    def write(self, system: str, user: str, most: int, said=lambda _text: None,
              stopped=lambda: False) -> str:  # fmt: skip
        """The answer; ``said(text)`` gets it piece by piece. Raises :class:`Stop`."""
        state = self._empty()
        scores, seen = self._read(self.prompt(system, user), state, 0, stopped)
        out: list[int] = []
        sent = 0  # bytes passed on so far
        stretches: set[tuple[int, ...]] = set()
        while len(out) < most:
            token = int(np.argmax(scores))
            if token in self._stop:
                break
            out.append(token)
            if len(out) >= REPEATED:
                stretch = tuple(out[-REPEATED:])
                if stretch in stretches:
                    del out[-REPEATED:]
                    break
                stretches.add(stretch)
            whole = self.tokens.decode_bytes(out)
            text = whole[sent:].decode("utf-8", "ignore") if _complete(whole) else ""
            if text:
                said(text)
                sent = len(whole)
            scores, seen = self._read([token], state, seen, stopped)
        return self.tokens.decode(out).strip()


def _complete(data: bytes) -> bool:
    """Whether ``data`` does not end in the middle of a UTF-8 character."""
    for back in range(1, min(4, len(data)) + 1):
        b = data[-back]
        if b < 0x80:
            return True
        if b >= 0xC0:  # the first byte of a character: is it all there?
            need = 2 if b < 0xE0 else 3 if b < 0xF0 else 4
            return back >= need
    return True
