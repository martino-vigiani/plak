"""Ciò che l'utente ha chiesto, scritto come cose che si misurano: si fissa prima di lavorare e si controlla sul risultato finito.

Serve a non perdere la richiesta per strada: il passaggio può essere tecnicamente pulito e non fare ciò che era stato chiesto."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import lang, paths
from plak.core.errors import PlakError
from plak.core.models import SAMPLE_RATE, Project

from . import blend, hear, joined

# tipo: (campi che servono, campi in più)
KINDS: dict[str, tuple[set[str], set[str]]] = {
    "segue": ({"prima", "poi"}, {"entro"}),
    "si_sente": ({"testo"}, {"da", "a"}),  # it
    "non_si_sente": ({"testo"}, {"da", "a"}),  # it
    "livello": ({"cosa", "da", "a", "come"}, {"almeno"}),  # it
    "insieme": ({"uno", "altro", "da", "a"}, set()),  # it
    "uguale": (set(), {"da", "a", "tracce"}),  # it
    "codice": ({"testo", "codice"}, set()),
}
WAYS = ("cresce", "cala", "tace", "suona", "costante")
SUNG = {"segue", "si_sente", "non_si_sente"}
MOST = 12

# le stesse cose dette in inglese: si accettano, e si salvano coi nomi di qui
ENGLISH_KINDS = {"follows": "segue", "heard": "si_sente", "not_heard": "non_si_sente", "level": "livello", "together": "insieme", "unchanged": "uguale", "same": "uguale", "code": "codice"}
ENGLISH_FIELDS = {"type": "tipo", "after": "prima", "first": "prima", "then": "poi", "within": "entro", "text": "testo", "start": "da", "end": "a", "from": "da", "to": "a",  # it
                  "what": "cosa", "how": "come", "at_least": "almeno", "one": "uno", "other": "altro", "tracks": "tracce", "code": "codice"}  # it
ENGLISH_WAYS = {"rises": "cresce", "falls": "cala", "silent": "tace", "plays": "suona", "steady": "costante"}
# come si scrivono nei messaggi, nella lingua di chi legge
KIND_NAMES = {"segue": lang.mark("follows##expectation"), "si_sente": lang.mark("heard##expectation"), "non_si_sente": lang.mark("not_heard##expectation"),
              "livello": lang.mark("level##expectation"), "insieme": lang.mark("together##expectation"), "uguale": lang.mark("same##expectation"), "codice": lang.mark("code##expectation")}
FIELD_NAMES = {"prima": lang.mark("after##field"), "poi": lang.mark("then##field"), "entro": lang.mark("within##field"), "testo": lang.mark("text##field"), "da": lang.mark("start##field"),  # it
               "a": lang.mark("end##field"), "cosa": lang.mark("what##field"), "come": lang.mark("how##field"), "almeno": lang.mark("at_least##field"), "uno": lang.mark("one##field"),  # it
               "altro": lang.mark("other##field"), "tracce": lang.mark("tracks##field"), "codice": lang.mark("code##field")}  # it
WAY_NAMES = {"cresce": lang.mark("rises##way"), "cala": lang.mark("falls##way"), "tace": lang.mark("silent##way"), "suona": lang.mark("plays##way"), "costante": lang.mark("steady##way")}


class AskedError(PlakError):
    """L'attesa è scritta male: il messaggio dice come correggerla."""


def _inside(e: dict[str, Any]) -> dict[str, Any]:
    """L'attesa coi nomi di qui, se è scritta in inglese."""
    e = {ENGLISH_FIELDS.get(k, k): v for k, v in e.items()}
    for key, names in (("tipo", ENGLISH_KINDS), ("come", ENGLISH_WAYS)):
        if isinstance(e.get(key), str):
            e[key] = names.get(e[key], e[key])
    return e


def _names(fields: set[str]) -> str:
    return ", ".join(sorted(lang.t(FIELD_NAMES[f]) if f in FIELD_NAMES else str(f) for f in fields))


def valid(expects: Any) -> list[dict[str, Any]]:
    if not isinstance(expects, list) or not 0 < len(expects) <= MOST:
        raise AskedError(lang.t("Between 1 and {most} expectations are needed", most=MOST))
    out = []
    for i, e in enumerate(expects, 1):
        e = _inside(e) if isinstance(e, dict) else e
        if not isinstance(e, dict) or e.get("tipo") not in KINDS:
            raise AskedError(lang.t("Expectation {n}: `type` is one of {kinds}", n=i, kinds=", ".join(lang.t(KIND_NAMES[k]) for k in KINDS)))
        need, more = KINDS[e["tipo"]]
        kind = lang.t(KIND_NAMES[e["tipo"]])
        e = {k: v for k, v in e.items() if v not in (None, "")}
        if lost := need - set(e):
            raise AskedError(lang.t("Expectation {n} ({kind}): missing {fields}", n=i, kind=kind, fields=_names(lost)))
        if odd := set(e) - need - more - {"tipo"}:
            raise AskedError(lang.t("Expectation {n} ({kind}): unknown {fields}", n=i, kind=kind, fields=_names(odd)))
        if e["tipo"] == "livello" and e["come"] not in WAYS:
            raise AskedError(lang.t("Expectation {n}: `how` is one of {ways}", n=i, ways=", ".join(lang.t(WAY_NAMES[w]) for w in WAYS)))
        if len(json.dumps(e, ensure_ascii=False)) > 8000:
            raise AskedError(lang.t("Expectation {n}: too long", n=i))
        out.append(e)
    return out


def tell(e: dict[str, Any]) -> str:
    """L'attesa in una frase."""
    span = lang.t(" from {start} to {end}", start=e["da"], end=e["a"]) if e.get("da") not in (None, "") and e.get("a") not in (None, "") else ""  # it
    levels = {"cresce": lang.mark("{what} rises{span}"), "cala": lang.mark("{what} falls{span}"), "tace": lang.mark("{what} goes silent{span}"),
              "suona": lang.mark("{what} plays{span}"), "costante": lang.mark("{what} stays level{span}")}
    return {
        "segue": lambda: lang.t("“{then}” comes in right after “{first}”", first=e["prima"], then=e["poi"]),
        "si_sente": lambda: lang.t("“{text}” is heard{span}", text=e["testo"], span=span),
        "non_si_sente": lambda: lang.t("“{text}” is not heard{span}", text=e["testo"], span=span),
        "livello": lambda: lang.t(levels[e["come"]], what=e["cosa"], span=span),
        "insieme": lambda: lang.t("{one} and {other} are heard together{span}", one=e["uno"], other=e["altro"], span=span),  # it
        "uguale": lambda: lang.t("stays as it was: {what}{span}", what=e.get("tracce") or lang.t("everything##expectation"), span=span),  # it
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
        a, b = self.grid.span(e.get("da"), e.get("a"))  # it
        a, b = a or 0.0, min(self.p.duration, b if b is not None else self.p.duration)
        if b - a < 0.05:
            raise AskedError(lang.t("the stretch from {start} to {end} s is empty", start=f"{a:.2f}", end=f"{b:.2f}"))
        return a, b

    def _sung(self, a: float, b: float) -> list[dict[str, Any]]:
        key = (round(max(0.0, a), 1), round(min(self.p.duration, b), 1))
        if key not in self._heard:
            self._heard[key] = hear.sung(self.p, *key, None, self.cancelled, self.listen)
        return self._heard[key]

    def _long(self, a: float, b: float) -> list[dict[str, Any]]:
        if b - a > 120:
            raise AskedError(lang.t("the stretch to play back is too long: 2 minutes at most"))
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
            return False, lang.t("“{text}” is not in the vocals", text=e["prima"])
        said = ""
        for h in spots:
            row = joined.follows(self._sung(h["start"] - 1, h["end"] + within + 4), e["prima"], e["poi"], within)
            if row["ok"]:
                return True, lang.t("at {time} the first ends, {gap} s later the second comes in", time=_clock(row["end"]), gap=f"{max(0.0, row['gap']):.2f}")
            said = said or lang.t("at {time}: {why}. It plays: “{heard}”", time=_clock(h["end"]), why=row["why"], heard=row["heard"][:200])
        return False, said

    def _si_sente(self, e: dict[str, Any]) -> tuple[bool, str]:
        if "da" in e or "a" in e:  # it
            words = self._long(*self._span(e))
            hit = next(iter(hear.match(words, e["testo"], 1)), None)
            ok = bool(hit and hit["like"] >= hear.SAME)
            return ok, lang.t("at {time}: “{text}”", time=_clock(hit["start"]), text=hit["text"]) if ok else lang.t("what plays there: “{text}”", text=" ".join(w["text"] for w in words)[:300])
        hit = hear.phrase(self.p, e["testo"], None, self.cancelled, self.listen)
        ok = hit["exact"] and hit["like"] >= hear.SAME
        return ok, lang.t("at {time}: “{text}”", time=_clock(hit["start"]), text=hit["text"]) if ok else lang.t("it should be at {time}, but played back it cannot be made out", time=_clock(hit["start"]))

    def _non_si_sente(self, e: dict[str, Any]) -> tuple[bool, str]:
        spans = [self._span(e)] if "da" in e or "a" in e else [(h["start"] - 1, h["end"] + 1) for h in hear.places(self.p, e["testo"], None, 6) if h["like"] >= 0.75]  # it
        for a, b in spans:
            if (hits := hear.match(self._long(max(0.0, a), min(b, self.p.duration)), e["testo"], 1)) and hits[0]["like"] >= 0.8:
                return False, lang.t("still heard at {time}: “{text}”", time=_clock(hits[0]["start"]), text=hits[0]["text"])
        return True, lang.t("not heard")

    def _tracks(self, ref: str) -> list[str] | None:
        """Un brano del remix, una o più tracce, o tutto (None)."""
        from plak.mcp import tracks
        from plak.mcp.timeline import fold

        if fold(ref) in ("tutto", "il mix", "mix", "tutto il mix", "everything", "all", "the mix", "the whole mix", "whole mix", "full mix"):  # it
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
        ends = {"first": f"{db[0]:.0f}", "last": f"{db[-1]:.0f}"}
        shown = lang.t("from {first} to {last} dB (in between {middle})", middle=", ".join(f"{x:.0f}" for x in db[1:-1]), **ends) if 2 < len(db) <= 8 else lang.t("from {first} to {last} dB", **ends)
        if e["come"] == "tace":
            return bool(db.max() < -50), lang.t("silence##measure") if db.max() < -50 else lang.t("heard up to {db} dB", db=f"{db.max():.0f}")
        if e["come"] == "suona":
            share = float(np.mean(db > -45))
            return share >= 0.8, lang.t("heard for {share} of the stretch, {db} dB", share=f"{share:.0%}", db=f"{np.median(db):.0f}")
        if e["come"] == "costante":
            return bool(db.max() - db.min() <= float(e.get("almeno", 4))), shown
        db = np.maximum(db, -60)
        move = float(db[-2:].mean() - db[:2].mean()) * (1 if e["come"] == "cresce" else -1)
        return move >= float(e.get("almeno", 3)), shown

    def _insieme(self, e: dict[str, Any]) -> tuple[bool, str]:
        a, b = self._span(e)
        step = min(60 / self.p.bpm, (b - a) / 4)
        x, y = (self._db(self._tracks(str(e[k])), a, b, step) for k in ("uno", "altro"))  # it
        both = float(np.mean([abs(i - j) < 12 and max(i, j) > -50 for i, j in zip(x, y)]))
        return both >= 0.5, lang.t("heard together for {both} s out of {total}", both=f"{both * (b - a):.1f}", total=f"{b - a:.1f}")

    def _uguale(self, e: dict[str, Any]) -> tuple[bool, str]:
        old = self.before()
        if old is None:
            return True, lang.t("compared once the work is done")
        a, b = self._span(e)
        ids = self._tracks(str(e["tracce"])) if e.get("tracce") else None  # it
        if ids and (gone := [i for i in ids if i not in {t.id for t in old.tracks}]):
            raise AskedError(lang.t("{n} of these tracks did not exist before", n=len(gone)))
        x, y = (self.render(p, a, min(b, p.duration), track_ids=ids, apply_master=False) for p in (old, self.p))
        n, block = max(len(x), len(y)), SAMPLE_RATE // 4
        x, y = (np.pad(v, ((0, n - len(v)), (0, 0))) for v in (x, y))
        size = lambda v: float(np.sqrt(np.mean(np.square(v, dtype=np.float64)))) if len(v) else 0.0  # noqa: E731
        whole = size(x)
        moved = [a + i / SAMPLE_RATE for i in range(0, n, block) if size(x[i:i + block] - y[i:i + block]) > max(3e-4, 0.03 * whole)]
        return not moved, lang.t("identical") if not moved else lang.t("differs for {seconds} s, from {start} to {end}", seconds=f"{len(moved) / 4:.1f}", start=_clock(moved[0]), end=_clock(moved[-1] + 0.25))

    def _codice(self, e: dict[str, Any]) -> tuple[bool, str]:
        if not self.run:
            return False, lang.t("cannot be run here")
        text = self.run(str(e["codice"])).strip()
        return text.lower().startswith(("true", "[true")), text


def _clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"
