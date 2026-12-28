"""Accompagnamenti che seguono il brano: accordi, tonalità, tempo vero, sezioni, cassa e voce.

`write(project, info, style, ...)` restituisce note in secondi della timeline.
"""
from __future__ import annotations

import random
import re
import unicodedata
import zlib
from dataclasses import dataclass
from typing import Any

from plak.core.errors import PlakError
from plak.core.models import InstrumentInfo, Note, Project

from . import accompany_parts as parts
from .accompany_parts import Ev, Scene, Span
from .theory import loose_chord
from .timegrid import Grid


class AccompanyError(PlakError):
    pass


@dataclass(frozen=True)
class Style:
    name: str
    description: str
    aliases: str = ""
    level: float = -9.0   # LU rispetto al brano: quanto sta sotto


STYLES: dict[str, Style] = {s.name: s for s in (
    Style("sostenuto", "accordi tenuti e legati, con pedale grave se lo strumento lo ha: l'organo da chiesa sotto la voce", "organo|tenuto|legato|organo sostenuto|chiesa", -9),
    Style("corale", "quattro voci che si muovono ogni due movimenti, con note di passaggio, come un inno", "inno|hymn|bach|chorale|liturgico", -9),
    Style("pad", "tappeto morbido e largo, quasi senza attacchi", "tappeto|atmosfera|morbido|soffice", -12),
    Style("archi", "voci gravi tenute e una linea alta che canta", "strings|orchestrale|cinematografico|cinematic", -9),
    Style("arpeggio", "accordi spezzati, in ottavi o sedicesimi secondo la densità", "arpeggi|arpeggiato|spezzato", -10),
    Style("pizzicato", "arpeggio di note brevi e staccate", "staccato|pizzicati", -10),
    Style("ballad", "basso nella sinistra e accordi in quarti nella destra", "ballata|pianoforte pop|lento", -9),
    Style("pennate", "chitarra ritmica, giù e su", "strumming|strum|ritmica|pennata|plettro", -9),
    Style("basso", "linea di basso che sta sulla cassa e porta verso l'accordo che viene", "bass|bassline|linea di basso", -6),
    Style("contrappunto", "una melodia seconda, in moto contrario alla voce, che risponde nelle pause", "controcanto|contromelodia|counterpoint|melodia", -9),
    Style("batteria", "ritmo di batteria con fill e variazioni per sezione; anche un genere: house, trap, jazz…", "drums|ritmo|beat|percussioni", -4),
)}
ENERGY = {"intro": 0.65, "strofa": 0.85, "pre": 0.95, "ritornello": 1.2, "ponte": 0.85, "strumentale": 1.0, "finale": 0.7,
          "silenzio": 0.3, "break": 0.6, "a": 0.9, "b": 1.1, "drop": 1.2}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", text).strip()


def styles() -> list[dict[str, str]]:
    return [{"id": s.name, "description": s.description} for s in STYLES.values()]


def is_kit(info: InstrumentInfo) -> bool:
    return info.family == "Batterie" or info.id == "drums.percussion"


def default_style(info: InstrumentInfo) -> str:
    head, i = info.id.split(".")[0], info.id
    if is_kit(info):
        return "batteria"
    if head == "bass" or i in ("strings.basses", "strings.contrabass", "organ.church.pedal", "brass.tuba", "winds.contrabassoon"):
        return "basso"
    if not info.polyphonic:
        return "contrappunto"
    if any(w in i for w in ("pizzicato", "staccato", "collegno")):
        return "pizzicato"
    if head in ("strings",) and "harp" not in i:
        return "archi"
    if head in ("pad", "choir", "synth") and i not in ("synth.arp", "synth.stab"):
        return "pad"
    if head in ("organ", "accordion", "brass", "winds"):
        return "sostenuto"
    if head == "guitar":
        return "pennate"
    if head in ("piano", "keys"):
        return "ballad"
    return "arpeggio"


def pick_style(style: str, info: InstrumentInfo) -> tuple[str, str | None]:
    """(stile, genere) da quello che è stato chiesto. Il genere conta per la batteria."""
    from . import patterns

    wanted = _plain(style)
    kit = is_kit(info)
    if not wanted or wanted in ("auto", "automatico"):
        return default_style(info), None
    genre = None
    for s in STYLES.values():
        if wanted == s.name or wanted in s.aliases.split("|"):
            name = s.name
            break
    else:
        try:
            genre = patterns.genre_id(wanted)
        except ValueError:
            found = [s.name for s in STYLES.values() if any(re.search(rf"\b{re.escape(a)}\b", wanted) for a in (s.name, *s.aliases.split("|")) if a)]
            if not found:
                raise AccompanyError(f"Stile «{style}» sconosciuto. Stili: {', '.join(STYLES)}. Per la batteria anche i generi: {', '.join(patterns.genres())}") from None
            name = found[0]
        else:
            name = default_style(info)
    if kit != (name == "batteria"):
        if kit:
            raise AccompanyError(f"{info.name} è una batteria: può fare solo «batteria» o un genere ({', '.join(patterns.genres())})")
        raise AccompanyError("Lo stile «batteria» vuole un kit di batteria, per esempio drums.standard")
    if not info.polyphonic and name not in ("basso", "contrappunto", "pizzicato", "arpeggio"):
        name = "contrappunto"  # chi suona una nota per volta non può tenere accordi
    return name, genre


def timeline(project: Project, grid: Grid, start: float, end: float) -> list[Span]:
    """Gli accordi del progetto sui movimenti, senza buchi né briciole. Dove non c'è accordo si tace."""
    first, last = grid.beat(start), grid.beat(end)
    opening = {round(grid.beat(x.start)) for x in project.sections}
    raw: list[list[Any]] = []
    for c in sorted(project.chords, key=lambda c: c.start):
        a, b = round(grid.beat(c.start) * 2) / 2, round(grid.beat(c.end) * 2) / 2
        if abs(a - round(a)) == 0.5 and b - a >= 1.5:   # un accordo quasi mai cambia in levare: è l'analisi che sbava
            a = float(round(a + 0.01))
        a, b = max(a, round(first * 2) / 2), min(b, last)
        chord = loose_chord(c.name)
        if b - a < 0.5:
            continue
        if raw and raw[-1][1] > a:
            raw[-1][1] = a
        if raw and raw[-1][1] < a and a - raw[-1][1] <= 1:
            raw[-1][1] = a
        if chord is None:
            if b - a < 2 and raw:
                raw[-1][1] = b
            continue
        if raw and b - a < 1 and raw[-1][1] == a:       # accordo lampo: resta quello di prima
            raw[-1][1] = b
            continue
        if raw and raw[-1][1] == a and raw[-1][2].pcs == chord.pcs and raw[-1][2].bass == chord.bass and round(a) not in opening:
            raw[-1][1] = b
            continue
        raw.append([a, b, chord])
    out: list[Span] = []
    for a, b, chord in raw:
        if b - a < 0.4:
            continue
        section = next((x.label for x in project.sections if x.start - 0.05 <= grid.time(a + 0.1) < x.end), "")
        label = _plain(section).split(" ")[0].split("-")[0]
        out.append(Span(a, b - a, chord, ENERGY.get(label, 1.0), not out or round(a) in opening))
    return out


def register(info: InstrumentInfo, style: str, voice: float | None, octave: int) -> tuple[int, int]:
    """Dove suonare: sotto la voce se c'è, dentro l'estensione comoda dello strumento."""
    low, high = {"sostenuto": (52, 74), "corale": (53, 76), "pad": (53, 77), "archi": (50, 72), "contrappunto": (60, 79),
                 "arpeggio": (55, 76), "pizzicato": (55, 77)}.get(style, (54, 74))
    if voice is not None:
        if style == "contrappunto":  # la linea sta dall'altra parte della voce
            middle = voice + 9 if voice + 9 <= info.high - 7 and voice < 62 else voice - 9
            low, high = int(middle - 8), int(middle + 8)
        else:
            shift = min(0, round(voice - 2 - (low + high) / 2))
            low, high = low + max(-7, shift), high + max(-7, shift)
    low, high = low + 12 * octave, high + 12 * octave
    while low < info.low and high + 12 <= info.high + 4:
        low, high = low + 12, high + 12
    while high > info.high and low - 12 >= info.low - 4:
        low, high = low - 12, high - 12
    low, high = max(low, info.low), min(high, info.high)
    if high - low < 12:
        low = max(info.low, min(low, info.high - 12))
        high = min(info.high, low + 14)
    return low, high


def write(project: Project, info: InstrumentInfo, style: str = "", start: float | None = None, end: float | None = None,
          density: float = 0.5, octave: int = 0, *, seed: int | None = None, kicks: list[float] | None = None,
          melody: list[Note] | None = None) -> tuple[list[Note], Style]:
    """`kicks`: colpi di cassa e `melody`: note della voce, in secondi della timeline."""
    name, genre = pick_style(style, info)
    grid = Grid.of(project)
    start = max(0.0, start or 0.0)
    end = min(end, project.duration) if end and project.duration else end or project.duration or grid.time(4 * grid.beats_per_bar * 4)
    if end - start < 0.5:
        raise AccompanyError("Il tratto da accompagnare è troppo corto")
    seed = zlib.crc32(f"{project.id}{info.id}{name}{genre}".encode()) if seed is None else int(seed)
    if name == "batteria":
        return _drums(project, grid, genre, start, end, density, seed), STYLES[name]
    spans = timeline(project, grid, start, end)
    if not spans:
        raise AccompanyError("In questo tratto non ci sono accordi da seguire: avvia l'analisi del brano, oppure scrivi gli accordi del progetto")
    tune = sorted((grid.beat(n.start), grid.beat(n.start + n.duration), n.pitch) for n in melody or [])
    pitches = sorted(n.pitch for n in melody or [])
    voice = float(pitches[len(pitches) // 2]) if len(pitches) >= 8 else None
    low, high = register(info, name, voice, octave)
    shift = max(0, octave) * 12
    scene = Scene(spans, grid, project.key, low, high, min(1.0, max(0.0, density)), random.Random(seed),
                  deep=info.low <= 40, floor=min(info.low + shift, 40) if name != "basso" else _bass_floor(info, octave),
                  kicks=[grid.beat(k) for k in kicks or []], melody=tune)
    events = _compose(name, scene, info)
    return _notes(events, grid, start, end, info), STYLES[name]


def _bass_floor(info: InstrumentInfo, octave: int) -> int:
    floor = 28 + 12 * octave
    while floor < info.low:
        floor += 12 if floor + 12 <= info.high - 12 else info.low - floor
    return min(floor, max(info.low, info.high - 14))


def _compose(name: str, s: Scene, info: InstrumentInfo) -> list[Ev]:
    church = info.id.startswith("organ") and s.deep
    if name == "sostenuto":
        return parts.sustained(s, 3 + (s.density > 0.4) + (s.density > 0.8), 0.68, pedal=church or s.deep)
    if name == "corale":
        return parts.chorale(s, 0.68)
    if name == "pad":
        return parts.sustained(s, 3 + (s.density > 0.3) + (s.density > 0.7), 0.52, pedal=s.deep and s.density > 0.3, breath=-0.15)
    if name == "archi":
        top = Scene(s.spans, s.grid, s.key, min(s.high - 3, 67), min(info.high, s.high + 10), s.density, s.rng, False, s.floor, s.kicks, s.melody)
        lower = Scene(s.spans, s.grid, s.key, max(info.low, s.low - 3), max(s.low + 12, s.high - 7), s.density, s.rng, s.deep, s.floor)
        return parts.sustained(lower, 3, 0.56, pedal=s.deep) + (parts.counterpoint(top, 0.66) if s.density > 0.25 else [])
    if name == "arpeggio":
        return parts.arpeggio(s, 0.62, bass=info.polyphonic)
    if name == "pizzicato":
        return parts.arpeggio(s, 0.66, bass=info.polyphonic, short=True)
    if name == "ballad":
        return parts.ballad(s, 0.62)
    if name == "pennate":
        return parts.strum(s, 0.64)
    if name == "basso":
        return parts.bass(s, 0.78)
    return parts.counterpoint(s, 0.68)


def _notes(events: list[Ev], grid: Grid, start: float, end: float, info: InstrumentInfo) -> list[Note]:
    out: list[Note] = []
    ends: dict[int, int] = {}
    for e in sorted(events, key=lambda e: (e.beat, e.pitch)):
        pitch = e.pitch
        while pitch < info.low:
            pitch += 12
        while pitch > info.high:
            pitch -= 12
        a = max(start, grid.time(e.beat) + e.ms / 1000)
        b = min(end, grid.time(e.beat + e.dur))
        if b - a < 0.04 or not 0 <= pitch <= 127:
            continue
        note = Note(pitch=pitch, start=round(a, 4), duration=round(b - a, 4), velocity=round(min(1.0, max(0.15, e.vel)), 3))
        before = ends.get(pitch)
        if before is not None and out[before].start + out[before].duration > note.start:
            if note.start - out[before].start < 0.05:
                continue
            out[before] = out[before].model_copy(update={"duration": round(max(0.03, note.start - out[before].start - 0.01), 4)})
        ends[pitch] = len(out)
        out.append(note)
    return out


_FORM = {"intro": "intro", "strofa": "A", "pre": "A", "ritornello": "B", "ponte": "break", "strumentale": "B", "finale": "finale",
         "silenzio": "break", "a": "A", "b": "B"}


def _drums(project: Project, grid: Grid, genre: str | None, start: float, end: float, density: float, seed: int) -> list[Note]:
    """Il ritmo del genere, steso sui movimenti veri del brano e sulla sua forma."""
    from . import patterns

    if grid.beats_per_bar != 4:
        raise AccompanyError(f"I ritmi di batteria sono in 4/4, il brano è in {grid.beats_per_bar}/{grid.time_signature[1]}: scrivi la griglia con la notazione")
    bars = grid.bar_beats(grid.beat(start) + 0.05, grid.beat(end) - 0.05)
    form: list[tuple[str, int]] = []
    for a, _ in bars:
        label = next((x.label for x in project.sections if x.start - 0.1 <= grid.time(a + 0.2) < x.end), "")
        part = _FORM.get(_plain(label).split(" ")[0].split("-")[0], "A")
        if form and form[-1][0] == part:
            form[-1] = (part, form[-1][1] + 1)
        else:
            form.append((part, 1))
    if len(form) == 1:
        form = [("B" if density > 0.65 else "A", form[0][1])]
    genre = genre or ("boombap" if grid.bpm < 92 else "pop" if grid.bpm < 118 else "house" if grid.bpm < 132 else "rock" if grid.bpm < 150 else "dnb")
    bpm = min(240.0, max(40.0, grid.bpm))
    beat = patterns.make(genre, bpm=bpm, key=project.key if project.key else "", sections=form, seed=seed, melody=False)
    out = []
    for track in beat.tracks:
        if track.part not in ("kick", "drums", "perc"):
            continue
        for n in track.notes():
            if n.velocity < 0.75 - 1.2 * density:  # poca densità: via fantasmi e abbellimenti
                continue
            at = grid.time(bars[0][0] + n.start * bpm / 60)
            if start - 0.02 <= at < end - 0.02:
                out.append(Note(pitch=n.pitch, start=round(max(start, at), 4), duration=n.duration, velocity=n.velocity))
    return sorted(out, key=lambda n: (n.start, n.pitch))
