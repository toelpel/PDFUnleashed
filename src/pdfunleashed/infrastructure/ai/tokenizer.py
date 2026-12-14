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
