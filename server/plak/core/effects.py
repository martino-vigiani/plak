"""Parametri degli effetti: valori di partenza e limiti. Gli stessi nomi del contratto."""
from __future__ import annotations

import math
from typing import Any

from .errors import OpError
from .lang import t

# nome: (valore di partenza, minimo, massimo) oppure (valore di partenza, tuple dei valori ammessi)
# Limiti e valori di partenza sono quelli di engine/src/params.rs (un test li confronta).
EFFECTS: dict[str, dict[str, tuple]] = {
    "eq": {
        "lowGain": (0, -48, 24), "lowFreq": (100, 20, 20000),
        "midGain": (0, -48, 24), "midFreq": (1000, 20, 20000), "midQ": (0.8, 0.1, 20),
        "highGain": (0, -48, 24), "highFreq": (8000, 20, 20000),
    },
    "filter": {"mode": ("lp", ("hp", "lp", "bp")), "freq": (1000, 16, 21000), "q": (0.7071, 0.3, 20)},
    "compressor": {
        "threshold": (-18, -80, 0), "ratio": (3, 1, 100), "attackMs": (10, 0.05, 500),
        "releaseMs": (120, 1, 5000), "kneeDb": (6, 0, 40), "makeupDb": (0, -24, 36),
    },
    "saturation": {"drive": (0.3, 0, 1), "mix": (1, 0, 1)},
    "reverb": {
        "space": ("hall", ("room", "hall", "plate", "cathedral")), "mix": (0.25, 0, 1),
        "decay": (2.2, 0.1, 30), "predelayMs": (18, 0, 300), "damping": (0.4, 0, 1),
    },
    "delay": {"timeMs": (375, 1, 4000), "feedback": (0.35, 0, 0.95), "mix": (0.25, 0, 1), "pingpong": (0, 0, 1)},
    "chorus": {"rate": (0.8, 0.01, 10), "depth": (0.5, 0, 1), "mix": (0.5, 0, 1)},
    "tremolo": {"rate": (5, 0.01, 40), "depth": (0.5, 0, 1)},
    "crush": {"bits": (8, 1, 24), "rateHz": (12000, 100, 48000), "mix": (1, 0, 1)},
    "width": {"width": (1, 0, 2)},
    "duck": {"source": ("", None), "amountDb": (8, 0, 60), "attackMs": (5, 0.1, 500), "releaseMs": (180, 1, 5000)},
}

# Ogni spazio ha la sua coda e il suo ritardo naturali.
SPACES: dict[str, dict[str, float]] = {
    "room": {"decay": 0.6, "predelayMs": 3.0}, "hall": {"decay": 2.2, "predelayMs": 18.0},
    "plate": {"decay": 1.7, "predelayMs": 5.0}, "cathedral": {"decay": 6.5, "predelayMs": 32.0},
}


def merge_params(kind: str, current: dict[str, float | str], changes: dict[str, Any]) -> dict[str, float | str]:
    """Parametri di oggi più le modifiche. Cambiando spazio al riverbero, ciò che non era stato
    toccato prende i valori naturali dello spazio nuovo."""
    changes = check_params(kind, changes, fill=False)
    out = {**current, **changes}
    old, new = SPACES.get(str(current.get("space"))), SPACES.get(str(changes.get("space")))
    if kind == "reverb" and old and new:
        out |= {k: v for k, v in new.items() if k not in changes and current.get(k) == old[k]}
    return out


def check_params(kind: str, params: dict[str, Any], *, fill: bool) -> dict[str, float | str]:
    """Controlla nomi, tipi e limiti. Con `fill` aggiunge i valori di partenza mancanti."""
    spec = EFFECTS[kind]
    out: dict[str, float | str] = {k: _plain(v[0]) for k, v in spec.items()} if fill else {}
    for name, value in params.items():
        if name not in spec:
            raise OpError(t("The {kind} effect has no “{name}” parameter. Parameters: {names}", kind=kind, name=name, names=", ".join(spec)))
        out[name] = check_value(kind, name, value)
    if fill and kind == "reverb":
        out |= {k: v for k, v in SPACES[str(out["space"])].items() if k not in params}
    return out


def check_value(kind: str, name: str, value: Any) -> float | str:
    rule = EFFECTS[kind][name]
    if len(rule) == 2:
        if not isinstance(value, str) or (rule[1] and value not in rule[1]):
            if rule[1]:
                raise OpError(t("{kind}.{name} must be one of {values}, not {value}", kind=kind, name=name, values=", ".join(rule[1]), value=repr(value)))
            raise OpError(t("{kind}.{name} must be a track id, not {value}", kind=kind, name=name, value=repr(value)))
        return value
    if isinstance(value, (bool, int, float)) and math.isfinite(value):
        _, low, high = rule
        if low <= value <= high:
            return float(value)
    raise OpError(t("{kind}.{name} must be a number between {low} and {high}, not {value}",
                    kind=kind, name=name, low=f"{rule[1]:g}", high=f"{rule[2]:g}", value=repr(value)))


def _plain(value: Any) -> float | str:
    return value if isinstance(value, str) else float(value)
