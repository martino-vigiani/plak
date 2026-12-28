"""Reads the weights out of a PyTorch file without PyTorch, without running code, and only the pieces asked for.

A training checkpoint holds three times the weights it is worth (what the optimizer remembers): here the tensors are
descriptions until someone reads them, so what is not needed is neither read nor, over the network, downloaded.
"""
from __future__ import annotations

import json
import pickle
import zipfile
from collections import OrderedDict
from typing import BinaryIO, NamedTuple

import numpy as np

_TYPES = {"FloatStorage": "<f4", "DoubleStorage": "<f8", "HalfStorage": "<f2", "LongStorage": "<i8", "IntStorage": "<i4", "BoolStorage": "?"}


class Tensor(NamedTuple):
    dtype: str
    entry: str                                  # where its numbers are inside the file
    offset: int
    shape: tuple[int, ...]
    stride: tuple[int, ...]

    @property
    def span(self) -> tuple[int, int]:
        """First byte and number of bytes, inside the entry."""
        size = np.dtype(self.dtype).itemsize
        reach = 1 + sum((n - 1) * s for n, s in zip(self.shape, self.stride)) if all(self.shape) else 0
        return self.offset * size, reach * size


class _Ignored:
    """Stands in for every class of the training program: it takes anything and does nothing."""
    def __new__(cls, *_, **__):
        return object.__new__(cls)

    def __init__(self, *_, **__):
        pass

    def __setstate__(self, _):
        pass

    def __setitem__(self, _, __):
        pass

    def append(self, _):
        pass

    def extend(self, _):
        pass


def _tensor(storage, offset, shape, stride, *_):
    return Tensor(*storage, offset, tuple(shape), tuple(stride))


class _Reader(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
            return _tensor
        if (module, name) == ("collections", "OrderedDict"):
            return OrderedDict
        return _TYPES[name] if module == "torch" and name in _TYPES else _Ignored

    def persistent_load(self, pid):
        return pid[1], pid[2]


def tensors(file: zipfile.ZipFile, table: str = "state_dict") -> dict[str, Tensor]:
    """Name -> description of every tensor of the model."""
    name = next(n for n in file.namelist() if n.endswith("/data.pkl"))
    with file.open(name) as f:
        found = _Reader(f).load()[table]
    root = name.rsplit("/", 1)[0]
    return {k: v._replace(entry=f"{root}/data/{v.entry}") for k, v in found.items() if isinstance(v, Tensor)}


def read(file: zipfile.ZipFile, t: Tensor) -> np.ndarray:
    first, size = t.span
    with file.open(t.entry) as f:
        f.seek(first)
        flat = np.frombuffer(f.read(size), t.dtype)
    if first < 0 or min(t.stride, default=0) < 0 or flat.nbytes != size:
        raise ValueError("tensor outside its data")
    return np.ascontiguousarray(np.lib.stride_tricks.as_strided(flat, t.shape, [s * flat.itemsize for s in t.stride], writeable=False))


def save(out: BinaryIO, file: zipfile.ZipFile, found: dict[str, Tensor]) -> None:
    """Writes the tensors as a .safetensors in 32 bits, one at a time."""
    found, head, at = {k: t for k, t in found.items() if t.dtype[1] == "f"}, {}, 0
    for k, t in found.items():
        size = 4 * int(np.prod(t.shape, dtype=np.int64))
        head[k] = {"dtype": "F32", "shape": t.shape, "data_offsets": [at, at + size]}
        at += size
    header = json.dumps(head, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 8)
    out.write(len(header).to_bytes(8, "little") + header)
    for t in found.values():
        out.write(read(file, t).astype("<f4").tobytes())
