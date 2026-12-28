"""Stands in for the libraries mlx-whisper asks for (half a gigabyte), with the three things it really uses: the tokenizer of
tiktoken, the word alignment that numba compiled, and a progress bar nobody sees. The results are the same, bit for bit.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import types
import unicodedata
from functools import lru_cache

import numpy as np

# The text is matched as a row of classes: L letter, N digit, space, S other blank, O the rest.
_PIECE = re.compile(r" ?L+| ?N+| ?O+|[ S]+(?![^ S])|[ S]+")
_SHORT = re.compile(r"'(?:s|t|re|ve|m|ll|d)")
_BLANK = {*map(chr, (*range(9, 14), 0x85, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000))}


def _class(c: str) -> str:
    if c == " ":
        return c
    if c in _BLANK:
        return "S"
    kind = unicodedata.category(c)[0]
    return kind if kind in "LN" else "O"


class Encoding:
    """The part of tiktoken.Encoding that mlx-whisper uses."""

    def __init__(self, name: str, *, explicit_n_vocab: int, pat_str: str, mergeable_ranks: dict[bytes, int], special_tokens: dict[str, int]):
        self._ranks, self._special = mergeable_ranks, special_tokens
        self._bytes = {v: k for k, v in mergeable_ranks.items()} | {v: k.encode() for k, v in special_tokens.items()}
        self.special_tokens_set = set(special_tokens)
        self.eot_token = special_tokens["<|endoftext|>"]

    def encode_single_token(self, token: str) -> int:
        return self._special[token]

    def decode(self, tokens: list[int]) -> str:
        return b"".join(self._bytes[t] for t in tokens).decode("utf-8", errors="replace")

    def encode(self, text: str) -> list[int]:
        kinds, at, out = "".join(map(_class, text)), 0, []
        while at < len(text):
            end = (_SHORT.match(text, at) or _PIECE.match(kinds, at)).end()
            out += self._merge(text[at:end].encode("utf-8", errors="replace"))
            at = end
        return out

    def _merge(self, word: bytes) -> list[int]:
        parts, never = [bytes([b]) for b in word], len(self._ranks)
        while len(parts) > 1:
            rank, i = min((self._ranks.get(a + b, never), i) for i, (a, b) in enumerate(zip(parts, parts[1:])))
            if rank == never:
                break
            parts[i:i + 2] = [parts[i] + parts[i + 1]]
        return [self._ranks[p] for p in parts]


def dtw(x: np.ndarray) -> np.ndarray:
    """The cheapest path from corner to corner. Cells on one diagonal do not depend on each other: numpy does them together."""
    rows, columns = x.shape
    cost = np.full((rows + 1, columns + 1), np.inf)     # in 64 bits like numba, where 32 would now and then move a word by 20 ms
    trace = np.full((rows + 1, columns + 1), -1, np.int8)
    cost[0, 0] = 0
    for d in range(2, rows + columns + 1):
        i = np.arange(max(1, d - columns), min(rows, d - 1) + 1)
        j = d - i
        both, down, right = cost[i - 1, j - 1], cost[i - 1, j], cost[i, j - 1]
        way = np.where((both < down) & (both < right), 0, np.where((down < both) & (down < right), 1, 2))
        cost[i, j] = x[i - 1, j - 1] + np.choose(way, (both, down, right))
        trace[i, j] = way
    trace[0, :], trace[:, 0] = 2, 1
    i, j, path = rows, columns, []
    while i > 0 or j > 0:
        path.append((i - 1, j - 1))
        way = trace[i, j]
        i, j = i - (way != 2), j - (way != 1)
    return np.array(path)[::-1].T


class _Bar:
    def __init__(self, *_, **__):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def update(self, _):
        pass


@lru_cache(1)
def whisper(folder: str):
    """mlx_whisper, which is in `folder`, without its libraries. Nothing is written there."""
    def nothing(*_, **__):
        raise RuntimeError("the model is read from the disk")

    for name, holds in {"tiktoken": {"Encoding": Encoding}, "tqdm": {"tqdm": _Bar}, "huggingface_hub": {"snapshot_download": nothing},
                        "numba": {"jit": lambda **_: lambda f: f}}.items():
        module = types.ModuleType(name)
        module.__dict__.update(holds)
        sys.modules[name] = module
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("mlx_whisper", f"{folder}/__init__.py", submodule_search_locations=[folder])
    sys.modules["mlx_whisper"] = package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    from mlx_whisper import timing

    timing.dtw = dtw
    return package
