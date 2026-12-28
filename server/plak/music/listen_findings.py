"""Da misure a segnalazioni. Pochi avvisi e sicuri: meglio tacere che un falso allarme.

Ogni segnalazione: severity (alto|medio|basso), code, message (il fatto e il momento, in parole di tutti), remedy (misure
e rimedio tecnico, per Claude), start/end in secondi sul brano (o null), ops (operazioni di Plak pronte, quando gli id
sono noti).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import listen_bands as bands
from . import listen_harmony as harmony
from .listen_tracks import FRONT, Track, band_name

ORDER = {"alto": 0, "medio": 1, "basso": 2}
MOST = 8


@dataclass
class Clock:
    """Dai secondi della zona ascoltata a «1:02 (battuta 9)» sul brano."""
    start: float
    length: float
    downbeats: list[float] = field(default_factory=list)     # relativi alla zona, tutti quelli del brano

    def bar(self, t: float) -> int | None:
        if len(self.downbeats) < 2 or t + 0.05 < self.downbeats[0]:
            return None
        return int(np.searchsorted(self.downbeats, t + 0.05, "right"))

    def at(self, t: float) -> str:
        total = int(max(0.0, t + self.start))
        text = f"{total // 60}:{total % 60:02d}"
        bar = self.bar(t)
        return f"{text} (battuta {bar})" if bar else text

    def span(self, a: float, b: float) -> str:
        first, last = self.bar(a), self.bar(max(a, b - 0.1))
        plain = Clock(self.start, self.length)
        text = f"{plain.at(a)}–{plain.at(b)}"
        return f"{text} (battute {first}–{last})" if first else text


def _name(track: Track | dict[str, Any]) -> str:
    text = track.name if isinstance(track, Track) else track["name"]
    return f"«{text[:28]}»"


def _zone(low: float, high: float) -> str:
    middle = (low * high) ** 0.5
    return next(word for top, word in ((150, "nei bassi"), (500, "nei medio-bassi"), (2000, "nei medi"), (5000, "nei medio-acuti"),
                                       (1e9, "negli acuti")) if middle < top)


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _effect(target: str, kind: str, **params: Any) -> dict[str, Any]:
    return {"op": "effect.add", "target": target, "effect": {"type": kind, "params": params}}


class Findings:
    def __init__(self, clock: Clock, master: dict[str, Any] | None):
        self.clock, self.master = clock, master or {}
        self.items: list[dict[str, Any]] = []

    def add(self, severity: str, code: str, message: str, remedy: str = "", start: float | None = None, end: float | None = None,
            ops: list[dict[str, Any]] | None = None) -> None:
        shift = self.clock.start
        self.items.append({
            "severity": severity, "code": code, "message": message[:200], "remedy": remedy[:300],
            "start": None if start is None else round(float(start + shift), 2),
            "end": None if end is None else round(float(end + shift), 2), "ops": ops or [],
        })

    def done(self) -> list[dict[str, Any]]:
        return sorted(self.items, key=lambda f: ORDER[f["severity"]])[:MOST]

    def gain(self, change: float) -> tuple[str, list[dict[str, Any]]]:
        """Il rimedio «volume generale ±N dB», assoluto se si sa quanto vale adesso."""
        now = self.master.get("gainDb")
        if now is None:
            return f"master.update gainDb {change:+.1f} dB rispetto ad ora", []
        value = round(float(np.clip(now + change, -60, 36)), 1)
        return f"master.update gainDb={value}", [{"op": "master.update", "patch": {"gainDb": value}}]

    # --- livello e difetti ------------------------------------------------

    def clipping(self, count: int, first: float) -> None:
        if count < 3:
            return
        text, ops = self.gain(-3.0)
        ops = [*ops, {"op": "master.update", "patch": {"limiter": True}}]
        self.add("alto", "clipping", f"Da {self.clock.at(first)} il suono gracchia: è troppo forte e si taglia.",
                 f"{count} campioni a fondo scala: {text} e limiter=true", first, None, ops)

    def true_peak(self, peak: float | None, when: float) -> None:
        if peak is None or peak <= -0.9:
            return
        ceiling = self.master.get("ceilingDb", -1.0)
        target = -1.0 if not self.master or ceiling > -1.0 or not self.master.get("limiter", True) else round(ceiling - 0.5, 1)
        self.add("alto" if peak > -0.1 else "medio", "truePeak",
                 f"A {self.clock.at(when)} un picco troppo alto: in cuffia senza fili può distorcere.",
                 f"True peak {peak:.1f} dBTP, sopra -1: master.update limiter=true, ceilingDb={target}", when, None,
                 [{"op": "master.update", "patch": {"limiter": True, "ceilingDb": target}}])

    def loudness(self, lufs: float | None, plr: float | None, section: bool) -> None:
        if lufs is None or self.clock.length < 10:
            return
        if lufs > -9:
            text, ops = self.gain(max(-12.0, -14 - lufs))
            self.add("medio", "loud", "Il brano è molto forte: la dinamica si appiattisce.",
                     f"{lufs:.1f} LUFS, lo streaming sta a circa -14: {text}", ops=ops)
        elif lufs < -18 and not section and self.clock.length >= 45:
            text, ops = self.gain(min(12.0, -14 - lufs))
            self.add("medio" if lufs < -23 else "basso", "quiet",
                     "Il brano è piano: accanto agli altri sembrerà debole.",
                     f"{lufs:.1f} LUFS, lo streaming sta a circa -14: {text} (limiter acceso)", ops=ops)
        elif plr is not None and plr < 7 and lufs > -11:
            text, ops = self.gain(-2.0)
            self.add("basso", "squashed", "Il brano suona schiacciato: i colpi non spiccano più.",
                     f"Picchi a {plr:.1f} dB dal volume medio: meno compressor (threshold più alto) o {text}", ops=ops)

    def dc(self, offset: float) -> None:
        if abs(offset) < 0.01:
            return
        self.add("medio", "dc", "Sotto la musica c'è un disturbo che non si sente, ma ruba volume e può fare schiocchi.",
                 f"Componente continua di {offset:+.3f}: effect.add su master: filter mode=hp, freq=20",
                 ops=[_effect("master", "filter", mode="hp", freq=20, q=0.707)])

    def clicks(self, times: list[float], beats: list[float] | None, culprits: dict[float, Track]) -> None:
        if not times:
            return
        if beats and len(times) >= 8:    # tanti e tutti sui movimenti: è un suono voluto
            near = sum(min(abs(t - b) for b in beats) < 0.02 for t in times)
            if near > 0.8 * len(times):
                return
        first = times[0]
        track = culprits.get(first)
        ops, fix = [], "clip.update fadeIn/fadeOut 0.01 sulla clip che comincia o finisce lì"
        if track:
            fix = f"su {_name(track)}: " + fix
            for clip in track.clips:
                for key, edge in (("fadeIn", clip["start"]), ("fadeOut", clip["end"])):
                    if abs(edge - first) < 0.03:
                        ops = [{"op": "clip.update", "trackId": track.id, "clipId": clip["id"], "patch": {key: 0.01}}]
                        fix = f"clip.update su {_name(track)}, clip {clip['id']}: {key}=0.01"
        where = ", ".join(self.clock.at(t) for t in times[:3]) + (f" e altri {len(times) - 3}" if len(times) > 3 else "")
        self.add("medio", "click", f"Si sente uno scatto{f' in {_name(track)}' if track else ''} a {where}.", fix[0].upper() + fix[1:], first, first, ops)

    def silences(self, gaps: list[tuple[float, float]]) -> None:
        long = [g for g in gaps if g[1] - g[0] >= 3]
        if not long:
            return
        a, b = max(long, key=lambda g: g[1] - g[0])
        self.add("basso", "silence", f"Silenzio di {b - a:.0f} secondi, {self.clock.span(a, b)}.",
                 "Se non è voluto: clip.add o clip.duplicate per riempirlo", a, b)

    # --- stereo e timbro ----------------------------------------------------

    def stereo(self, correlation: float | None, bass_loss: float, bass_share: float, worst: float,
               tracks: list[Track]) -> None:
        if bass_loss < -3 and bass_share > -12:
            bad = [t for t in tracks if t.bass_loss_db < -3 and t.bass_share_db > -12]
            track = max(bad, key=lambda t: t.energy.sum(), default=None)
            target, where = (track.id, _name(track)) if track else ("master", "master")
            self.add("medio", "bassPhase", f"Su una cassa sola {f'i bassi di {_name(track)}' if track else 'i bassi'} spariscono, soprattutto a {self.clock.at(worst)}.",
                     f"{bass_loss:.0f} dB in mono: su {where} togli chorus o width>1, oppure effect.add width width=0.3", worst, None,
                     [_effect(target, "width", width=0.3)])
        elif correlation is not None and correlation < -0.3:
            self.add("medio", "phase", "Su una cassa sola, come quella del telefono, il brano quasi sparisce.",
                     f"Canali in controfase (correlazione {correlation:.2f}): togli gli effetti che allargano, o effect.add su master: width width=0.5",
                     ops=[_effect("master", "width", width=0.5)])

    _BAND_WORDS = {
        "sub": ("Il fondo dei bassi è troppo forte", "Manca il fondo dei bassi"),
        "bassi": ("I bassi sono gonfi", "I bassi sono scarichi"),
        "medio-bassi": ("Il suono è impastato, troppo pieno nei medio-bassi", "Il suono è vuoto nei medio-bassi"),
        "medi": ("I medi sono invadenti", "I medi sono scavati"),
        "presenza": ("Il suono è aspro nei medio-acuti", "Il suono è ovattato"),
        "sibilanti": ("Piatti e «s» sono taglienti, in cuffia stancano", "Il suono è chiuso, con pochi acuti"),
        "aria": ("Il suono è troppo brillante", "Manca brillantezza"),
    }
    _BAND_PLAIN = {"sub": "fondo", "bassi": "bassi", "medio-bassi": "medio-bassi", "medi": "medi", "presenza": "medio-acuti",
                   "sibilanti": "acuti", "aria": "brillantezza"}
    _BAND_FIX = {  # parametro di guadagno, parametri fissi
        "sub": ("lowGain", {"lowFreq": 60}), "bassi": ("lowGain", {"lowFreq": 150}),
        "medio-bassi": ("midGain", {"midFreq": 300, "midQ": 0.9}), "medi": ("midGain", {"midFreq": 1000, "midQ": 0.8}),
        "presenza": ("midGain", {"midFreq": 3200, "midQ": 1.0}), "sibilanti": ("midGain", {"midFreq": 6800, "midQ": 1.4}),
        "aria": ("highGain", {"highFreq": 10000}),
    }

    def _eq(self, band: str, excess: float, target: str = "master") -> tuple[str, list[dict[str, Any]]]:
        key, fixed = self._BAND_FIX[band]
        gain = float(-np.sign(excess) * np.clip(round(abs(excess) * 0.5), 2, 6))
        params = {**fixed, key: gain}
        text = ", ".join(f"{k}={v:g}" for k, v in params.items())
        return f"effect.add su {target}: eq {text}", [_effect(target, "eq", **params)]

    def balance(self, off: dict[str, float], genre: str, bright: bool = True) -> None:
        """`bright`: c'è una fonte di acuti (batteria, voce, un mix intero). Un organo o dei tappeti soli non ne hanno."""
        worst = []
        for band in bands.BANDS:
            over, under = bands.limits(band, genre)
            value = off[band.name]
            limit = over if value > 0 else under if bright or band.low < 5000 else None
            if limit is not None and abs(value) > limit:
                worst.append((abs(value) / limit, band.name, value, limit))
        for ratio, name, value, _ in sorted(worst, reverse=True)[:2]:
            fix, ops = self._eq(name, value)
            word = self._BAND_WORDS[name][0 if value > 0 else 1]
            self.add("medio" if ratio > 1.4 else "basso", "balance",
                     f"{word}.", f"{name} {value:+.0f} dB rispetto alla curva «{bands.genre_of(genre)}»: {fix}", ops=ops)

    def against(self, delta_lufs: float | None, delta: dict[str, float]) -> None:
        if delta_lufs is not None and abs(delta_lufs) > 2:
            text, ops = self.gain(-delta_lufs)
            self.add("basso", "referenceLoud", f"È {'più forte' if delta_lufs > 0 else 'più piano'} del riferimento: a volumi diversi il confronto inganna.",
                     f"{delta_lufs:+.1f} LU: {text}", ops=ops)
        worst = sorted(((abs(v), k, v) for k, v in delta.items() if k != "sub" and abs(v) > (7 if k == "aria" else 5)),
                       reverse=True)
        for _, name, value in worst[:2]:
            fix, ops = self._eq(name, value)
            self.add("medio", "reference", f"Rispetto al riferimento ha {'più' if value > 0 else 'meno'} {self._BAND_PLAIN[name]}.", f"{name} {value:+.0f} dB: {fix}", ops=ops)

    def sibilance(self, tracks: list[Track]) -> None:
        for t in tracks:
            if t.sibilance_db is not None and t.sibilance_db > -3:
                fix, ops = self._eq("sibilanti", 8.0, t.id)
                self.add("basso", "sibilance", f"Le «s» di {_name(t)} pungono.",
                         f"Forti quanto le vocali ({t.sibilance_db:+.0f} dB): {fix.replace(t.id, _name(t))}", ops=ops)

    # --- tracce tra loro ----------------------------------------------------

    def masking(self, masks: list) -> None:
        for m in masks[:2]:
            a, b, where = m.target, m.by, band_name(m.low, m.high)
            fact = f"{_name(b)} copre {_name(a)} {_zone(m.low, m.high)}, {self.clock.span(m.start, m.end)}."
            head = f"Tra {where}, {m.share:.0%} dei momenti: "
            if a.role in ("kick", "drums", "bass") and b.role in ("bass", "kick", "drums"):
                target, source = (b, a) if b.role == "bass" else (a, b)
                if a.role == "bass":      # la cassa copre il basso: si scava la cassa
                    centre = round(float(np.sqrt(m.low * m.high)))
                    fix = f"effect.add su {_name(b)}: eq midFreq={centre}, midQ=1, midGain=-4"
                    ops = [_effect(b.id, "eq", midFreq=centre, midQ=1.0, midGain=-4)]
                else:
                    amount = int(np.clip(round(m.excess_db) + 3, 4, 12))
                    fix = f"effect.add su {_name(target)}: duck source={_name(source)}, amountDb={amount}, attackMs=3, releaseMs=150"
                    ops = [_effect(target.id, "duck", source=source.id, amountDb=amount, attackMs=3, releaseMs=150)]
            elif a.role in ("vocals", "lead"):
                fix = f"effect.add su {_name(b)}: duck source={_name(a)}, amountDb=4, attackMs=10, releaseMs=200"
                ops = [_effect(b.id, "duck", source=a.id, amountDb=4, attackMs=10, releaseMs=200)]
            else:
                centre = round(float(np.sqrt(m.low * m.high)))
                fix = f"effect.add su {_name(b)}: eq midFreq={centre}, midQ=0.9, midGain=-4"
                ops = [_effect(b.id, "eq", midFreq=centre, midQ=0.9, midGain=-4)]
            self.add("medio" if a.role in FRONT[:3] or m.share > 0.75 else "basso", "masking",
                     fact, head + fix, m.start, m.end, ops)

    def timing(self, late: list[tuple[Track, float]]) -> None:
        """`late`: tracce spostate rispetto alla griglia e alle altre, in millisecondi."""
        for track, ms in late[:2]:
            shift = -ms / 1000
            ops = []
            for c in track.clips:
                begin = c["start"] + self.clock.start + shift
                if begin >= 0:
                    patch = {"start": round(begin, 4)}
                else:      # non si va prima dell'inizio: si taglia l'attacco della clip
                    patch = {"offset": round(c.get("offset", 0.0) - shift, 4),
                             "duration": round(c["end"] - c["start"] + shift, 4)}
                ops.append({"op": "clip.update", "trackId": track.id, "clipId": c["id"], "patch": patch})
            self.add("medio" if abs(ms) > 45 else "basso", "timing",
                     f"{_name(track)} suona un po' in {'ritardo' if ms > 0 else 'anticipo'} rispetto alle altre.",
                     f"{abs(ms):.0f} ms dalla griglia: clip.update sulle sue clip, start {shift:+.3f} s (se partono da zero: offset)", ops=ops)

    def wrong_key(self, tracks: list[Track], key: str, chords: list[dict[str, Any]], genre: str = "") -> None:
        for t in tracks:
            if t.notes:
                # il basso camminato del jazz si avvicina per semitoni: è il suo mestiere
                self._wrong_notes(t, key, chords, 0.3 if genre == "jazz" and t.role == "bass" else 0.08)
            elif t.chroma is not None:
                prof = harmony.profile(t.chroma)
                if prof is None:
                    continue
                shift, after, now = harmony.best_shift(prof, key)
                if now < 0.62 and after > 0.85 and after - now > 0.25:
                    ops = [{"op": "clip.update", "trackId": t.id, "clipId": c["id"],
                            "patch": {"transpose": c.get("transpose", 0) + shift}} for c in t.clips]
                    self.add("alto", "trackKey", f"{_name(t)} sembra in un'altra tonalità rispetto al brano.",
                             f"In {key} solo il {now:.0%} delle sue note è in scala, spostata di {shift:+d} semitoni il "
                             f"{after:.0%}: clip.update transpose {shift:+d}", ops=ops)

    def _wrong_notes(self, t: Track, key: str, chords: list[dict[str, Any]], limit: float) -> None:
        wrong = harmony.outside(t.info(), key, chords)
        if not wrong or wrong.share < limit or len(wrong.notes) < 2:
            return
        shown = ", ".join(f"{n['name']} a {self.clock.at(n['start'])}" for n in wrong.notes[:3])
        by_clip: dict[str, list[dict[str, Any]]] = {}
        for n in wrong.notes:
            if n.get("clipId") and n.get("id"):
                by_clip.setdefault(n["clipId"], []).append({"id": n["id"], "pitch": n["to"] - n.get("shift", 0)})
        ops = [{"op": "notes.edit", "trackId": t.id, "clipId": clip, "update": update} for clip, update in by_clip.items()]
        swaps = ", ".join(dict.fromkeys(f"{n['name']}→{n['toName']}" for n in wrong.notes[:6]))
        self.add("medio", "outOfKey", f"{_name(t)} ha {_count(len(wrong.notes), 'nota', 'note')} fuori tonalità: {shown}.",
                 f"Fuori da {key}, {wrong.share:.0%} del tempo. Se non sono volute, notes.edit: {swaps}", wrong.notes[0]["start"], wrong.notes[-1]["end"], ops)

    def clashes(self, found: list) -> None:
        for c in found[:2]:
            t, one, two = c.examples[0]
            ops, fix = self._untangle(c)
            self.add("medio", "clash", f"{_name(c.first)} e {_name(c.second)} si urtano a {self.clock.at(t)}: {one} contro {two}.",
                     f"Un semitono, {c.seconds:.1f} s in tutto: {fix}", t, c.examples[-1][0], ops)

    @staticmethod
    def _untangle(c: Any) -> tuple[list[dict[str, Any]], str]:
        """Le note estranee vanno sulla nota dell'accordo più vicina; se non si può dire quale, si abbassa chi accompagna."""
        if c.moves:
            edits: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
            for track, note, to, _ in c.moves:
                edits.setdefault((track["id"], note["clipId"]), {})[note["id"]] = {"id": note["id"], "pitch": to - note.get("shift", 0)}
            ops = [{"op": "notes.edit", "trackId": t, "clipId": clip, "update": list(update.values())} for (t, clip), update in edits.items()]
            swaps = ", ".join(dict.fromkeys(f"{_name(track)} {names}" for track, _, _, names in c.moves[:6]))
            return ops, f"sull'accordo del momento, notes.edit: {swaps}"
        behind = c.first if c.second.get("role") in FRONT else c.second
        if behind.get("gainDb") is None:
            return [], "notes.edit, sposta una delle due su una nota dell'accordo"
        gain = round(behind["gainDb"] - 4, 1)
        return ([{"op": "track.update", "trackId": behind["id"], "patch": {"gainDb": gain}}],
                f"track.update su {_name(behind)}: gainDb={gain}; meglio ancora notes.edit, sposta una delle due su una nota dell'accordo")
