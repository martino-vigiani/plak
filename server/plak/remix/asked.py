"""Ciò che l'utente ha chiesto, scritto come cose che si misurano: si fissa prima di lavorare e si controlla sul risultato finito.

Serve a non perdere la richiesta per strada: il passaggio può essere tecnicamente pulito e non fare ciò che era stato chiesto."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths
from plak.core.errors import PlakError
from plak.core.models import SAMPLE_RATE, Project

from . import blend, hear, joined

# tipo: (campi che servono, campi in più)
KINDS: dict[str, tuple[set[str], set[str]]] = {
    "segue": ({"prima", "poi"}, {"entro"}),
    "si_sente": ({"testo"}, {"da", "a"}),
    "non_si_sente": ({"testo"}, {"da", "a"}),
    "livello": ({"cosa", "da", "a", "come"}, {"almeno"}),
    "insieme": ({"uno", "altro", "da", "a"}, set()),
    "uguale": (set(), {"da", "a", "tracce"}),
    "codice": ({"testo", "codice"}, set()),
}
WAYS = ("cresce", "cala", "tace", "suona", "costante")
SUNG = {"segue", "si_sente", "non_si_sente"}
MOST = 12


class AskedError(PlakError):
    """L'attesa è scritta male: il messaggio dice come correggerla."""


def valid(expects: Any) -> list[dict[str, Any]]:
    if not isinstance(expects, list) or not 0 < len(expects) <= MOST:
        raise AskedError(f"Servono da 1 a {MOST} attese")
    out = []
    for i, e in enumerate(expects, 1):
        if not isinstance(e, dict) or e.get("tipo") not in KINDS:
            raise AskedError(f"Attesa {i}: `tipo` è uno fra {', '.join(KINDS)}")
        need, more = KINDS[e["tipo"]]
        e = {k: v for k, v in e.items() if v not in (None, "")}
        if lost := need - set(e):
            raise AskedError(f"Attesa {i} ({e['tipo']}): manca {', '.join(sorted(lost))}")
        if odd := set(e) - need - more - {"tipo"}:
            raise AskedError(f"Attesa {i} ({e['tipo']}): non conosco {', '.join(sorted(odd))}")
        if e["tipo"] == "livello" and e["come"] not in WAYS:
            raise AskedError(f"Attesa {i}: `come` è uno fra {', '.join(WAYS)}")
        if len(json.dumps(e, ensure_ascii=False)) > 8000:
            raise AskedError(f"Attesa {i}: troppo lunga")
        out.append(e)
    return out


def tell(e: dict[str, Any]) -> str:
    """L'attesa in una frase."""
    span = f" da {e['da']} a {e['a']}" if e.get("da") not in (None, "") and e.get("a") not in (None, "") else ""
    return {
        "segue": lambda: f"dopo «{e['prima']}» attacca subito «{e['poi']}»",
        "si_sente": lambda: f"si sente «{e['testo']}»{span}",
        "non_si_sente": lambda: f"non si sente «{e['testo']}»{span}",
        "livello": lambda: f"{e['cosa']} {e['come']}{span}",
        "insieme": lambda: f"{e['uno']} e {e['altro']} si sentono insieme{span}",
        "uguale": lambda: f"resta com'era: {e.get('tracce') or 'tutto'}{span}",
        "codice": lambda: str(e["testo"]),
    }[e["tipo"]]()


# --- dove sta scritta ---

def _file(pid: str):
    folder = paths.home() / "agent" / "richieste"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{Path(pid).name}.json"


def save(pid: str, data: dict[str, Any]) -> None:
    from plak.core.files import write_atomic

    write_atomic(_file(pid), json.dumps(data, ensure_ascii=False).encode())


def load(store: Any, pid: str) -> dict[str, Any] | None:
    """La richiesta fissata qui; in una variante appena nata vale quella della madre."""
    for _ in range(6):
        try:
            return json.loads(_file(pid).read_text())
        except (OSError, ValueError):
            pass
        try:
            parent = store.get(pid).parent
        except PlakError:
            return None
        if not parent:
            return None
        pid = parent.id
    return None


# --- le misure ---

class Exam:
    """Un controllo: le parti già ascoltate non si riascoltano."""

    def __init__(self, p: Project, render: Callable[..., np.ndarray], *, before: Callable[[], Project | None] = lambda: None,
                 run: Callable[[str], str] | None = None, cancelled: Callable[[], bool] | None = None, listen: Callable[..., dict[str, Any]] | None = None) -> None:
        from plak.mcp.timeline import Grid

        self.p, self.render, self.before, self.run, self.cancelled, self.listen = p, render, before, run, cancelled, listen
        self.grid = Grid(p.json_dict())
        self._heard: dict[tuple[float, float], list[dict[str, Any]]] = {}

    def look(self, e: dict[str, Any]) -> dict[str, Any]:
        """{text, ok, saw}. Un'attesa che non si può misurare non è rispettata, e dice perché."""
        try:
            ok, saw = getattr(self, f"_{e['tipo']}")(e)
        except Exception as exc:
            if not isinstance(exc, PlakError) and type(exc).__name__ != "ToolError":
                raise
            ok, saw = False, str(exc)
        return {"text": tell(e), "ok": bool(ok), "saw": saw[:400]}

    def _at(self, value: Any) -> float:
        return self.grid.time(value)

    def _span(self, e: dict[str, Any]) -> tuple[float, float]:
        a, b = self.grid.span(e.get("da"), e.get("a"))
        a, b = a or 0.0, min(self.p.duration, b if b is not None else self.p.duration)
        if b - a < 0.05:
            raise AskedError(f"il tratto da {a:.2f} a {b:.2f} s è vuoto")
        return a, b

    def _sung(self, a: float, b: float) -> list[dict[str, Any]]:
        key = (round(max(0.0, a), 1), round(min(self.p.duration, b), 1))
        if key not in self._heard:
            self._heard[key] = hear.sung(self.p, *key, None, self.cancelled, self.listen)
        return self._heard[key]

    def _long(self, a: float, b: float) -> list[dict[str, Any]]:
        if b - a > 120:
            raise AskedError("il tratto da riascoltare è troppo lungo: al massimo 2 minuti")
        out: list[dict[str, Any]] = []
        while a < b - 0.05:
            stop = b if b - a <= hear.LONGEST else a + 30
            if stop < b:        # si spezza dove nessuno canta, o quasi
                said = self._sung(a, stop)
                gaps = [w["end"] for w, v in zip(said, said[1:]) if v["start"] - w["end"] > 0.15 and w["end"] > a + 10]
                stop = gaps[-1] + 0.07 if gaps else stop
            out += [w for w in self._sung(a, stop) if not out or w["start"] >= out[-1]["end"] - 0.05]
            a = stop
        return out

    def _segue(self, e: dict[str, Any]) -> tuple[bool, str]:
        within = float(e.get("entro", 1.0))
        spots = [h for h in hear.places(self.p, e["prima"], None, 4) if h["like"] >= hear.SAME]
        if not spots:
            return False, f"nelle voci non c'è «{e['prima']}»"
        said = ""
        for h in spots:
            row = joined.follows(self._sung(h["start"] - 1, h["end"] + within + 4), e["prima"], e["poi"], within)
            if row["ok"]:
                return True, f"a {_clock(row['end'])} finisce la prima, dopo {max(0.0, row['gap']):.2f} s attacca la seconda"
            said = said or f"a {_clock(h['end'])}: {row['why']}. Si sente: «{row['heard'][:200]}»"
        return False, said

    def _si_sente(self, e: dict[str, Any]) -> tuple[bool, str]:
        if "da" in e or "a" in e:
            words = self._long(*self._span(e))
            hit = next(iter(hear.match(words, e["testo"], 1)), None)
            ok = bool(hit and hit["like"] >= hear.SAME)
            return ok, f"a {_clock(hit['start'])}: «{hit['text']}»" if ok else f"lì si sente: «{' '.join(w['text'] for w in words)[:300]}»"
        hit = hear.phrase(self.p, e["testo"], None, self.cancelled, self.listen)
        ok = hit["exact"] and hit["like"] >= hear.SAME
        return ok, f"a {_clock(hit['start'])}: «{hit['text']}»" if ok else f"a {_clock(hit['start'])} dovrebbe esserci ma riascoltando non si capisce"

    def _non_si_sente(self, e: dict[str, Any]) -> tuple[bool, str]:
        spans = [self._span(e)] if "da" in e or "a" in e else [(h["start"] - 1, h["end"] + 1) for h in hear.places(self.p, e["testo"], None, 6) if h["like"] >= 0.75]
        for a, b in spans:
            if (hits := hear.match(self._long(max(0.0, a), min(b, self.p.duration)), e["testo"], 1)) and hits[0]["like"] >= 0.8:
                return False, f"si sente ancora a {_clock(hits[0]['start'])}: «{hits[0]['text']}»"
        return True, "non si sente"

    def _tracks(self, ref: str) -> list[str] | None:
        """Un brano del remix, una o più tracce, o tutto (None)."""
        from plak.mcp import tracks
        from plak.mcp.timeline import fold

        if fold(ref) in ("tutto", "il mix", "mix", "tutto il mix"):
            return None
        if not any(fold(t.name) == fold(ref) for t in self.p.tracks) and blend.songs(self.p):
            try:
                return [t.id for t in blend.group(self.p, ref)]
            except Exception:       # non è il nome di un brano: allora sono tracce
                pass
        data = self.p.json_dict()
        return [tracks.find(data, r.strip())["id"] for r in ref.split(",") if r.strip()]

    def _db(self, ids: list[str] | None, a: float, b: float, step: float) -> np.ndarray:
        audio = self.render(self.p, a, b, track_ids=ids, apply_master=ids is None)
        n = max(1, round(step * SAMPLE_RATE))
        blocks = [audio[i:i + n] for i in range(0, len(audio), n) if len(audio) - i >= n // 2] or [audio]
        return np.array([20 * np.log10(max(1e-5, float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))))) for x in blocks])

    def _livello(self, e: dict[str, Any]) -> tuple[bool, str]:
        a, b = self._span(e)
        db = self._db(self._tracks(str(e["cosa"])), a, b, min(60 / self.p.bpm, (b - a) / 4) if e["come"] in ("tace", "suona") else (b - a) / 8)
        shown = f"da {db[0]:.0f} a {db[-1]:.0f} dB" + (f" (in mezzo {', '.join(f'{x:.0f}' for x in db[1:-1])})" if 2 < len(db) <= 8 else "")
        if e["come"] == "tace":
            return bool(db.max() < -50), "silenzio" if db.max() < -50 else f"si sente fino a {db.max():.0f} dB"
        if e["come"] == "suona":
            share = float(np.mean(db > -45))
            return share >= 0.8, f"si sente per il {share:.0%} del tratto, {np.median(db):.0f} dB"
        if e["come"] == "costante":
            return bool(db.max() - db.min() <= float(e.get("almeno", 4))), shown
        db = np.maximum(db, -60)
        move = float(db[-2:].mean() - db[:2].mean()) * (1 if e["come"] == "cresce" else -1)
        return move >= float(e.get("almeno", 3)), shown

    def _insieme(self, e: dict[str, Any]) -> tuple[bool, str]:
        a, b = self._span(e)
        step = min(60 / self.p.bpm, (b - a) / 4)
        x, y = (self._db(self._tracks(str(e[k])), a, b, step) for k in ("uno", "altro"))
        both = float(np.mean([abs(i - j) < 12 and max(i, j) > -50 for i, j in zip(x, y)]))
        return both >= 0.5, f"si sentono insieme per {both * (b - a):.1f} s su {b - a:.1f}"

    def _uguale(self, e: dict[str, Any]) -> tuple[bool, str]:
        old = self.before()
        if old is None:
            return True, "si confronta quando il lavoro è finito"
        a, b = self._span(e)
        ids = self._tracks(str(e["tracce"])) if e.get("tracce") else None
        if ids and (gone := [i for i in ids if i not in {t.id for t in old.tracks}]):
            raise AskedError(f"{len(gone)} di queste tracce prima non c'erano")
        x, y = (self.render(p, a, min(b, p.duration), track_ids=ids, apply_master=False) for p in (old, self.p))
        n, block = max(len(x), len(y)), SAMPLE_RATE // 4
        x, y = (np.pad(v, ((0, n - len(v)), (0, 0))) for v in (x, y))
        size = lambda v: float(np.sqrt(np.mean(np.square(v, dtype=np.float64)))) if len(v) else 0.0  # noqa: E731
        whole = size(x)
        moved = [a + i / SAMPLE_RATE for i in range(0, n, block) if size(x[i:i + block] - y[i:i + block]) > max(3e-4, 0.03 * whole)]
        return not moved, "identico" if not moved else f"cambia per {len(moved) / 4:.1f} s, da {_clock(moved[0])} a {_clock(moved[-1] + 0.25)}"

    def _codice(self, e: dict[str, Any]) -> tuple[bool, str]:
        if not self.run:
            return False, "qui non si può eseguire"
        text = self.run(str(e["codice"])).strip()
        return text.lower().startswith(("true", "[true")), text


def _clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"
