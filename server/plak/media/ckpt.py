"""Legge i pesi di un .ckpt di PyTorch senza PyTorch e senza eseguire codice.

Un .ckpt è uno zip con un pickle: qui l'unpickler accetta solo le poche funzioni che ricostruiscono
tensori (come torch.load(weights_only=True)); qualunque altra cosa solleva un errore.
"""
from __future__ import annotations

import pickle
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np

from plak.core import lang

_TIPI = {"FloatStorage": np.dtype("<f4"), "HalfStorage": np.dtype("<f2"), "DoubleStorage": np.dtype("<f8"),
         "LongStorage": np.dtype("<i8"), "IntStorage": np.dtype("<i4"), "BoolStorage": np.dtype("?")}


def _tensore(storage, offset, size, stride, *_):
    if not size:
        return storage[offset].copy()
    fine = offset + sum((n - 1) * s for n, s in zip(size, stride)) + 1 if all(size) else offset
    if offset < 0 or any(s < 0 for s in stride) or fine > len(storage):
        raise pickle.UnpicklingError(lang.t("tensor outside its data"))
    v = np.lib.stride_tricks.as_strided(storage[offset:], size, [s * storage.itemsize for s in stride])
    return np.ascontiguousarray(v)


class _Lettore(pickle.Unpickler):
    def __init__(self, f, zf: zipfile.ZipFile, radice: str):
        super().__init__(f)
        self._zf, self._radice, self._dati = zf, radice, {}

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
        if chiave not in self._dati:
            self._dati[chiave] = np.frombuffer(self._zf.read(f"{self._radice}/data/{chiave}"), dtype=tipo)
        return self._dati[chiave]


def leggi(path: Path) -> dict[str, np.ndarray]:
    with zipfile.ZipFile(path) as zf:
        nome = next(n for n in zf.namelist() if n.endswith("/data.pkl"))
        with zf.open(nome) as f:
            stato = _Lettore(f, zf, nome.rsplit("/", 1)[0]).load()
    for chiave in ("state_dict", "state", "model_state_dict"):
        if isinstance(stato.get(chiave), dict):
            stato = stato[chiave]
    return {k: v for k, v in stato.items() if isinstance(v, np.ndarray)}
