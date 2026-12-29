"""Accompagnamenti che seguono il brano: accordi, tonalità, tempo vero, sezioni, cassa e voce.

`write(project, info, style, ...)` restituisce note in secondi della timeline.
"""
from __future__ import annotations

import random
import re
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Any

from plak.core.errors import PlakError
from plak.core.lang import mark, t
from plak.core.models import InstrumentInfo, Note, Project
from plak.core.names import SECTION_WORDS, fold, section_kind

from . import accompany_parts as parts
from .accompany_parts import Ev, Scene, Span
from .theory import QUALITIES, Harmony, loose_chord
from .timegrid import Grid


class AccompanyError(PlakError):
    pass


@dataclass(frozen=True)
class Style:
    name: str
    label: str          # the English name; `name` is the internal id (it also feeds the seed)
    description: str
    aliases: str = ""
    level: float = -9.0   # LU rispetto al brano: quanto sta sotto


STYLES: dict[str, Style] = {s.name: s for s in (
    Style("sostenuto", mark("sustained##style"), "held, legato chords, with a low pedal if the instrument has one: the church organ under the vocals",
          "organ|church|held|organo|tenuto|legato|organo sostenuto|chiesa", -9),  # it
    Style("corale", mark("chorale##style"), "four voices moving every two beats, with passing notes, like a hymn",
          "hymn|bach|liturgical|inno|liturgico", -9),  # it
    Style("pad", mark("pad##style"), "soft, wide bed of sound, with almost no attacks",
          "atmosphere|soft|tappeto|atmosfera|morbido|soffice", -12),  # it
    Style("archi", mark("strings##style"), "held low voices and a high line that sings",  # it
          "orchestral|cinematic|orchestrale|cinematografico", -9),  # it
    Style("arpeggio", mark("arpeggio##style"), "broken chords, in eighths or sixteenths depending on density",
          "arpeggios|arpeggiated|broken chords|arpeggi|arpeggiato|spezzato", -10),  # it
    Style("pizzicato", mark("pizzicato##style"), "arpeggio of short, detached notes", "staccato|pizzicati", -10),
    Style("ballad", mark("ballad##style"), "bass in the left hand and quarter-note chords in the right",
          "pop piano|slow|ballata|pianoforte pop|lento", -9),  # it
    Style("pennate", mark("strum##style"), "rhythm guitar, down and up strokes",
          "strumming|strum|rhythmic|rhythm guitar|ritmica|ritmico|pennata|plettro", -9),  # it
    Style("basso", mark("bass##style"), "bass line that sits on the kick and leads to the next chord",  # it
          "bass|bassline|linea di basso", -6),  # it
    Style("contrappunto", mark("counterpoint##style"), "a second melody, moving against the vocals, that answers in the gaps",
          "counterpoint|countermelody|melody|controcanto|contromelodia|melodia", -9),  # it
    Style("batteria", mark("drums##style"), "drum beat with fills and variations per section; also a genre: house, trap, jazz…",  # it
          "drums|beat|percussion|ritmo|percussioni", -4),  # it
)}
ENERGY = {"intro": 0.65, "verse": 0.85, "pre": 0.95, "prechorus": 0.95, "chorus": 1.2, "bridge": 0.85, "instrumental": 1.0, "outro": 0.7,
          "silence": 0.3, "break": 0.6, "a": 0.9, "b": 1.1, "drop": 1.2}


def _section(label: str) -> str:
    """The kind of part a section name says, also when other words follow it ("Chorus 2", "Verse - soft")."""
    first = fold(label).split(" ")[0].split("-")[0]
    for kind in (section_kind(label), section_kind(first)):
        if kind in SECTION_WORDS:
            return kind
    return first


def styles() -> list[dict[str, str]]:
    return [{"id": s.label.partition("##")[0], "description": s.description} for s in STYLES.values()]


def is_kit(info: InstrumentInfo) -> bool:
    return info.family == "Batterie" or info.id == "drums.percussion"  # it


def default_style(info: InstrumentInfo) -> str:
    head, i = info.id.split(".")[0], info.id
    if is_kit(info):
        return "batteria"  # it
    if head == "bass" or i in ("strings.basses", "strings.contrabass", "organ.church.pedal", "brass.tuba", "winds.contrabassoon"):
        return "basso"  # it
    if not info.polyphonic:
        return "contrappunto"
    if any(w in i for w in ("pizzicato", "staccato", "collegno")):
        return "pizzicato"
    if head in ("strings",) and "harp" not in i:
        return "archi"  # it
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

    wanted = fold(style)
    kit = is_kit(info)
    if not wanted or wanted in ("auto", "automatic", "automatico"):  # it
        return default_style(info), None
    genre = None
    for s in STYLES.values():
        if wanted in (s.name, s.label.partition("##")[0], *s.aliases.split("|")):
            name = s.name
            break
    else:
        try:
            genre = patterns.genre_id(wanted)
        except ValueError:
            found = [s.name for s in STYLES.values()
                     if any(re.search(rf"\b{re.escape(a)}\b", wanted) for a in (s.name, s.label.partition("##")[0], *s.aliases.split("|")) if a)]
            if not found:
                raise AccompanyError(t("Style “{style}” unknown. Styles: {styles}. Drums also take genres: {genres}", style=style,
                                       styles=", ".join(t(s.label) for s in STYLES.values()), genres=", ".join(patterns.genres()))) from None
            name = found[0]
        else:
            name = default_style(info)
    if kit != (name == "batteria"):  # it
        if kit:
            raise AccompanyError(t("{name} is a drum kit: it can only play “drums” or a genre ({genres})", name=info.name,
                                   genres=", ".join(patterns.genres())))
        raise AccompanyError(t("The “drums” style needs a drum kit, for example drums.standard"))
    if not info.polyphonic and name not in ("basso", "contrappunto", "pizzicato", "arpeggio"):  # it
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
        out.append(Span(a, b - a, chord, ENERGY.get(_section(section), 1.0), not out or round(a) in opening))
    return out


_HEARD = tuple(Harmony(root, QUALITIES[q], root) for q in ("", "m", "7", "m7", "maj7", "sus4") for root in range(12))


def as_played(spans: list[Span], project: Project, grid: Grid) -> list[Span]:
    """The chords of the parts already written, half bar by half bar, where the song's list says something else. That list often comes from listening to
    a recording and is coarse: a new organ that trusts it sits a semitone from the piano somebody wrote."""
    from . import critic
    from .work import written_notes

    notes = []
    for x in project.tracks:
        own = written_notes(x, 0, project.duration) if x.kind == "midi" and not x.mute and x.role != "fx" else []
        if own and critic.kind({"instrument": x.instrument, "role": x.role}, [n.json_dict() for n in own]) in ("chords", "pad", "bass"):
            notes += [(grid.beat(n.start), grid.beat(n.start + n.duration), n.pitch) for n in own]
    if not notes:
        return spans
    out: list[Span] = []
    for span in spans:
        bars = grid.bar_beats(span.beat + 0.05, span.end - 0.05)
        halves = [cell for x, y in bars for cell in (((x, (x + y) / 2), ((x + y) / 2, y)) if (y - x) % 2 == 0 else ((x, y),))]
        for x, y in halves:
            a, b = max(x, span.beat), min(y, span.end)
            if b - a < 0.05:
                continue
            heard: Counter[int] = Counter()
            for start, end, pitch in notes:
                if start < b and end > a:
                    heard[pitch % 12] += min(end, b) - max(start, a)
            total, chord = sum(heard.values()), span.chord
            if b - a >= 1 and sum(v >= 0.08 * total for v in heard.values()) >= 3:
                share = {h: sum(heard[pc] for pc in h.pcs) / total for h in _HEARD}      # how much of what plays the chord explains, minus its notes nobody plays
                fit = {h: v - 0.25 * sum(heard[pc] < 0.04 * total for pc in h.pcs[:3]) - 0.03 * (len(h.pcs) > 3) + 0.02 * (h.root == chord.root) for h, v in share.items()}
                best = max(fit, key=fit.__getitem__)
                if fit[best] >= 0.8 and share[best] - sum(heard[pc] for pc in {*chord.pcs, chord.bass}) / total >= 0.15:
                    chord = best
            if out and out[-1].chord == chord and a > span.beat + 0.05:
                out[-1].beats = b - out[-1].beat
            else:
                out.append(Span(a, b - a, chord, span.energy, span.fresh and a <= span.beat + 0.05))
    return out


def register(info: InstrumentInfo, style: str, voice: float | None, octave: int) -> tuple[int, int]:
    """Dove suonare: sotto la voce se c'è, dentro l'estensione comoda dello strumento."""
    low, high = {"sostenuto": (52, 74), "corale": (53, 76), "pad": (53, 77), "archi": (50, 72), "contrappunto": (60, 79),  # it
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
        raise AccompanyError(t("The stretch to accompany is too short"))
    seed = zlib.crc32(f"{project.id}{info.id}{name}{genre}".encode()) if seed is None else int(seed)
    if name == "batteria":  # it
        return _drums(project, grid, genre, start, end, density, seed), STYLES[name]
    spans = timeline(project, grid, start, end)
    if not spans:
        raise AccompanyError(t("There are no chords to follow in this stretch: analyze the song, or write the project’s chords"))
    spans = as_played(spans, project, grid)
    tune = sorted((grid.beat(n.start), grid.beat(n.start + n.duration), n.pitch) for n in melody or [])
    pitches = sorted(n.pitch for n in melody or [])
    voice = float(pitches[len(pitches) // 2]) if len(pitches) >= 8 else None
    low, high = register(info, name, voice, octave)
    shift = max(0, octave) * 12
    scene = Scene(spans, grid, project.key, low, high, min(1.0, max(0.0, density)), random.Random(seed),
                  deep=info.low <= 40, floor=min(info.low + shift, 40) if name != "basso" else _bass_floor(info, octave),  # it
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
    if name == "archi":  # it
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
    if name == "basso":  # it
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


# The part of the drum beat ("finale" is the internal id of the outro) for each kind of section.
_FORM = {"intro": "intro", "verse": "A", "pre": "A", "prechorus": "A", "chorus": "B", "bridge": "break", "instrumental": "B", "outro": "finale",
         "silence": "break", "a": "A", "b": "B"}


def _drums(project: Project, grid: Grid, genre: str | None, start: float, end: float, density: float, seed: int) -> list[Note]:
    """Il ritmo del genere, steso sui movimenti veri del brano e sulla sua forma."""
    from . import patterns

    if grid.beats_per_bar != 4:
        raise AccompanyError(t("Drum beats are in 4/4, the song is in {beats}/{unit}: write the grid in notation",
                               beats=grid.beats_per_bar, unit=grid.time_signature[1]))
    bars = grid.bar_beats(grid.beat(start) + 0.05, grid.beat(end) - 0.05)
    form: list[tuple[str, int]] = []
    for a, _ in bars:
        label = next((x.label for x in project.sections if x.start - 0.1 <= grid.time(a + 0.2) < x.end), "")
        part = _FORM.get(_section(label), "A")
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
