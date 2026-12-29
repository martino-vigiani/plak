"""Testi compatti per Claude. Nomi e titoli arrivano da terzi: sempre tra “ ”, ripuliti e accorciati."""
from __future__ import annotations

import re


def clean(text: object, limit: int = 80, *, quotes: bool = False) -> str:
    out = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202f\u2066-\u2069]+", " ", str(text or ""))
    out = out.strip() if quotes else re.sub("[»”]", "›", re.sub("[«“]", "‹", out)).strip()
    return out if len(out) <= limit else out[: limit - 1] + "…"


def quote(text: object, limit: int = 80) -> str:
    return f"“{clean(text, limit)}”"


def num(value: float, decimals: int = 1) -> str:
    text = f"{value:.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def db(value: float) -> str:
    return f"{'+' if value > 0 else ''}{num(value)} dB"


SEVERITY = {"alto": "severe", "medio": "medium", "basso": "minor", "grave": "severe", "media": "medium", "lieve": "minor"}  # it


def finding(item: object) -> str:
    """Una segnalazione dell'ascolto: quanto pesa, il fatto, poi il rimedio (`ops` pronte: si applicano con `edit_project`)."""
    if not isinstance(item, dict):
        return clean(item, 300)
    remedy = f" Fix: {item['remedy']}." if item.get("remedy") else ""
    weight = f"[{SEVERITY[item['severity']]}] " if item.get("severity") in SEVERITY else ""
    note = f" ({item['note']})" if item.get("note") else ""
    return clean(f"{weight}{item.get('message') or item.get('text') or item.get('code') or ''}{note}{remedy}", 480)


def clock(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes, rest = divmod(round(seconds, 1), 60)
    return f"{int(minutes)}:{rest:04.1f}".removesuffix(".0")


def pan(value: float) -> str:
    if abs(value) < 0.005:
        return "center"
    return f"{'R' if value > 0 else 'L'}{round(abs(value) * 100)}"
