"""Legge i pesi di un .ckpt di PyTorch senza PyTorch e senza eseguire codice.

Un .ckpt è uno zip con un pickle: qui l'unpickler accetta solo le poche funzioni che ricostruiscono
tensori (come torch.load(weights_only=True)); qualunque altra cosa solleva un errore.
"""
from __future__ import annotations

import pickle
import zipfile
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, NamedTuple

import numpy as np

from plak.core import lang

_TIPI = {"FloatStorage": np.dtype("<f4"), "HalfStorage": np.dtype("<f2"), "DoubleStorage": np.dtype("<f8"),
         "LongStorage": np.dtype("<i8"), "IntStorage": np.dtype("<i4"), "BoolStorage": np.dtype("?")}


class _Atteso(NamedTuple):
    """A tensor not read yet: only the wanted ones are."""
    storage: tuple[np.dtype, str]
    offset: int
    size: tuple[int, ...]
    stride: tuple[int, ...]


def _tensore(storage, offset, size, stride, *_):
    return _Atteso(storage, offset, size, stride)


def _leggi_uno(t: _Atteso, dati: Callable[[tuple[np.dtype, str]], np.ndarray]) -> np.ndarray:
    storage, offset, size, stride = dati(t.storage), t.offset, t.size, t.stride
    if not size:
        return storage[offset].copy()
    fine = offset + sum((n - 1) * s for n, s in zip(size, stride)) + 1 if all(size) else offset
    if offset < 0 or any(s < 0 for s in stride) or fine > len(storage):
        raise pickle.UnpicklingError(lang.t("tensor outside its data"))
    v = np.lib.stride_tricks.as_strided(storage[offset:], size, [s * storage.itemsize for s in stride])
    return np.ascontiguousarray(v)


class _Lettore(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
            return _tensore
        if (module, name) == ("collections", "OrderedDict"):
            return OrderedDict
        if module == "torch" and name in _TIPI:
            return _TIPI[name]
        raise pickle.UnpicklingError(lang.t("object not allowed in the weights: {name}", name=f"{module}.{name}"))

    def persistent_load(self, pid):
        _, tipo, chiave, *_ = pid
        return tipo, chiave


def leggi(path: Path | BinaryIO, scegli: Callable[[dict], dict] = lambda stato: stato) -> dict[str, np.ndarray]:
    """`scegli`: from all the names to those that are needed, renamed if need be. The rest is not read, and may even be missing."""
    with zipfile.ZipFile(path) as zf:
        nome = next(n for n in zf.namelist() if n.endswith("/data.pkl"))
        radice = nome.rsplit("/", 1)[0]
        with zf.open(nome) as f:
            stato = _Lettore(f).load()

        @lru_cache(1)           # tensors that share their data come one after the other
        def dati(storage: tuple[np.dtype, str]) -> np.ndarray:
            return np.frombuffer(zf.read(f"{radice}/data/{storage[1]}"), dtype=storage[0])

        for chiave in ("state_dict", "state", "model_state_dict"):
            if isinstance(stato.get(chiave), dict):
                stato = stato[chiave]
        return {k: _leggi_uno(v, dati) for k, v in scegli({k: v for k, v in stato.items() if isinstance(v, _Atteso)}).items()}
