"""Le sei modalità: cosa si chiede al modello e come si rifinisce quello che restituisce.

Ogni modalità prepara un Plan (gli argomenti di Engine.run e il punto della timeline da cui parte
l'audio) e poi `finish` lo riporta a tempo, isola lo strumento se serve e pareggia il volume.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from plak.core.lang import t

from . import align

RATE = 48_000
LONGEST = 240.0
MODES = ("text", "similar", "layer", "repaint", "extend", "restyle")

# Parole che dicono quale strumento si vuole. Vince quella che compare prima nella richiesta.
FAMILIES = {
    "drums": r"drums?|drum ?kit|percussions?|beats?|breakbeat|kick|snare|hi-?hats?|congas?|bongos?|shakers?|tambourine|batteria|percussioni",  # it
    "bass": r"bass(?:line)?|sub-?bass|808|basso",  # it
    "vocals": r"vocals?|voices?|singers?|singing|choirs?|choral|humming|voce|voci|coro",  # it
    "melodic": r"pipe organ|organ|piano|rhodes|keys|keyboard|guitars?|strings?|violins?|viola|cello|sax(?:ophone)?|trumpets?|trombone|brass|horns?"
               r"|flutes?|clarinet|oboe|woodwinds?|synth(?:esizer)?|pads?|arp(?:eggio)?|lead|harp|bells?|marimba|vibraphone|accordion"
               r"|bass (?:clarinet|flute)|organo|pianoforte|chitarra|archi|violino|violoncello|tromba|flauto|tastiere",  # it
}
STEMS = {"drums": ("drums",), "bass": ("bass",), "vocals": ("vocals",), "melodic": ("other", "piano", "guitar")}
ROLE_FAMILY = {
    "drums": "drums", "kick": "drums", "snare": "drums", "toms": "drums", "hihat": "drums", "cymbals": "drums",
    "bass": "bass", "vocals": "vocals", "mix": None, "other": None, "fx": None,
}
BELOW = {"drums": -4.0, "bass": -6.0, "vocals": -3.0, "melodic": -7.0}  # LU di uno strato rispetto al resto


class ModeError(ValueError):
    """Richiesta da correggere, con testo per l'utente."""


@dataclass
class Plan:
    run: dict[str, Any]
    begin: float                 # punto della timeline dove comincia l'audio del modello
    start: float                 # tratto che serve davvero
    end: float
    source: np.ndarray | None = None
    keep: str | None = None      # famiglia da isolare
    target: float | None = None  # LUFS voluti; None = uguale alla sorgente
    known: list[tuple[float, float]] = field(default_factory=list)  # tratti rimasti originali, per pareggiare il volume
    margin: float = 0.0          # secondi in più ai bordi, per le dissolvenze


@dataclass
class Grid:
    bpm: float
    meter: int
    beats: list[float]
    downbeats: list[float] = field(default_factory=list)

    @property
    def bar(self) -> float:
        return self.meter * 60 / self.bpm

    def beat_after(self, time: float) -> float:
        """Distanza tra `time` e il primo battito che viene dopo."""
        for b in self.beats:
            if b >= time - 1e-6:
                return b - time
        origin = self.beats[-1] if self.beats else 0.0
        return (origin - time) % (60 / self.bpm)


    def counted(self, start: float, end: float) -> list[tuple[float, float]]:
        """Battiti tra due punti, anche fuori dal brano: (tempo, posizione nella battuta)."""
        step = 60 / self.bpm
        beats = self.beats or [0.0]
        first, last = beats[0], beats[-1]
        times = [first - k * step for k in range(int(max(0, first - start) / step), 0, -1)] + list(beats)
        times += [last + k * step for k in range(1, int(max(0, end - last) / step) + 1)]
        origin = self.downbeats[0] if self.downbeats else first
        one = min(range(len(times)), key=lambda i: abs(times[i] - origin))
        return [(t, (i - one) % self.meter) for i, t in enumerate(times) if start <= t < end]


def family(prompt: str) -> str | None:
    found = []
    for name, words in FAMILIES.items():
        if m := re.search(rf"(?<![a-z])(?:{words})(?![a-z])", prompt.lower()):
            found.append((m.start(), -(m.end() - m.start()), name))
    return min(found)[2] if found else None


def db(audio: np.ndarray) -> float:
    return 10 * np.log10(float(np.mean(np.square(audio), dtype=np.float64)) + 1e-12) if len(audio) else -120.0


def mixed(low: float, high: float, strength: float) -> float:
    return low + (high - low) * strength


# --- preparazione -----------------------------------------------------------------------------------

Render = Callable[[float, float], np.ndarray]


def surround(render: Render, start: float, end: float, limit: float, bar: float) -> tuple[np.ndarray, float]:
    """Il tratto con un po' di musica prima e dopo: (audio, inizio sulla timeline).

    Il modello apre in dissolvenza e chiude con un finale. Dandogli una battuta prima e due dopo, intro e
    finale cadono fuori dal tratto. Dove il brano non c'è si riavvolge il tratto stesso, come un loop.
    """
    core = render(start, end)
    if db(core) < -60:
        raise ModeError(t("Nothing can be heard in this stretch: choose a point where the selected tracks play"))
    before, after = min(bar, end - start), min(2 * bar, end - start)
    n0, n1 = round(before * RATE), round(after * RATE)
    left = render(start - before, start)[-n0:] if start - before >= 0 else None
    right = render(end, end + after)[:n1] if end + after <= limit else None
    if left is None or db(left) < db(core) - 25:
        left = core[-n0:]
    if right is None or db(right) < db(core) - 25:
        right = core[:n1]
    return np.concatenate([left, core, right]), start - len(left) / RATE


def level(audio: np.ndarray) -> np.ndarray:
    """Porta la sorgente a un volume normale: il modello è addestrato su musica finita."""
    peak = float(np.abs(audio).max()) or 1.0
    return audio * min(10 ** ((-14 - db(audio)) / 20), 0.95 / peak)


def guide(frames: int, begin: float, grid: Grid) -> np.ndarray:
    """Cassa, rullante e hi-hat elementari sulla griglia del progetto.

    Con soli accordi il modello non sa dove cade l'uno e può mettere la batteria un sedicesimo fuori. Questa
    guida gli dice dov'è; non arriva mai all'utente, perché la batteria si tiene come la risuona il modello.
    """
    t = np.arange(round(0.18 * RATE)) / RATE
    noise = np.random.default_rng(0).normal(size=len(t))
    kick = np.sin(2 * np.pi * (50 * t + 5 * (1 - np.exp(-t / 0.03)))) * np.exp(-t / 0.07)
    snare = (0.35 * noise + 0.4 * np.sin(2 * np.pi * 190 * t)) * np.exp(-t / 0.05)
    hat = 0.12 * np.diff(noise, prepend=0) * np.exp(-t / 0.015)
    out = np.zeros(frames, np.float32)
    for time, place in grid.counted(begin, begin + frames / RATE):
        for at, sound in ((time, snare if place % 2 else kick), (time, hat), (time + 30 / grid.bpm, hat)):
            i = round((at - begin) * RATE)
            part = sound[: max(0, frames - i)]
            out[i: i + len(part)] += part
    return np.repeat(0.5 * out[:, None], 2, axis=1)


def plan_text(prompt: str, grid: Grid, start: float, duration: float) -> Plan:
    bars = max(1, int(np.ceil(duration / grid.bar - 0.02)))
    length = bars * grid.bar
    return Plan({"task": "text2music", "caption": prompt, "duration": max(10.0, length + 1.0)},
                start, start, start + length, target=-14.0)


def plan_similar(prompt: str, render: Render, limit: float, grid: Grid, start: float, end: float, strength: float,
                 keep: str | None) -> Plan:
    source, begin = surround(render, start, end, limit, grid.bar)
    caption = prompt or "Instrumental in the same style, same groove and mood, fresh variation"
    run = {"task": "cover", "caption": caption, "source": level(source), "cover_strength": mixed(1.0, 0.4, strength)}
    if not prompt:
        run["reference"] = run["source"]
    return Plan(run, begin, start, end, source, keep)


def plan_restyle(prompt: str, render: Render, limit: float, grid: Grid, start: float, end: float, strength: float,
                 keep: str | None) -> Plan:
    source, begin = surround(render, start, end, limit, grid.bar)
    caption = f"Solo {prompt}, no drums, no bass, no other instruments" if keep == "melodic" else prompt
    run = {"task": "cover", "caption": caption, "source": level(source)}
    # Partire dall'originale appena coperto di rumore tiene la melodia; troppo, tiene anche il timbro vecchio.
    if strength < 0.7:
        run["cover_noise"] = 0.1 if strength < 0.3 else 0.045
    else:
        run["cover_strength"] = mixed(1.0, 0.7, (strength - 0.7) / 0.3)
    return Plan(run, begin, start, end, source, keep)


def plan_layer(prompt: str, render: Render, limit: float, grid: Grid, start: float, end: float, strength: float,
               keep: str) -> Plan:
    source, begin = surround(render, start, end, limit, grid.bar)
    caption = f"Solo {prompt}, no drums, no other instruments" if keep == "melodic" else f"{prompt}, clear and upfront in the mix"
    heard = level(source)
    if keep == "drums":
        heard = 0.7 * heard + guide(len(heard), begin, grid)
    run = {"task": "cover", "caption": caption, "source": heard, "cover_strength": mixed(1.0, 0.4, strength)}
    return Plan(run, begin, start, end, source, keep)


def plan_repaint(prompt: str, render: Render, limit: float, start: float, end: float, strength: float) -> Plan:
    begin, stop = max(0.0, start - 12), min(limit, end + 12)
    if stop - begin < end - start + 1:
        raise ModeError(t("Redoing a stretch needs music before or after it: to redo everything use “similar”"))
    source = render(begin, stop)
    known = [(a, b) for a, b in ((begin, start - 0.5), (end + 0.5, stop)) if b - a > 1]
    run = {"task": "repaint", "caption": prompt, "source": source, "start": start - begin, "end": end - begin,
           "explicit_mask": strength < 0.8, "repaint_strength": mixed(0.6, 1.0, strength)}
    return Plan(run, begin, start, end, source, known=known, margin=0.02)


def plan_extend(prompt: str, render: Render, grid: Grid, start: float, duration: float) -> Plan:
    before = min(start, 24.0)
    if before < 2:
        raise ModeError(t("Extending a song needs at least 2 seconds of music before the chosen point"))
    source = render(start - before, start)[: round(before * RATE)]
    if db(source[-4 * RATE:]) < -60:
        raise ModeError(t("Nothing can be heard before this point: there is nothing to continue"))
    # Il modello chiude il brano dove finisce il tempo: si genera un margine e si taglia prima del finale.
    tail = duration + max(8.0, 2 * grid.bar)
    padded = np.concatenate([source, np.zeros((round(tail * RATE), 2), np.float32)])
    run = {"task": "repaint", "caption": prompt, "source": padded, "start": before, "end": len(padded) / RATE,
           "explicit_mask": True, "repaint_strength": 1.0}
    return Plan(run, start - before, start, start + duration, source, known=[(start - before, start - 0.5)], margin=0.02)


# --- rifinitura --------------------------------------------------------------------------------------

def finish(audio: np.ndarray, plan: Plan, grid: Grid, progress, cancelled) -> tuple[np.ndarray, dict[str, Any]]:
    """Il tratto [start - margin, end + margin] pronto per una traccia, e cosa si è corretto."""
    if not np.isfinite(audio).all() or db(audio) < -50:
        raise ModeError(t("The model returned silence: try another description or seed"))
    if plan.source is None:
        begins = align.first_beat(audio, grid.bpm)
        audio, info = align.conform(audio[round(begins * RATE):], grid.bpm)
        audio = audio[: round((plan.end - plan.start) * RATE)]
        ending = min(len(audio), RATE // 20)
        audio = audio.copy()
        audio[len(audio) - ending:] *= np.linspace(1, 0, ending, dtype=np.float32)[:, None]
        return louder(audio, plan.target), info

    if plan.known:  # il tempo lo detta la musica intorno, rimasta al suo posto: non si stira niente
        info = {"bpm": round(align.fit(align.onsets(audio), grid.bpm)[0], 2), "stretch": 1.0, "shift": 0.0}
        gain = same_level(audio, plan)
    else:
        audio, info = align.conform(audio, grid.bpm, source=plan.run["source"])
        gain = None
    first = round((plan.start - plan.margin - plan.begin) * RATE)
    count = round((plan.end - plan.start + 2 * plan.margin) * RATE)
    if plan.keep:
        audio, share = isolate(audio, plan.keep, progress, cancelled)
        info["share"] = round(float(share), 1)
        if share < -22:
            raise ModeError(t("The requested instrument did not come through: name it first in the description or change the seed"))
    piece = np.zeros((count, 2), np.float32)  # quello che manca ai bordi è silenzio
    part = audio[max(0, first): first + count]
    piece[max(0, -first): max(0, -first) + len(part)] = part
    if gain is not None:
        return np.ascontiguousarray(piece * gain, np.float32), info
    reference = plan.source[max(0, first): first + count]
    return louder(piece, lufs(reference) + (plan.target or 0.0)), info


def same_level(audio: np.ndarray, plan: Plan) -> float:
    """Il guadagno che rende i tratti conservati forti come nell'originale."""
    made, real = [], []
    for a, b in plan.known:
        i, j = round((a - plan.begin) * RATE), round((b - plan.begin) * RATE)
        made.append(audio[i:j])
        real.append(plan.source[i:j])
    return 10 ** (float(np.clip(db(np.concatenate(real)) - db(np.concatenate(made)), -18, 12)) / 20)


def isolate(audio: np.ndarray, keep: str, progress, cancelled) -> tuple[np.ndarray, float]:
    """Solo lo strumento chiesto: il modello ci mette spesso anche basso e batteria."""
    from plak.media import separation

    stems = separation.separate(audio, progress=progress, cancelled=cancelled)
    wanted = np.sum([stems[name] for name in STEMS[keep]], axis=0, dtype=np.float32)
    return wanted, db(wanted) - db(audio)


def lufs(audio: np.ndarray) -> float:
    from plak.media import livelli

    value = livelli.lufs(audio)
    return value if np.isfinite(value) else db(audio)


def louder(audio: np.ndarray, target: float) -> np.ndarray:
    gain = 10 ** ((target - lufs(audio)) / 20)
    peak = float(np.abs(audio).max()) or 1.0
    return np.ascontiguousarray(audio * min(gain, 0.97 / peak), np.float32)
