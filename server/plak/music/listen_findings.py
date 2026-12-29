"""Da misure a segnalazioni. Pochi avvisi e sicuri: meglio tacere che un falso allarme.

Ogni segnalazione: severity (alto|medio|basso), code, message (il fatto e il momento, in parole di tutti), remedy (misure
e rimedio tecnico, per Claude), start/end in secondi sul brano (o null), ops (operazioni di Plak pronte, quando gli id
sono noti).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from plak.core.lang import mark, plural, t
from plak.core.models import new_id

from . import listen_bands as bands
from . import listen_harmony as harmony
from . import listen_tuning as tuning
from .listen_late import Late
from .listen_tracks import FRONT, Track, band_name

ORDER = {"alto": 0, "medio": 1, "basso": 2}  # it
MOST = 10
# with the same severity, first what a listener notices first
NOTICED = ("empty", "clipping", "wrongNotes", "trackKey", "outOfTune", "covered", "clash", "hole", "timing", "outOfKey", "click", "masking", "silence", "limiter", "loud")


@dataclass
class Clock:
    """Dai secondi della zona ascoltata a «1:02 (battuta 9)» sul brano."""
    start: float
    length: float
    downbeats: list[float] = field(default_factory=list)     # relativi alla zona, tutti quelli del brano

    def bar(self, sec: float) -> int | None:
        if len(self.downbeats) < 2 or sec + 0.05 < self.downbeats[0]:
            return None
        return int(np.searchsorted(self.downbeats, sec + 0.05, "right"))

    def at(self, sec: float) -> str:
        total = int(max(0.0, sec + self.start))
        text = f"{total // 60}:{total % 60:02d}"
        bar = self.bar(sec)
        return t("{time} (bar {bar})", time=text, bar=bar) if bar else text

    def span(self, a: float, b: float) -> str:
        first, last = self.bar(a), self.bar(max(a, b - 0.1))
        plain = Clock(self.start, self.length)
        text = f"{plain.at(a)}–{plain.at(b)}"
        if first and first == last:
            return t("{time} (bar {bar})", time=text, bar=first)
        return t("{span} (bars {first}–{last})", span=text, first=first, last=last) if first else text


def _name(track: Track | dict[str, Any]) -> str:
    text = track.name if isinstance(track, Track) else track["name"]
    return t("“{name}”", name=text[:28])


def _zone(low: float, high: float) -> str:
    middle = (low * high) ** 0.5
    return t(next(word for top, word in ((150, mark("in the bass")), (500, mark("in the low mids")), (2000, mark("in the mids")),
                                         (5000, mark("in the high mids")), (1e9, mark("in the highs"))) if middle < top))


def _effect(target: str, kind: str, **params: Any) -> dict[str, Any]:
    return {"op": "effect.add", "target": target, "effect": {"type": kind, "params": params}}


class Findings:
    def __init__(self, clock: Clock, master: dict[str, Any] | None):
        self.clock, self.master = clock, master or {}
        self.items: list[dict[str, Any]] = []
        self.left: list[str] = []       # what `done` had no room for

    def add(self, severity: str, code: str, message: str, remedy: str = "", start: float | None = None, end: float | None = None,
            ops: list[dict[str, Any]] | None = None, note: str = "") -> None:
        """`note`: figures for Claude about something that may well be wanted, so without a remedy."""
        shift = self.clock.start
        self.items.append({
            "severity": severity, "code": code, "message": message[:200], "remedy": remedy[:300],
            "start": None if start is None else round(float(start + shift), 2),
            "end": None if end is None else round(float(end + shift), 2), "ops": ops or [],
            **({"note": note} if note else {}),
        })

    def done(self) -> list[dict[str, Any]]:
        place = {code: i for i, code in enumerate(NOTICED)}
        ranked = sorted(self.items, key=lambda f: (ORDER[f["severity"]], place.get(f["code"], len(place))))
        self.left += [f["message"] for f in ranked[MOST:]]
        self._independent(ranked[:MOST])
        return ranked[:MOST]

    @staticmethod
    def _independent(found: list[dict[str, Any]]) -> None:
        """Each fix must work whether or not the others were applied: once a clip is cut, or transposed, what was written for it as it was is no longer good."""
        done: dict[str, set[str]] = {}
        for f in found:
            mine: dict[str, set[str]] = {}
            for op in f["ops"]:
                if clip := op.get("clipId"):
                    mine.setdefault(clip, set()).update(["cut"] if op["op"] == "clip.split" else op.get("patch", {}))
            if any("cut" in what | done[clip] or "transpose" in what & done[clip] for clip, what in mine.items() if clip in done):
                f["ops"] = []
                f["remedy"] = (t("Another fix changes the same clip: apply that one, then listen again for this.") + " " + f["remedy"])[:300]
                continue
            for clip, what in mine.items():
                done.setdefault(clip, set()).update(what)

    def _two(self, found: list, code: str) -> list:
        """The two worst: of the others Claude knows at least how many they are."""
        if len(found) > 2:
            self.left.append(f"{len(found) - 2} more “{code}”.")
        return found[:2]

    def gain(self, change: float) -> tuple[str, list[dict[str, Any]]]:
        """Il rimedio «volume generale ±N dB», assoluto se si sa quanto vale adesso."""
        now = self.master.get("gainDb")
        if now is None:
            return t("master.update gainDb {change:+.1f} dB from where it is now", change=change), []
        value = round(float(np.clip(now + change, -60, 36)), 1)
        return f"master.update gainDb={value}", [{"op": "master.update", "patch": {"gainDb": value}}]

    # --- livello e difetti ------------------------------------------------

    def clipping(self, count: int, first: float) -> None:
        if count < 3:
            return
        text, ops = self.gain(-3.0)
        ops = [*ops, {"op": "master.update", "patch": {"limiter": True}}]
        self.add("alto", "clipping", t("From {time} the sound crackles: it is too loud and clips.", time=self.clock.at(first)),  # it
                 t("{count} samples at full scale: {gain} and limiter=true", count=count, gain=text), first, None, ops)

    def true_peak(self, peak: float | None, when: float) -> None:
        if peak is None or peak <= -0.9:
            return
        ceiling = self.master.get("ceilingDb", -1.0)
        target = -1.0 if not self.master or ceiling > -1.0 or not self.master.get("limiter", True) else round(ceiling - 0.5, 1)
        self.add("alto" if peak > -0.1 else "medio", "truePeak",
                 t("At {time} a peak is too high: wireless headphones may distort it.", time=self.clock.at(when)),
                 t("True peak {peak:.1f} dBTP, above -1: master.update limiter=true, ceilingDb={ceiling}", peak=peak, ceiling=target), when, None,
                 [{"op": "master.update", "patch": {"limiter": True, "ceilingDb": target}}])

    def loudness(self, lufs: float | None, plr: float | None, section: bool, eaten: tuple[float, float] | None = None, original: float | None = None,
                 released: bool = False) -> None:
        """Releases of today sit around -8: loud is a fault only when the dynamics go, and not if the recording was already like that."""
        if lufs is None or self.clock.length < 10:
            return
        # the stems of a loud record add up to more than the record: up to 2.5 dB it is the import, not somebody's choice
        if eaten and eaten[0] >= (2.5 if released else 1.5):
            text, ops = self.gain(-round(eaten[0], 1))
            self.add("medio" if eaten[0] >= 3 else "basso", "limiter", t("The song is pushed hard against the limiter: the hits flatten out."),  # it
                     t("The limiter takes {all:.1f} dB of loudness away, up to {worst:.1f}: {gain}", all=eaten[0], worst=eaten[1], gain=text), ops=ops)
        elif original is not None and lufs < original + 1.5 and lufs > -11:
            return
        elif lufs > (-6.5 if released else -9) and (plr is None or plr < 7):
            text, ops = self.gain(max(-12.0, -14 - lufs))
            self.add("medio", "loud", t("The song is very loud: the dynamics flatten out."),
                     t("{lufs:.1f} LUFS, streaming sits around -14: {gain}", lufs=lufs, gain=text), ops=ops)
        elif lufs < -18 and not section and self.clock.length >= 45:
            text, ops = self.gain(min(12.0, -14 - lufs))
            self.add("medio" if lufs < -23 else "basso", "quiet",  # it
                     t("The song is quiet: next to others it will sound weak."),
                     t("{lufs:.1f} LUFS, streaming sits around -14: {gain} (limiter on)", lufs=lufs, gain=text), ops=ops)
        elif plr is not None and plr < 7 and lufs > -11 and not released:
            text, ops = self.gain(-2.0)
            self.add("basso", "squashed", t("The song sounds squashed: the hits no longer stand out."),  # it
                     t("Peaks {plr:.1f} dB above the average level: less compressor (higher threshold) or {gain}", plr=plr, gain=text), ops=ops)

    def dc(self, offset: float) -> None:
        if abs(offset) < 0.01:
            return
        self.add("medio", "dc", t("Under the music there is an offset you can’t hear, but it wastes headroom and can cause pops."),
                 t("DC offset of {offset:+.3f}: effect.add on master: filter mode=hp, freq=20", offset=offset),
                 ops=[_effect("master", "filter", mode="hp", freq=20, q=0.707)])

    def clicks(self, times: list[float], beats: list[float] | None, culprits: dict[float, Track]) -> None:
        if not times:
            return
        if beats and len(times) >= 8:    # tanti e tutti sui movimenti: è un suono voluto
            near = sum(min(abs(x - b) for b in beats) < 0.02 for x in times)
            if near > 0.8 * len(times):
                return
        first = times[0]
        track = culprits.get(first)
        ops, fix = [], t("clip.update fadeIn/fadeOut 0.01 on the clip that starts or ends there")
        if track:
            fix = t("on {name}: {fix}", name=_name(track), fix=fix)
            for clip in track.clips:
                for key, edge in (("fadeIn", clip["start"]), ("fadeOut", clip["end"])):
                    if abs(edge - first) < 0.03:
                        ops = [{"op": "clip.update", "trackId": track.id, "clipId": clip["id"], "patch": {key: 0.01}}]
                        fix = t("clip.update on {name}, clip {clip}: {key}=0.01", name=_name(track), clip=clip["id"], key=key)
        where = ", ".join(self.clock.at(x) for x in times[:3]) + (t(" and {n} more", n=len(times) - 3) if len(times) > 3 else "")
        heard = t("There is a click in {name} at {where}.", name=_name(track), where=where) if track else t("There is a click at {where}.", where=where)
        self.add("medio", "click", heard, fix[0].upper() + fix[1:], first, first, ops)

    def ticks(self, track: Track, times: list[float], size: float) -> None:
        """Clicks of one track that the others hide from who measures the mix, not from who listens to it."""
        fade = round(float(np.clip(size / 25, 0.005, 0.02)), 3)      # a big jump is still heard at the edge of a short fade
        ops: list[dict[str, Any]] = []
        ends: dict[str, float] = {}
        for x in reversed(times[:8]):      # from the last: a cut leaves the clip its name up to there
            clip = next((c for c in track.clips if c["start"] - 0.03 < x < c["end"] + 0.03), None)
            if not clip:
                continue
            clip = {**clip, "end": ends.get(clip["id"], clip["end"])}
            ends[clip["id"]] = x
            edge = next((key for key, at in (("fadeIn", clip["start"]), ("fadeOut", clip["end"])) if abs(at - x) < 0.03), None)
            ops += [{"op": "clip.update", "trackId": track.id, "clipId": clip["id"], "patch": {edge: fade}}] if edge else self._cut(track, clip, x, x, {}, fade)[0]
        where = ", ".join(self.clock.at(x) for x in times[:3]) + (t(" and {n} more", n=len(times) - 3) if len(times) > 3 else "")
        self.add("basso", "click", t("There is a click in {name} at {where}.", name=_name(track), where=where),  # it
                 t("Its own wave jumps there: a cut with fadeOut and fadeIn {fade} around it, or a fade if a clip starts or ends there", fade=fade), times[0], times[-1], ops)

    def _cut(self, track: Track, clip: dict[str, Any], a: float, b: float, patch: dict[str, Any], fade: float = 0.01) -> tuple[list[dict[str, Any]], bool]:
        """Operations that give `patch` to the part of a clip between `a` and `b` alone, with short fades where it is cut. True: it was cut."""
        ops: list[dict[str, Any]] = []
        here, cut = clip["id"], False
        fades: dict[str, dict[str, Any]] = {}
        for x, wanted in ((a, True), (b, False)) if b > a else ((a, True),):
            if not clip["start"] + 0.1 < x < clip["end"] - 0.1:
                continue
            right = new_id("clip")
            ops.append({"op": "clip.split", "trackId": track.id, "clipId": here, "time": round(float(x + self.clock.start), 4), "newId": right})
            if not track.notes:
                fades.setdefault(here, {})["fadeOut"] = fade
                fades.setdefault(right, {})["fadeIn"] = fade
            here, cut = right if wanted else here, True
        fades.setdefault(here, {}).update(patch)
        return ops + [{"op": "clip.update", "trackId": track.id, "clipId": i, "patch": p} for i, p in fades.items() if p], cut

    def silences(self, gaps: list[tuple[float, float]]) -> None:
        long = [g for g in gaps if g[1] - g[0] >= 3]
        if not long:
            return
        a, b = max(long, key=lambda g: g[1] - g[0])
        self.add("basso", "silence", t("{seconds:.0f} seconds of silence, {span}.", seconds=b - a, span=self.clock.span(a, b)),  # it
                 t("If unintended: clip.add or clip.duplicate to fill it"), a, b)

    # --- stereo e timbro ----------------------------------------------------

    def stereo(self, correlation: float | None, bass_loss: float, bass_share: float, worst: float,
               tracks: list[Track]) -> None:
        if bass_loss < -3 and bass_share > -12:
            bad = [x for x in tracks if x.bass_loss_db < -3 and x.bass_share_db > -12]
            track = max(bad, key=lambda x: x.energy.sum(), default=None)
            target, where = (track.id, _name(track)) if track else ("master", "master")
            gone = (t("On a single speaker the bass of {name} disappears, mostly at {time}.", name=_name(track), time=self.clock.at(worst)) if track
                    else t("On a single speaker the bass disappears, mostly at {time}.", time=self.clock.at(worst)))
            self.add("medio", "bassPhase", gone,
                     t("{loss:.0f} dB in mono: on {where} remove chorus or width>1, or effect.add width width=0.3", loss=bass_loss, where=where), worst, None,
                     [_effect(target, "width", width=0.3)])
        elif correlation is not None and correlation < -0.3:
            self.add("medio", "phase", t("On a single speaker, like a phone’s, the song almost disappears."),
                     t("Channels out of phase (correlation {value:.2f}): remove widening effects, or effect.add on master: width width=0.5",
                       value=correlation),
                     ops=[_effect("master", "width", width=0.5)])

    # keys: the internal band ids of `listen_bands`
    _BAND_WORDS = {   # too much, too little
        "sub": (mark("The very bottom of the bass is too strong."), mark("The very bottom of the bass is missing.")),
        "bassi": (mark("The bass is boomy."), mark("The bass is thin.")),  # it
        "medio-bassi": (mark("The sound is muddy, too full in the low mids."), mark("The sound is hollow in the low mids.")),  # it
        "medi": (mark("The mids are too forward."), mark("The mids are scooped.")),  # it
        "presenza": (mark("The sound is harsh in the high mids."), mark("The sound is muffled.")),  # it
        "sibilanti": (mark("Cymbals and “s” sounds are sharp and tiring on headphones."), mark("The sound is closed, with little top end.")),  # it
        "aria": (mark("The sound is too bright."), mark("The sound lacks sparkle.")),  # it
    }
    _BAND_COMPARED = {   # more than the reference, less than the reference
        "sub": (mark("Compared with the reference, it has more low end."), mark("Compared with the reference, it has less low end.")),
        "bassi": (mark("Compared with the reference, it has more bass."), mark("Compared with the reference, it has less bass.")),  # it
        "medio-bassi": (mark("Compared with the reference, it has more low mids."), mark("Compared with the reference, it has less low mids.")),  # it
        "medi": (mark("Compared with the reference, it has more mids."), mark("Compared with the reference, it has less mids.")),  # it
        "presenza": (mark("Compared with the reference, it has more high mids."), mark("Compared with the reference, it has less high mids.")),  # it
        "sibilanti": (mark("Compared with the reference, it has more highs."), mark("Compared with the reference, it has less highs.")),  # it
        "aria": (mark("Compared with the reference, it has more sparkle."), mark("Compared with the reference, it has less sparkle.")),  # it
    }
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
        return t("effect.add on {target}: eq {params}", target=target, params=text), [_effect(target, "eq", **params)]

    def balance(self, off: dict[str, float], genre: str, bright: bool = True, original: dict[str, float] | None = None, released: bool = False,
                rise: dict[str, float] | None = None, lacking: bool = False) -> None:
        """`bright`: c'è una fonte di acuti (batteria, voce, un mix intero). Un organo o dei tappeti soli non ne hanno.
        `original`: how far the imported recording was from the same curve. Only what was added to it counts.
        `rise`: each band against the recording in itself: without the vocals the bass weighs more, and nobody has touched it. `lacking`: an instrument of the recording is off."""
        worst = []
        change = {k: v - original[k] for k, v in off.items()} if original is not None else {}
        for band in bands.BANDS:
            over, under = bands.limits(band, genre, released and original is None)
            value = off[band.name]
            if original is not None:
                added = change[band.name]
                if added * np.sign(value) < 4 or (value < 0 and lacking) or (rise is not None and rise[band.name] * np.sign(value) < 3):
                    continue
                if rise is not None:
                    change[band.name] = min(added, rise[band.name], key=abs)
                if abs(added) >= 6:       # a change this big is heard before the curve says so
                    over, under = 0.7 * over, under and 0.7 * under
            limit = over if value > 0 else under if bright or band.low < 5000 else None
            if limit is not None and abs(value) > limit:
                worst.append((abs(value) / limit, band.name, value, limit))
        for ratio, name, value, _ in sorted(worst, reverse=True)[:2]:
            fix, ops = self._eq(name, value if original is None else change[name])
            curve = bands.genre_of(genre)
            fact = (t("{band} {change:+.0f} dB against the “{curve}” curve: {fix}", band=t(bands.LABELS[name]), change=value,
                      curve=t(bands.CURVES.get(curve, curve)), fix=fix) if original is None else
                    t("{band} {change:+.0f} dB against the original recording: {fix}", band=t(bands.LABELS[name]), change=change[name], fix=fix))
            self.add("medio" if ratio > 1.4 else "basso", "balance", t(self._BAND_WORDS[name][0 if value > 0 else 1]), fact, ops=ops)  # it

    def against(self, delta_lufs: float | None, delta: dict[str, float]) -> None:
        if delta_lufs is not None and abs(delta_lufs) > 2:
            text, ops = self.gain(-delta_lufs)
            louder = (t("It is louder than the reference: different levels make the comparison misleading.") if delta_lufs > 0
                      else t("It is quieter than the reference: different levels make the comparison misleading."))
            self.add("basso", "referenceLoud", louder,  # it
                     f"{delta_lufs:+.1f} LU: {text}", ops=ops)
        worst = sorted(((abs(v), k, v) for k, v in delta.items() if k != "sub" and abs(v) > (7 if k == "aria" else 5)),
                       reverse=True)
        for _, name, value in worst[:2]:
            fix, ops = self._eq(name, value)
            self.add("medio", "reference", t(self._BAND_COMPARED[name][0 if value > 0 else 1]), f"{t(bands.LABELS[name])} {value:+.0f} dB: {fix}", ops=ops)

    def sibilance(self, tracks: list[Track]) -> None:
        for track in tracks:
            if track.sibilance_db is not None and track.sibilance_db > -3:
                fix, ops = self._eq("sibilanti", 8.0, track.id)  # it
                self.add("basso", "sibilance", t("The “s” sounds of {name} sting.", name=_name(track)),  # it
                         t("As loud as the vowels ({level:+.0f} dB): {fix}", level=track.sibilance_db, fix=fix.replace(track.id, _name(track))), ops=ops)

    # --- tracce tra loro ----------------------------------------------------

    def covered(self, found: list) -> None:
        for c in self._two(found, "covered"):
            usual = f", {c.usual:+.0f} in the original" if c.original else f", {c.usual:+.0f} usually in this song" if c.usual is not None and c.usual > c.db + 2 else ""
            self.add("medio", "covered", t("The backing as a whole covers the vocals, {span}.", span=self.clock.span(c.start, c.end)),  # it
                     start=c.start, end=c.end, note=f"vocals {c.db:+.0f} dB against it{usual}; loudest there: {', '.join(f'“{x.name[:28]}”' for x in c.by)}; fine if meant")

    def holes(self, found: list, bar: float) -> None:
        for h in self._two(found, "hole"):
            span = self.clock.span(h.start, h.end)
            heard = (t("The backing almost disappears just as {name} comes in, {span}.", name=_name(h.enters), span=span) if h.enters
                     else t("The backing almost disappears, {span}.", span=span))
            gone = f"; stops: {', '.join(f'“{x.name[:28]}”' for x in h.gone[:4])}" if h.gone else ""
            self.add("medio" if h.enters else "basso", "hole", heard, start=h.start, end=h.end,  # it
                     note=f"-{h.db:.0f} dB for {(n := max(1, round((h.end - h.start) / bar)))} bar{"s" if n > 1 else ""}{gone}; tell the user if they did not ask for it")

    def masking(self, masks: list) -> None:
        for m in masks[:2]:
            a, b, where = m.target, m.by, band_name(m.low, m.high, local=True)
            fact = t("{by} covers {target} {zone}, {span}.", by=_name(b), target=_name(a), zone=_zone(m.low, m.high),
                     span=self.clock.span(m.start, m.end))
            if a.role in ("kick", "drums", "bass") and b.role in ("bass", "kick", "drums"):
                target, source = (b, a) if b.role == "bass" else (a, b)
                if a.role == "bass":      # la cassa copre il basso: si scava la cassa
                    centre = round(float(np.sqrt(m.low * m.high)))
                    fix = t("effect.add on {name}: eq midFreq={centre}, midQ=1, midGain=-4", name=_name(b), centre=centre)
                    ops = [_effect(b.id, "eq", midFreq=centre, midQ=1.0, midGain=-4)]
                else:
                    amount = int(np.clip(round(m.excess_db) + 3, 4, 12))
                    fix = t("effect.add on {name}: duck source={source}, amountDb={amount}, attackMs=3, releaseMs=150",
                            name=_name(target), source=_name(source), amount=amount)
                    ops = [_effect(target.id, "duck", source=source.id, amountDb=amount, attackMs=3, releaseMs=150)]
            elif a.role in ("vocals", "lead"):
                fix = t("effect.add on {name}: duck source={source}, amountDb=4, attackMs=10, releaseMs=200", name=_name(b), source=_name(a))
                ops = [_effect(b.id, "duck", source=a.id, amountDb=4, attackMs=10, releaseMs=200)]
            else:
                centre = round(float(np.sqrt(m.low * m.high)))
                fix = t("effect.add on {name}: eq midFreq={centre}, midQ=0.9, midGain=-4", name=_name(b), centre=centre)
                ops = [_effect(b.id, "eq", midFreq=centre, midQ=0.9, midGain=-4)]
            self.add("medio" if a.role in FRONT[:3] or m.share > 0.75 else "basso", "masking",  # it
                     fact, t("In {band}, {share:.0%} of the moments: {fix}", band=where, share=m.share, fix=fix), m.start, m.end, ops)

    def late(self, found: list[Late], names: dict[str, Track], section: bool) -> None:
        """Parts out of time for a stretch, or all along."""
        for f in found[:3]:
            name = _name(names[f.id])
            if f.other is not None:      # half a beat apart both fit: moving it is a guess until it is heard
                self.add("medio", "timing", t("{name} never lands together with the others.", name=name),
                         t("{ms:+.0f} ms late or {other:+.0f} ms (minus = early), all along: its chords must change with those of the others. Try the one that fits on a copy: clip.update start of all its clips, or listen to more of the song",
                           ms=f.ms, other=f.other))
                continue
            where = t(" and ").join(self.clock.span(a - f.ms / 1000, b - f.ms / 1000) for a, b in f.heard[:2])      # the bars it belongs to
            said = (t("{name} plays late at {where}.", name=name, where=where) if f.ms > 0 else t("{name} plays early at {where}.", name=name, where=where))
            s = self.clock.start
            spans = [(max(a + s, min(f.ms / 1000, h + s)), b + s) for (a, b), (h, _) in zip(f.spans, f.heard)]      # nothing goes before the song begins
            moves = ", then ".join(f"start={a:.3f} end={b:.3f} to={max(0.0, a - f.ms / 1000):.3f}" for a, b in spans[:3])
            like = t(", while at {span} it is in time", span=self.clock.span(*f.like)) if f.like else ""
            beyond = section and (f.heard[0][0] < 2 or f.heard[-1][1] > self.clock.length - 2)
            self.add("alto" if abs(f.ms) >= 85 else "medio", "timing", said,
                     t("{ms:.0f} ms off the others{like}. edit_clips track={id} action=move {moves}", ms=abs(f.ms), like=like, id=f.id, moves=moves) + (t(". It may go on outside this stretch: listen to all of it first") if beyond else ""),
                     f.heard[0][0], f.heard[-1][1])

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
            early = (t("{name} plays a bit late compared with the others.", name=_name(track)) if ms > 0
                     else t("{name} plays a bit early compared with the others.", name=_name(track)))
            self.add("medio" if abs(ms) > 45 else "basso", "timing", early,  # it
                     t("{ms:.0f} ms off the grid: clip.update on its clips, start {shift:+.3f} s (if they start at zero: offset)",
                       ms=abs(ms), shift=shift), ops=ops)

    def _moved(self, off: tuning.Off) -> tuple[list[dict[str, Any]], bool]:
        """Operations that bring a part back with the others, only where it is out. True: the clips are cut."""
        track, ops, cut = off.track, [], False
        for c in track.clips:
            end = c["end"]
            for start, stop in [(c["start"], end)] if self._whole(off) else reversed(off.spans):      # from the last: a cut leaves the clip its name up to there
                # a note played a hair early belongs to its bar
                a, b = (start, stop) if self._whole(off) else (max(c["start"], start - 0.03), min(end, stop - 0.03))
                if b - a > 0.1:
                    more, here = self._cut(track, {**c, "end": end}, a, b, {"transpose": round(c.get("transpose", 0) + off.shift, 2)})
                    ops, cut, end = ops + more, cut or here, a
        return ops, cut

    def _whole(self, off: tuning.Off) -> bool:
        """The part is out from its first note to its last. Of a clip that goes on outside the stretch nobody has heard the rest."""
        return off.always and all(c["start"] > -0.1 and c["end"] < self.clock.length + 0.1 for c in off.track.clips)

    def _where(self, off: tuning.Off) -> str:
        if self._whole(off):
            return t("wherever it plays")
        return ", ".join(self.clock.span(a, b) for a, b in off.spans[:3]) + (t(" and {n} more", n=len(off.spans) - 3) if len(off.spans) > 3 else "")

    def untuned(self, found: list[tuning.Off]) -> None:
        for off in found:
            track, cents = off.track, round(-100 * off.shift)
            fact = t("{name} is out of tune with the others, {where}.", name=_name(track), where=self._where(off))
            severity = "alto" if abs(cents) >= 35 else "medio"  # it
            if track.notes is not None:
                self.add(severity, "outOfTune", fact, t("{cents:+d} cents from them, and notes only move by semitones: another instrument, or its own tuning", cents=cents), off.start, off.end)
                continue
            ops, cut = self._moved(off)
            fix = t("clip.split at its edges, then clip.update transpose {shift:+.2f}", shift=off.shift) if cut else t("clip.update transpose {shift:+.2f} on its clips", shift=off.shift)
            self.add(severity, "outOfTune", fact, t("{cents:+d} cents from them: {fix}", cents=cents, fix=fix), off.start, off.end, ops)

    def wrong_notes(self, found: list[tuning.Off]) -> None:
        for off in found:
            track, shift = off.track, int(off.shift)
            name, where = _name(track), self._where(off)
            fact = (t("{name} plays a semitone too high, {where}: it clashes with the others.", name=name, where=where) if shift == -1
                    else t("{name} plays a semitone too low, {where}: it clashes with the others.", name=name, where=where) if shift == 1
                    else t("{name} plays in another key from the others, {where}.", name=name, where=where))
            if track.notes is not None:
                by_clip: dict[str, list[dict[str, Any]]] = {}
                for n in track.notes:
                    if n.get("id") and n.get("clipId") and (self._whole(off) or any(a - 0.05 <= n["start"] < b - 0.05 for a, b in off.spans)):
                        by_clip.setdefault(n["clipId"], []).append({"id": n["id"], "pitch": n["pitch"] + shift - n.get("shift", 0)})
                ops = [{"op": "notes.edit", "trackId": track.id, "clipId": clip, "update": update} for clip, update in by_clip.items()]
                fix = t("notes.edit, every note there {shift:+d}", shift=shift)
            else:
                ops, cut = self._moved(off)
                fix = t("clip.split at its edges, then clip.update transpose {shift:+d}", shift=shift) if cut else t("clip.update transpose {shift:+d} on its clips", shift=shift)
            self.add("alto", "wrongNotes", fact, t("Its notes sit on those of the others once moved by {shift:+d} semitones: {fix}", shift=shift, fix=fix), off.start, off.end, ops)  # it

    @staticmethod
    def elsewhere(track: Track, key: str) -> tuple[int, float, float] | None:
        """(semitones, share in the key once moved, share now) of an audio track in another key from beginning to end."""
        if track.settled or track.chroma is None or (prof := harmony.profile(track.chroma)) is None:
            return None
        still, share = harmony.held(track.chroma)
        if still < 3.3 or (track.role == "vocals" and (share < 0.35 or still < 6)):      # it hardly plays, or it is rapped or spoken: no key to speak of
            return None
        shift, after, now = harmony.best_shift(prof, key)
        return (shift, after, now) if now < 0.62 and after > 0.85 and after - now > 0.25 else None

    def wrong_key(self, tracks: list[Track], key: str, chords: list[dict[str, Any]], genre: str = "") -> None:
        for track in tracks:
            if track.notes:
                # il basso camminato del jazz si avvicina per semitoni: è il suo mestiere
                self._wrong_notes(track, key, chords, 0.3 if genre == "jazz" and track.role == "bass" else 0.08)
            elif moved := self.elsewhere(track, key):
                shift, after, now = moved
                ops = [{"op": "clip.update", "trackId": track.id, "clipId": c["id"],
                        "patch": {"transpose": c.get("transpose", 0) + shift}} for c in track.clips]
                self.add("alto", "trackKey", t("{name} seems to be in a different key from the song.", name=_name(track)),
                         t("In {key} only {now:.0%} of its notes are in the scale, shifted by {shift:+d} semitones {after:.0%}: "
                           "clip.update transpose {shift:+d}", key=key, now=now, shift=shift, after=after), ops=ops)

    def _wrong_notes(self, track: Track, key: str, chords: list[dict[str, Any]], limit: float) -> None:
        wrong = harmony.outside(track.info(), key, chords)
        if not wrong or wrong.share < limit or len(wrong.notes) < 2:
            return
        shown = ", ".join(t("{note} at {time}", note=n["name"], time=self.clock.at(n["start"])) for n in wrong.notes[:3])
        by_clip: dict[str, list[dict[str, Any]]] = {}
        for n in wrong.notes:
            if n.get("clipId") and n.get("id"):
                by_clip.setdefault(n["clipId"], []).append({"id": n["id"], "pitch": n["to"] - n.get("shift", 0)})
        ops = [{"op": "notes.edit", "trackId": track.id, "clipId": clip, "update": update} for clip, update in by_clip.items()]
        swaps = ", ".join(dict.fromkeys(f"{n['name']}→{n['toName']}" for n in wrong.notes[:6]))
        count = plural(len(wrong.notes), "{n} note", "{n} notes")
        self.add("medio", "outOfKey", t("{name} has {notes} out of key: {shown}.", name=_name(track), notes=count, shown=shown),
                 t("Outside {key}, {share:.0%} of the time. If unintended, notes.edit: {swaps}", key=key, share=wrong.share, swaps=swaps),
                 wrong.notes[0]["start"], wrong.notes[-1]["end"], ops)

    def clashes(self, found: list) -> None:
        for c in self._two(found, "clash"):
            when, one, two = max(c.examples, key=lambda x: x[3])[:3]
            places = list(dict.fromkeys(self.clock.at(x[0]) for x in c.examples))
            ops, fix = self._untangle(c)
            self.add("alto" if c.lasting >= 2 else "medio", "clash",  # it
                     t("{first} and {second} clash at {time}: {one} against {two}.", first=_name(c.first),
                       second=_name(c.second), time=self.clock.at(when), one=one, two=two),
                     t("A semitone, {seconds:.1f} s in all, at {places}: {fix}", seconds=c.lasting, places=", ".join(places[:4]) + (" …" if len(places) > 4 else ""), fix=fix),
                     when, c.examples[-1][0], ops)

    @staticmethod
    def _untangle(c: Any) -> tuple[list[dict[str, Any]], str]:
        """Le note estranee vanno sulla nota dell'accordo più vicina; se non si può dire quale, si abbassa chi accompagna."""
        if c.moves:
            edits: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
            for track, note, to, _ in c.moves:
                edits.setdefault((track["id"], note["clipId"]), {})[note["id"]] = {"id": note["id"], "pitch": to - note.get("shift", 0)}
            ops = [{"op": "notes.edit", "trackId": track_id, "clipId": clip, "update": list(update.values())}
                   for (track_id, clip), update in edits.items()]
            swaps = ", ".join(dict.fromkeys(f"{_name(track)} {names}" for track, _, _, names in c.moves[:6]))
            return ops, t("onto the chord of the moment, notes.edit: {swaps}", swaps=swaps)
        behind = c.first if c.second.get("role") in FRONT else c.second
        if behind.get("gainDb") is None:
            return [], t("notes.edit, move one of the two onto a chord note")
        gain = round(behind["gainDb"] - 4, 1)
        return ([{"op": "track.update", "trackId": behind["id"], "patch": {"gainDb": gain}}],
                t("track.update on {name}: gainDb={gain}; better still notes.edit, move one of the two onto a chord note",
                  name=_name(behind), gain=gain))
