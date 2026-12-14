"""The Unigram tokenizer of SentencePiece models, read from a Hugging Face ``tokenizer.json``.

Both local models (ADR-0012) cut text this way: the precompiled normalisation of SentencePiece
(NFKC with a few more rules), spaces as «▁», then the most likely split into pieces of the
vocabulary (Viterbi). Written here so that no tokenizer library with network code is needed; the
tests compare it with the reference implementation on texts in German, French and Italian.
"""

from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path

SPACE = "▁"
_SPACES = re.compile(" {2,}")


class _CharsMap:
    """SentencePiece's precompiled normalisation: a double-array trie of byte sequences."""

    def __init__(self, blob: bytes):
        (size,) = struct.unpack_from("<I", blob, 0)
        self._units = struct.unpack_from(f"<{size // 4}I", blob, 4)
        self._pool = blob[4 + size :]
        self._cache: dict[str, str | None] = {}

    def _first_prefix(self, key: bytes) -> int | None:
        units = self._units
        pos = 0
        unit = units[pos]
        pos ^= (unit >> 10) << ((unit & (1 << 9)) >> 6)
        for c in key:
            if c == 0:
                return None
            pos ^= c
            unit = units[pos]
            if unit & ((1 << 31) | 0xFF) != c:
                return None
            pos ^= (unit >> 10) << ((unit & (1 << 9)) >> 6)
            if (unit >> 8) & 1:
                return units[pos] & ((1 << 31) - 1)
        return None

    def transform(self, part: str) -> str | None:
        if part in self._cache:
            return self._cache[part]
        at = self._first_prefix(part.encode("utf-8"))
        out = None
        if at is not None:
            end = self._pool.index(b"\0", at)
            out = self._pool[at:end].decode("utf-8")
        self._cache[part] = out
        return out

    def normalize(self, text: str) -> str:
        out = []
        for c in text:
            t = self.transform(c)
            out.append(c if t is None else t)
        return "".join(out)


class Tokenizer:
    """Text or words to token ids, with the special tokens around them."""

    def __init__(self, path: Path):
        spec = json.loads(path.read_text("utf-8"))
        if spec["model"]["type"] != "Unigram":
            raise ValueError("not a Unigram tokenizer")
        self._strip = False
        self._chars: _CharsMap | None = None
        normalizer = spec.get("normalizer") or {}
        for part in normalizer.get("normalizers", [normalizer]):
            match part.get("type"):
                case "Strip":
                    self._strip = True
                case "Precompiled":
                    self._chars = _CharsMap(base64.b64decode(part["precompiled_charsmap"]))
        vocab = spec["model"]["vocab"]
        self.unk = spec["model"]["unk_id"]
        self._ids = {piece: n for n, (piece, _score) in enumerate(vocab)}
        self._scores = [score for _piece, score in vocab]
        self._longest = max(len(piece) for piece, _ in vocab)
        self._unk_score = min(self._scores) - 10.0
        self.special = {a["content"]: a["id"] for a in spec.get("added_tokens", ())}
        single = spec["post_processor"]["single"]
        self.first = self.special[single[0]["SpecialToken"]["id"]]
        self.last = self.special[single[-1]["SpecialToken"]["id"]]

    def _normal(self, text: str) -> str:
        if self._strip:
            text = text.strip()
        if self._chars:
            text = self._chars.normalize(text)
        return _SPACES.sub(" ", text)

    def _pieces(self, word: str) -> list[int]:
        """The best split of one word (starting with «▁») into pieces of the vocabulary."""
        n = len(word)
        best = [0.0] + [float("-inf")] * n
        back: list[tuple[int, int]] = [(0, -1)] * (n + 1)
        ids, scores = self._ids, self._scores
        for end in range(1, n + 1):
            for start in range(max(0, end - self._longest), end):
                if best[start] == float("-inf"):
                    continue
                piece = ids.get(word[start:end])
                if piece is not None:
                    score = best[start] + scores[piece]
                elif end - start == 1:
                    score = best[start] + self._unk_score
                    piece = self.unk
                else:
                    continue
                if score > best[end]:
                    best[end], back[end] = score, (start, piece)
        out: list[int] = []
        at = n
        while at > 0:
            start, piece = back[at]
            if not (piece == self.unk and out and out[-1] == self.unk):
                out.append(piece)  # unknown characters in a row become one unknown token
            at = start
        return out[::-1]

    def _word_ids(self, text: str) -> list[int]:
        text = self._normal(text).replace(" ", SPACE)
        if not text:
            return []
        out: list[int] = []
        for word in re.split(f"(?={SPACE})", SPACE + text if not text.startswith(SPACE) else text):
            if word:
                out.extend(self.special.get(word) or self._pieces(word))
        return out

    def encode(self, text: str, limit: int = 512) -> list[int]:
        """The ids of a text, cut to ``limit`` tokens including the two special ones."""
        return [self.first, *self._word_ids(text)[: limit - 2], self.last]

    def encode_words(self, words: list[str]) -> tuple[list[int], list[int | None]]:
        """The ids of words given one by one, and for each id the word it belongs to."""
        ids, owners = [self.first], [None]
        for n, word in enumerate(words):
            pieces = [self.special[word]] if word in self.special else self._word_ids(word)
            ids.extend(pieces)
            owners.extend([n] * len(pieces))
        return [*ids, self.last], [*owners, None]


# ---------------------------------------------------------------- byte-level BPE (ADR-0013)
def _byte_chars() -> dict[int, str]:
    """GPT-2's map of the 256 bytes to printable characters."""
    shown = [*range(33, 127), *range(161, 173), *range(174, 256)]
    out, extra = {}, 0
    for b in range(256):
        if b in shown:
            out[b] = chr(b)
        else:
            out[b] = chr(256 + extra)
            extra += 1
    return out


_CATEGORIES: dict[str, str] = {}  # "L" -> "a-zA-Z…" as ranges for a character class


def _category(name: str) -> str:
    r"""Python's ``re`` has no ``\p{…}``: the characters of a Unicode category, as ranges."""
    if name not in _CATEGORIES:
        import unicodedata

        ranges: list[list[int]] = []
        for code in range(0x110000):
            if unicodedata.category(chr(code)).startswith(name):
                if ranges and ranges[-1][1] == code - 1:
                    ranges[-1][1] = code
                else:
                    ranges.append([code, code])
        _CATEGORIES[name] = "".join(
            re.escape(chr(a)) if a == b else f"{re.escape(chr(a))}-{re.escape(chr(b))}"
            for a, b in ranges
        )
    return _CATEGORIES[name]


def _python_pattern(pattern: str) -> str:
    r"""A Rust/Oniguruma pattern with ``\p{L}`` and the like, as Python understands it."""
    out, inside, i = [], False, 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            if pattern[i + 1] in "pP" and i + 2 < len(pattern) and pattern[i + 2] == "{":
                end = pattern.index("}", i)
                chars = _category(pattern[i + 3 : end])
                negated = pattern[i + 1] == "P"
                if inside:
                    if negated:
                        raise ValueError(r"\P{…} inside a character class")
                    out.append(chars)
                else:
                    out.append(f"[{'^' if negated else ''}{chars}]")
                i = end + 1
                continue
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if c == "[" and not inside:
            inside = True
        elif c == "]" and inside and out and out[-1] not in ("[", "[^"):
            inside = False
        out.append(c)
        i += 1
    return "".join(out)


class ByteBpe:
    """The byte-level BPE of GPT-style models (Qwen, Phi), read from a ``tokenizer.json``.

    Special tokens are never read from text: a document that contains ``<|im_end|>`` stays text.
    The prompt puts them in by id (:meth:`special`).
    """

    def __init__(self, path: Path):
        import unicodedata

        spec = json.loads(path.read_text("utf-8"))
        model = spec["model"]
        if model["type"] != "BPE":
            raise ValueError("not a BPE tokenizer")
        self._ids: dict[str, int] = model["vocab"]
        self._ranks = {
            tuple(m.split(" ", 1)) if isinstance(m, str) else tuple(m): n
            for n, m in enumerate(model["merges"])
        }
        self._ignore_merges = bool(model.get("ignore_merges"))
        self.specials = {a["content"]: a["id"] for a in spec.get("added_tokens", ())}
        self._tokens = {n: t for t, n in self._ids.items()} | {
            n: t for t, n in self.specials.items()
        }
        normalizer = spec.get("normalizer") or {}
        kinds = [n.get("type") for n in normalizer.get("normalizers", [normalizer])]
        self._nfc = "NFC" in kinds
        if any(k not in (None, "NFC") for k in kinds):
            raise ValueError(f"normalizer not supported: {kinds}")
        self._unicodedata = unicodedata
        pre = spec.get("pre_tokenizer") or {}
        splits = [p for p in pre.get("pretokenizers", [pre]) if p.get("type") == "Split"]
        how = (splits[0].get("behavior"), splits[0].get("invert")) if len(splits) == 1 else None
        if how not in (("Isolated", False), ("Removed", True)):
            raise ValueError("pre-tokenizer not supported")
        self._gaps = how[0] == "Isolated"  # else only what the pattern matches is kept
        self._split = re.compile(_python_pattern(splits[0]["pattern"]["Regex"]))
        self._bytes = _byte_chars()
        self._back = {c: b for b, c in self._bytes.items()}
        self._cache: dict[str, list[int]] = {}
        self._special_ids = set(self.specials.values())

    def special(self, name: str) -> int:
        return self.specials[name]

    def _word(self, word: str) -> list[int]:
        if (hit := self._cache.get(word)) is not None:
            return hit
        if self._ignore_merges and word in self._ids:
            out = [self._ids[word]]
        else:
            parts = list(word)
            ranks = self._ranks
            while len(parts) > 1:
                best, at = None, -1
                for i in range(len(parts) - 1):
                    rank = ranks.get((parts[i], parts[i + 1]))
                    if rank is not None and (best is None or rank < best):
                        best, at = rank, i
                if best is None:
                    break
                parts[at : at + 2] = [parts[at] + parts[at + 1]]
            out = [self._ids[p] for p in parts]
        if len(self._cache) < 100_000:
            self._cache[word] = out
        return out

    def encode(self, text: str) -> list[int]:
        if self._nfc:
            text = self._unicodedata.normalize("NFC", text)
        pieces, at = [], 0
        for m in self._split.finditer(text):
            if m.start() > at and self._gaps:  # what the pattern leaves is a piece of its own
                pieces.append(text[at : m.start()])
            pieces.append(m[0])
            at = m.end()
        if at < len(text) and self._gaps:
            pieces.append(text[at:])
        out: list[int] = []
        for piece in pieces:
            out.extend(self._word("".join(self._bytes[b] for b in piece.encode("utf-8"))))
        return out

    def decode_bytes(self, ids: list[int]) -> bytes:
        """The bytes of tokens; a character may be cut in two between calls."""
        out = bytearray()
        for n in ids:
            if n in self._special_ids:
                continue
            token = self._tokens.get(n, "")
            out.extend(self._back[c] for c in token)
        return bytes(out)

    def decode(self, ids: list[int]) -> str:
        return self.decode_bytes(ids).decode("utf-8", "replace")
