"""Notazione compatta: testo ↔ note. Melodie, accordi con stile, batteria a griglia. Guida: NOTATION.md.

I conti si fanno in movimenti (frazioni esatte); i secondi arrivano solo alla fine, dal bpm o dalla griglia
dei beat del progetto. `Note.start` è relativo alla clip che comincia in `at` (secondi sulla timeline).
"""
from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, NamedTuple

from plak.core.errors import PlakError
from plak.core.lang import mark, t
from plak.core.models import Chord, Note

from .theory import Harmony, parse_chord, parse_note, note_name
from .timegrid import Grid
from .voicing import lead


class NotationError(PlakError, ValueError):
    """Testo non valido: dice dove, cosa c'era, cosa serviva e un esempio giusto."""


@dataclass
class Part:
    notes: list[Note]
    beats: float                 # lunghezza in movimenti (anche le pause finali)
    duration: float              # la stessa in secondi: è la durata della clip
    kind: str                    # "note" | "accordi" | "batteria" | "battute"
    chords: list[Chord] = field(default_factory=list)  # tempi relativi alla clip
    first_bar: int | None = None  # solo per il formato di `read_notes` («b9 …»)


class _Ev(NamedTuple):
    start: Fraction
    dur: Fraction
    pitch: int
    vel: float


DYNAMICS = {"ppp": 0.2, "pp": 0.3, "p": 0.45, "mp": 0.6, "mf": 0.75, "f": 0.88, "ff": 0.96, "fff": 1.0}

_EXAMPLE = "C4:1 E4:.5 [C3 E3 G3]:2 r:1"
_EXAMPLE_DRUMS = "kick: x...x...x...x..."
_EXAMPLE_CHORDS = "Am7 | Fmaj7 | C | G"


def _fail(where: tuple[int, int] | str, found: str, expected: str, example: str) -> None:
    place = where if isinstance(where, str) else t("Line {row}, column {col}", row=where[0], col=where[1])
    raise NotationError(t("{place}: {found}; expected {expected}. Example: {example}",
                          place=place, found=found, expected=expected, example=example))


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


# --- tempo ---------------------------------------------------------------------

class Clock:
    """Movimenti dall'inizio della clip ↔ secondi dall'inizio della clip."""

    def __init__(self, bpm: float = 120.0, beats: list[float] | None = None, downbeats: list[float] | None = None,
                 time_signature: tuple[int, int] = (4, 4), at: float = 0.0):
        if not bpm or bpm <= 0:
            raise NotationError(t("Tempo must be above zero, not {bpm}. Example: bpm=92", bpm=bpm))
        self.grid = Grid(bpm, beats, downbeats, time_signature)
        self.at = float(at)
        self.base = self.grid.beat(self.at)

    def sec(self, beat: float) -> float:
        return self.grid.time(self.base + float(beat)) - self.at

    def beat(self, seconds: float) -> float:
        return self.grid.beat(self.at + seconds) - self.base


def swing_beat(beat: float, percent: float, unit: float = 0.25) -> float:
    """Swing alla MPC: di ogni coppia di `unit` la seconda cade al `percent`% della coppia (50 = dritto)."""
    if percent == 50:
        return beat
    pair = 2 * unit
    base = beat // pair * pair
    x, split = beat - base, pair * percent / 100
    return base + (x * split / unit if x < unit else split + (x - unit) * (pair - split) / unit)


# --- batteria: nomi ------------------------------------------------------------

_DRUM_NAMES: dict[int, str] = {
    36: "kick cassa bd grancassa",  # it
    35: "kick2|cassa 2",  # it
    38: "snare rullante sd",  # it
    40: "snare2|rullante 2",  # it
    37: "rim bordo rimshot sidestick cross|cross stick|bordo del rullante",  # it
    39: "clap applauso battimani mani|battito di mani|hand clap",
    42: "hat hh hihat hi-hat charleston charlie chiuso ch|hi hat|closed hat|hat chiuso|charleston chiuso",
    46: "openhat oh aperto|open hat|hat aperto|charleston aperto|open hihat",
    44: "pedal pedale ph|hat pedal|pedal hat|charleston a pedale",
    41: "floortom timpano|floor tom|timpano basso",  # it
    43: "timpano2|timpano alto",
    45: "tomlow tombasso|low tom|tom basso",  # it
    47: "tom tommid tommedio|mid tom|tom medio",
    48: "tom2|tom medio-alto",
    50: "tomhigh tomalto|high tom|tom alto",
    49: "crash piatto",
    57: "crash2|crash 2",
    51: "ride",
    59: "ride2|ride 2",
    53: "bell campana|ride bell|campana del ride",  # it
    52: "china",
    55: "splash",
    54: "tambourine tamburello tamb",  # it
    56: "cowbell campanaccio",
    58: "vibraslap",
    60: "bongohigh bongoalto|bongo alto|high bongo|bongo",  # it
    61: "bongolow bongobasso|bongo basso|low bongo",  # it
    62: "congamute|conga stoppata|mute conga",
    63: "conga|conga alta|high conga",
    64: "congalow congabassa|conga bassa|low conga",  # it
    65: "timbale timbales|timbales alto",
    66: "timbalelow timbalebasso|timbales basso|low timbale",  # it
    67: "agogo|agogo alto",
    68: "agogolow agogobasso|agogo basso|low agogo",  # it
    69: "cabasa",
    70: "maracas",
    75: "clave claves",
    76: "woodblock legnetto|wood block|legnetto alto",
    77: "woodblocklow woodblockbasso|legnetto basso|low wood block",  # it
    80: "trianglemute|triangolo chiuso",
    81: "triangle triangolo|triangolo aperto",
    82: "shaker",
}


def _names() -> dict[str, int]:
    out = {}
    for pitch, spec in _DRUM_NAMES.items():
        first, *phrases = spec.split("|")
        for name in first.split() + phrases:
            out[name] = pitch
    return out


DRUMS: dict[str, int] = _names()
_CANON = {pitch: spec.split("|")[0].split()[0] for pitch, spec in _DRUM_NAMES.items()}

_DRUM_LINE = re.compile(
    r"^\s*(?P<name>" + "|".join(re.escape(n) for n in sorted(DRUMS, key=len, reverse=True)) + r"|\d{2})"
    r"(?:\s*/\s*(?P<res>8t|16t|4|8|16|32))?(?:\s*:\s*|\s+)(?P<pattern>[^:]*)$")
_DRUMLIKE = re.compile(r"^\s*([a-z][a-z \-]*?)\s*(?:/\w+)?\s*:\s*(?=[^:]*[xX.]{3})[xXog.\-|% 0-9*]+$")


def drum_pitch(name: str) -> int | None:
    """«cassa», «open hat», «38» → nota General MIDI."""
    key = _plain(str(name)).strip()
    if key.isdigit():
        return int(key) if 27 <= int(key) <= 87 else None
    return DRUMS.get(key)


# --- batteria: griglia ----------------------------------------------------------

_HITS = {"x": 0.8, "X": 1.0, "o": 0.6, "g": 0.3}
_RATCHETS = "23468"
_RATCHET_VEL = 0.8
_RES = {"4": 1, "8": 2, "8t": 3, "16": 4, "16t": 6, "32": 8}  # caselle per movimento


def _resolution(text: str, where, bpb: int) -> int:
    key = _plain(text).strip()
    if key not in _RES:
        _fail(where, t("unknown grid “{grid}”", grid=text), t("4, 8, 8t, 16, 16t or 32"), t("grid: 16"))
    return _RES[key] * bpb


def _drum_bars(pattern: str, res: int | None, bpb: int, row: int, col: int, name: str) -> list[list[tuple[int, str]]]:
    """Battute di una riga: ognuna è la lista delle caselle (colonna, carattere)."""
    repeat = 1
    if m := re.search(r"\*\s*(\d+)\s*$", pattern):
        repeat, pattern = int(m[1]), pattern[: m.start()]
    segments: list[list[tuple[int, str]]] = [[]]
    for i, ch in enumerate(pattern):
        if ch.isspace():
            continue
        if ch == "|":
            segments.append([])
        elif ch in _HITS or ch in ".-%" or ch in _RATCHETS:
            segments[-1].append((col + i, ch))
        else:
            _fail((row, col + i), t("“{char}” in the grid for “{name}”", char=ch, name=name),
                  t("x (hit), X (accent), o (medium), g (ghost), 2 3 4 6 8 (roll), . (rest) or |"), _EXAMPLE_DRUMS)
    has_bars = len(segments) > 1
    segments = [s for s in segments if s]
    if not segments:
        _fail((row, col), t("no cells for “{name}”", name=name), t("at least one bar"), _EXAMPLE_DRUMS)
    allowed = [bpb * n for n in (1, 2, 3, 4, 6, 8)]
    if not has_bars and not any(c == "%" for _, c in segments[0]):
        cells = segments[0]
        size = len(cells)
        width = res
        if width is None:
            if size in allowed[:5]:
                width = size
            elif size % (bpb * 4) == 0:
                width = bpb * 4
            elif size % (bpb * 3) == 0:
                width = bpb * 3
        if not width or size % width:
            need = t("a multiple of {cells} per bar", cells=res) if res else t(
                "{sixteenths} (sixteenths), {eighths} (eighths) or {triplets} (triplets) per bar",
                sixteenths=bpb * 4, eighths=bpb * 2, triplets=bpb * 3)
            _fail((row, col), t("“{name}” has {count} cells", name=name, count=size), need, _EXAMPLE_DRUMS)
        segments = [cells[i:i + width] for i in range(0, size, width)]
    bars: list[list[tuple[int, str]]] = []
    for number, seg in enumerate(segments, 1):
        if [c for _, c in seg] == ["%"]:
            if not bars:
                _fail((row, seg[0][0]), t("“%” as the first bar"), t("a bar to repeat before “%”"),
                      "kick: x...x...x...x...|%")
            bars.append(bars[-1])
            continue
        wanted = [res] if res else allowed
        if len(seg) not in wanted or any(c == "%" for _, c in seg):
            _fail((row, seg[0][0]), t("bar {bar} of “{name}” has {count} cells", bar=number, name=name, count=len(seg)),
                  t("{counts} cells", counts=t(" or ").join(map(str, wanted))), _EXAMPLE_DRUMS)
        bars.append(seg)
    return bars * repeat


def _drums(lines: list[tuple[int, str]], res: int | None, bpb: int, bars: int | None) -> tuple[list[_Ev], Fraction]:
    rows: list[tuple[int, list]] = []
    for row, text in lines:
        folded = _plain(text) if not text.isascii() else text.lower()
        m = _DRUM_LINE.match(folded)
        if not m:
            word = text.split(":")[0].strip()[:30] or text.strip()[:30]
            _fail((row, 1), t("drum line not understood “{word}”", word=word),
                  t("a drum (kick, snare, hat, openhat, clap, rim, ride, crash, tom…) followed by the grid"),
                  _EXAMPLE_DRUMS)
        start = m.start("pattern")
        line_res = _resolution(m["res"], (row, 1), bpb) if m["res"] else res
        pitch = drum_pitch(m["name"])
        if pitch is None:
            _fail((row, 1), t("drum number “{number}”", number=m["name"]), t("a General MIDI note from 27 to 87"),
                  "38: ....x.......x...")
        pattern = text[start:] if len(text) == len(folded) else folded[start:]
        rows.append((pitch, _drum_bars(pattern, line_res, bpb, row, start + 1, m["name"])))
    total = bars or max(len(b) for _, b in rows)
    events: list[_Ev] = []
    for pitch, pattern in rows:
        for bar in range(total):
            cells = pattern[bar % len(pattern)]
            step = Fraction(bpb, len(cells))
            for i, (_, ch) in enumerate(cells):
                at = bar * bpb + i * step
                if ch in _HITS:
                    events.append(_Ev(at, step, pitch, _HITS[ch]))
                elif ch in _RATCHETS:
                    part = step / int(ch)
                    events += [_Ev(at + k * part, part, pitch, _RATCHET_VEL) for k in range(int(ch))]
    return events, Fraction(total * bpb)


# --- melodia --------------------------------------------------------------------

_TOKEN = re.compile(
    r"(?P<space>\s+)|(?P<comment>//.*)|(?P<bar>\|)|(?P<repeat>%)|(?P<voice>&)"
    r"|(?P<open>\()|(?P<close>\)(?:\s*[x×*]\s*(?P<times>\d+))?)"
    r"|(?P<topen>\{)|(?P<tclose>\}(?P<tsuf>[^\s|(){}\[\]]*))"
    r"|(?P<chord>\[(?P<inner>[^\]]*)\](?P<csuf>[^\s|(){}\[\]]*))"
    r"|(?P<word>[^\s|(){}\[\]&%]+)|(?P<bad>.)")
_PITCH = re.compile(r"^([A-Ga-g](?:##|bb|#|b|♯|♭)?-?\d)(.*)$")
_DUR = re.compile(r":(\d+/\d+|\d*\.?\d+)(t?)")
_VEL = re.compile(r"@(ppp|pp|p|mp|mf|fff|ff|f|\d*\.?\d+)")


def _suffix(text: str, where) -> dict[str, Any]:
    out: dict[str, Any] = {"dur": None, "vel": None, "tie": False, "accent": False, "short": False}
    rest = text
    while rest:
        if m := _DUR.match(rest):
            try:
                value = Fraction(m[1])
            except ZeroDivisionError:
                value = Fraction(0)
            if m[2]:
                value *= Fraction(2, 3)
            if not 0 < value <= 256:
                _fail(where, t("duration “{value}”", value=m[1]), t("beats above zero (1 = a quarter note)"),
                      "C4:1 D4:.5 E4:1/3")
            out["dur"] = value
        elif m := _VEL.match(rest):
            value = DYNAMICS.get(m[1])
            if value is None:
                value = float(m[1])
                if not 0 <= value <= 1:
                    _fail(where, t("velocity “@{value}”", value=m[1]), t("a number from 0 to 1, or p, mf, f…"),
                          "C4:1@0.6 D4@f")
            out["vel"] = value
        elif rest[0] in "~>'":
            out[{"~": "tie", ">": "accent", "'": "short"}[rest[0]]] = True
            rest = rest[1:]
            continue
        else:
            _fail(where, t("“{text}” after the note", text=rest),
                  t(":duration, @velocity, ~ (tie), > (accent) or ' (staccato)"),
                  "C4:1.5@0.7~ C4:.5>")
        rest = rest[m.end():]
    return out


def _pitched(word: str, where) -> tuple[int, dict[str, Any]]:
    m = _PITCH.match(word)
    pitch = parse_note(m[1]) if m else None
    if pitch is None:
        _fail(where, t("“{found}”", found=word[:30]),
              t("a note with its octave (C4 = middle C, F#3, Bb2), a chord in [ ], a rest “r”, "
                "a dynamic (p, mf, f) or “|”"), _EXAMPLE)
    return pitch, _suffix(m[2], where)


def _word(word: str, where) -> tuple:
    if word in ("<", ">"):
        return ("hairpin", 1 if word == "<" else -1, where)
    if word in DYNAMICS:
        return ("dyn", DYNAMICS[word], where)
    if re.match(r"^[r_](?=[:@]|$)", word):
        return ("rest", _suffix(word[1:], where)["dur"], where)
    pitch, mods = _pitched(word, where)
    return ("note", ([(pitch, mods["vel"], mods)], mods["dur"]), where)


def _scan(lines: list[tuple[int, str]]) -> list[tuple]:
    """Testo → comandi in fila, con gruppi «( )x2» già srotolati e terzine raccolte."""
    stack: list[tuple[str, list, tuple]] = [("", [], (1, 1))]
    for row, text in lines:
        for m in _TOKEN.finditer(text):
            kind, where = m.lastgroup, (row, m.start() + 1)
            out = stack[-1][1]
            tuplet = stack[-1][0] == "{"
            if kind in ("space", "comment"):
                continue
            if kind == "bad":
                if m[0] == "[":
                    _fail(where, t("“[” never closed"), t("“]” at the end of the chord"), "[C3 E3 G3]:2")
                _fail(where, t("“{found}”", found=m[0]),
                      t("a note, “[chord]”, “r”, “|”, “( )x2” or “{ }” for triplets"), _EXAMPLE)
            if tuplet and kind not in ("word", "chord", "tclose"):
                _fail(where, t("“{found}” inside a triplet", found=m[0]), t("only notes, chords and rests, then “}”"),
                      "{C4 D4 E4}:1")
            if m["word"]:
                out.append(_word(m["word"], where))
            elif m["chord"]:
                mods = _suffix(m["csuf"], where)
                inside = []
                for word in m["inner"].split():
                    pitch, own = _pitched(word, where)
                    if own["dur"] is not None:
                        _fail(where, t("duration inside the brackets (“{word}”)", word=word),
                              t("the duration after “]”"), "[C3 E3 G3]:2")
                    merged = {k: own[k] or mods[k] for k in ("tie", "accent", "short")}
                    inside.append((pitch, own["vel"] if own["vel"] is not None else mods["vel"], merged))
                if not inside:
                    _fail(where, t("empty chord “[]”"), t("at least one note"), "[C3 E3 G3]:2")
                out.append(("note", (inside, mods["dur"]), where))
            elif m["bar"]:
                out.append(("bar", None, where))
            elif m["repeat"]:
                out.append(("repeat", None, where))
            elif m["voice"]:
                if len(stack) > 1:
                    _fail(where, t("“&” inside a group"), t("“&” outside the brackets"), "C4:4 & C2:4")
                out.append(("voice", None, where))
            elif m["open"]:
                stack.append(("(", [], where))
            elif m["topen"]:
                stack.append(("{", [], where))
            elif m["close"]:
                if stack[-1][0] != "(":
                    _fail(where, t("“)” without “(”"), t("“(” before the group"), "(C4:.5 D4)x4")
                _, items, _ = stack.pop()
                times = int(m["times"] or 2)
                if len(items) * times > 20000:
                    _fail(where, t("huge repeat"), t("fewer than 20000 notes"), "(C4:.5 D4)x4")
                stack[-1][1].extend(items * times)
            else:
                if stack[-1][0] != "{":
                    _fail(where, t("“}” without “{”"), t("“{” before the triplet"), "{C4 D4 E4}:1")
                _, items, _ = stack.pop()
                if not items or any(i[0] not in ("note", "rest") for i in items):
                    _fail(where, t("triplet empty or with symbols"), t("notes, chords or rests"), "{C4 D4 E4}:1")
                stack[-1][1].append(("tuplet", (items, _suffix(m["tsuf"], where)["dur"]), where))
    if len(stack) > 1:
        kind, _, where = stack[-1]
        _fail(where, t("“{group}” never closed", group=kind), t("“)x2”") if kind == "(" else t("“}:1”"),
              "(C4:.5 D4)x4" if kind == "(" else "{C4 D4 E4}:1")
    return stack[0][1]


def _melody(lines: list[tuple[int, str]], bpb: int, velocity: float) -> tuple[list[_Ev], Fraction]:
    commands = _scan(lines)
    out: list[_Ev] = []
    pos = bar_start = total = Fraction(0)
    bar_no, bar_first, last_dur = 1, 0, Fraction(1)
    previous: list[_Ev] | None = None
    dyn = velocity
    hairpin: tuple | None = None
    ties: dict[int, tuple[int, tuple]] = {}  # altezza → (indice della nota legata, posizione)

    def ramp(target: float) -> None:
        start, v0, _, first = hairpin
        span = pos - start
        for i in range(first, len(out)):
            share = float((out[i].start - start) / span) if span else 1.0
            out[i] = out[i]._replace(vel=min(1.0, max(0.0, out[i].vel + (target - v0) * share)))

    def check_ties(where) -> None:
        for pitch, (i, at) in ties.items():
            _fail(at, t("tie “~” on {note} with nothing after it", note=note_name(pitch)),
                  t("the same note right after"), "C4:2~ C4:1")

    def check_last(where) -> None:
        if bar_no > 1 and pos - bar_start > bpb:
            _fail(where, t("bar {bar} has {beats:g} beats", bar=bar_no, beats=float(pos - bar_start)),
                  t("at most {beats}", beats=bpb),
                  "C4:2 D4 | E4:4 |")

    def play(tones: list, dur: Fraction, where) -> None:
        nonlocal pos
        pitches = {t[0] for t in tones}
        for pitch, (i, at) in list(ties.items()):
            if out[i].start + out[i].dur == pos and pitch not in pitches:
                check_ties(where)
        for pitch, vel, mods in tones:
            v = min(1.0, (dyn if vel is None else vel) + (0.15 if mods["accent"] else 0.0))
            length = dur / 2 if mods["short"] else dur
            tied = ties.pop(pitch, None)
            if tied and out[tied[0]].start + out[tied[0]].dur == pos:
                i = tied[0]
                out[i] = out[i]._replace(dur=out[i].dur + length)
            else:
                if tied:
                    ties[pitch] = tied
                    check_ties(where)
                i = len(out)
                out.append(_Ev(pos, length, pitch, v))
            if mods["tie"]:
                ties[pitch] = (i, where)
        pos += dur

    def pause(dur: Fraction, where) -> None:
        nonlocal pos
        if any(out[i].start + out[i].dur == pos for i, _ in ties.values()):
            check_ties(where)
        pos += dur

    where = (1, 1)
    for kind, data, where in commands:
        if kind == "note":
            tones, dur = data
            last_dur = dur or last_dur
            play(tones, last_dur, where)
        elif kind == "rest":
            last_dur = data or last_dur
            pause(last_dur, where)
        elif kind == "tuplet":
            items, span = data
            weights = [(i[1][1] if i[0] == "note" else i[1]) or Fraction(1) for i in items]
            unit = (span or Fraction(1)) / sum(weights)
            for item, weight in zip(items, weights):
                if item[0] == "note":
                    play(item[1][0], unit * weight, item[2])
                else:
                    pause(unit * weight, item[2])
        elif kind == "bar":
            length = pos - bar_start
            if not length:
                continue
            if length != bpb:
                _fail(where, t("bar {bar} has {beats:g} beats", bar=bar_no, beats=float(length)),
                      t("{beats} (1 = a quarter note)", beats=bpb),
                      "C4:1 D4 E4 F4 | G4:4 |")
            previous = [e._replace(start=e.start - bar_start) for e in out[bar_first:]]
            bar_start, bar_no, bar_first = pos, bar_no + 1, len(out)
        elif kind == "repeat":
            if previous is None or pos != bar_start:
                _fail(where, t("“%” out of place"), t("“%” alone in a bar, after a full bar"),
                      "C4:1 D4 E4 F4 | % |")
            out += [e._replace(start=e.start + pos) for e in previous]
            pos += bpb
        elif kind == "voice":
            check_last(where)
            check_ties(where)
            if hairpin:
                ramp(min(1.0, max(0.1, dyn + 0.25 * hairpin[2])))
                hairpin = None
            total = max(total, pos)
            pos = bar_start = Fraction(0)
            bar_no, bar_first, previous, dyn = 1, len(out), None, velocity
        elif kind == "dyn":
            if hairpin:
                ramp(data)
                hairpin = None
            dyn = data
        elif kind == "hairpin":
            hairpin = (pos, dyn, data, len(out))
    check_last(where)
    check_ties(where)
    if hairpin:
        ramp(min(1.0, max(0.1, dyn + 0.25 * hairpin[2])))
    return out, max(total, pos)


# --- formato di leggi_note -------------------------------------------------------

_BAR_LINE = re.compile(r"^\s*b(\d+)\s+(.*)$")
_BAR_ITEM = re.compile(r"^(\d+(?:\.\d+)?):([A-G](?:##|bb|#|b)?-?\d)/(\d*\.?\d+)(?:@(\d*\.?\d+))?$")
_BAR_HEADER = re.compile(r"beat:note|movimento:nota|^\s*…|^\s*No notes|^\s*Nessuna nota")  # it


def _bar_form(lines: list[tuple[int, str]], bpb: int, velocity: float) -> tuple[list[_Ev], Fraction, int]:
    found: list[tuple[int, int, str]] = []
    for row, text in lines:
        if _BAR_HEADER.search(text):
            continue
        m = _BAR_LINE.match(text)
        if not m or int(m[1]) < 1:
            _fail((row, 1), t("“{found}”", found=text.strip()[:30]), t("a line “bN beat:note/duration”"),
                  "b1  1:C4/1 3:G3/2@0.6")
        for item in re.finditer(r"\S+", m[2]):
            found.append((int(m[1]), (row, m.start(2) + item.start() + 1), item[0]))
    if not found:
        _fail((1, 1), t("no notes"), t("lines “bN beat:note/duration”"), "b1  1:C4/1 3:G3/2@0.6")
    first = min(bar for bar, _, _ in found)
    events = []
    for bar, where, item in found:
        m = _BAR_ITEM.match(item)
        pitch = parse_note(m[2]) if m else None
        if not m or pitch is None or float(m[1]) < 1 or float(m[3]) <= 0 or (m[4] and float(m[4]) > 1):
            _fail(where, t("“{found}”", found=item), t("beat:note/duration[@velocity], with beats from 1"),
                  "b1  1:C4/1 3:G3/2@0.6")
        start = (bar - first) * bpb + Fraction(m[1]) - 1
        events.append(_Ev(start, Fraction(m[3]), pitch, float(m[4]) if m[4] else velocity))
    last = max(bar for bar, _, _ in found)
    end = max([Fraction((last - first + 1) * bpb), *(e.start + e.dur for e in events)])
    return events, end, first


# --- giri di accordi --------------------------------------------------------------

_STYLES = {
    "tenute": "sustained held tenute pad sustain tappeto lunghe lungo",  # it
    "quarti": "quarters quarter quarti ritmico rhythmic comping pop",  # it
    "ottavi": "eighths eighth ottavi rock",  # it
    "levare": "offbeat levare skank reggae controtempo",  # it
    "stab": "stab house stacchi",  # it
    "charleston": "charleston jazz swing",
    "arpeggio": "arpeggio arp arpeggiato arpeggiated",
    "ballad": "ballad ballata",
    "alberti": "alberti classico classical",
    "basso": "bass basso roots fondamentali",  # it
}
_STYLE_NAMES = {  # come si chiamano per chi scrive: gli id restano
    "tenute": mark("sustained##chords"), "quarti": mark("quarters##chords"), "ottavi": mark("eighths##chords"),
    "levare": mark("offbeat##chords"), "stab": mark("stab##chords"), "charleston": mark("charleston##chords"),
    "arpeggio": mark("arpeggio##chords"), "ballad": mark("ballad##chords"), "alberti": mark("alberti##chords"),
    "basso": mark("bass##chords"),  # it
}
# un carattere per sedicesimo: x attacco, - tiene, . pausa
_RHYTHMS = {"quarti": "x--.", "ottavi": "x.x.", "levare": "..x.", "stab": "..x-", "charleston": "x-....x-........"}
_CHORD_WORD = re.compile(r"^([^\s:|]+?)(?::(\d+/\d+|\d*\.?\d+))?$")


def _style(name: str) -> str:
    key = _plain(name).strip()
    if not key:
        return "tenute"
    for style, words in _STYLES.items():
        if key in words.split():
            return style
    raise NotationError(t("Unknown style “{name}”; expected one of: {styles}. Example: style: arpeggio",
                          name=name, styles=", ".join(t(_STYLE_NAMES[s]) for s in _STYLES)))


def _chord_mode(lines: list[tuple[int, str]]) -> bool:
    """Un giro di accordi, non una melodia: niente note con l'ottava. «C7», «G5» valgono come accordi in mezzo
    ad altri accordi o con una o due sigle per battuta."""
    bars: list[list[str]] = []
    barred = False
    for _, text in lines:
        text = re.sub(r"//.*", "", text)
        if any(ch in text for ch in "[{(@~&"):
            return False
        barred = barred or "|" in text
        bars += [segment.split() for segment in text.split("|") if segment.split()]
    named = either = 0
    for word in (w for bar in bars for w in bar):
        if word in ("%", "-", "N", "NC", "N.C.") or re.fullmatch(r"[x×]\d+", word):
            continue
        name = word.split(":")[0]
        note, chord = parse_note(name) is not None, parse_chord(name) is not None
        if note:
            if not chord or name[-1] not in "5679" or name[0].islower():
                return False
            either += 1
        elif chord:
            named += 1
        elif word in DYNAMICS or word in ("<", ">") or re.match(r"^[r_](:|$)", word):
            return False
    return named > 0 or (either > 0 and barred and all(len(bar) <= 2 for bar in bars))


def _progression(lines: list[tuple[int, str]], bpb: int) -> tuple[list[tuple[Fraction, Fraction, Harmony | None]], Fraction]:
    bars: list[list[tuple[str, Fraction | None, tuple[int, int]]]] = []
    times = 1
    barred = any("|" in re.sub(r"//.*", "", text) for _, text in lines)
    for row, text in lines:
        text = re.sub(r"//.*", "", text)
        if m := re.search(r"(?:^|\s)[x×](\d+)\s*$", text):
            times, text = int(m[1]), text[: m.start()]
        for segment in re.finditer(r"[^|]+", text):
            items = []
            for word in re.finditer(r"\S+", segment[0]):
                where = (row, segment.start() + word.start() + 1)
                m = _CHORD_WORD.match(word[0])
                if not m or (word[0] not in ("%", "-") and m[1] not in ("N", "NC", "N.C.") and not parse_chord(m[1])):
                    _fail(where, t("chord “{chord}”", chord=word[0]),
                          t("a chord like C, Am7, Fmaj7, G7, Dm7b5, C/E, or % or -"),
                          _EXAMPLE_CHORDS)
                items.append((m[1], Fraction(m[2]) if m[2] else None, where))
            if items:
                bars += [items] if barred else [[item] for item in items]
    out: list[tuple[Fraction, Fraction, Harmony | None]] = []
    previous: list[tuple[Fraction, Fraction, Harmony | None]] = []
    pos = Fraction(0)
    for number, items in enumerate(bars, 1):
        where = items[0][2]
        if items[0][0] == "%":
            if not previous or len(items) > 1:
                _fail(where, t("“%” out of place"), t("“%” alone, after a bar"), "Am | % | F | G")
            now = previous
        else:
            fixed = sum(d for _, d, _ in items if d)
            free = sum(1 for _, d, _ in items if not d)
            # con «|» ogni battuta è intera; senza, un accordo dura una battuta o quello che si scrive
            share = (bpb - fixed) / free if free else Fraction(0)
            if barred and (share < 0 or (free and not share) or (not free and fixed != bpb)):
                _fail(where, t("bar {bar} adds up to {beats:g} beats", bar=number, beats=float(fixed)), f"{bpb}",
                      "Am:2 F:2 | C | G")
            now, at = [], Fraction(0)
            for name, dur, spot in items:
                dur = dur or (share if barred else Fraction(bpb))
                if name == "%":
                    _fail(spot, t("“%” together with other chords"), t("“%” alone in the bar"), "Am | % | F | G")
                if name == "-":
                    if now:
                        now[-1] = (now[-1][0], now[-1][1] + dur, now[-1][2])
                    elif out:
                        now.append((at, dur, out[-1][2]))
                    else:
                        _fail(spot, t("“-” with no chord before it"), t("a chord to hold"), "Am - F - | G")
                else:
                    now.append((at, dur, parse_chord(name)))
                at += dur
        previous = now
        out += [(pos + at, dur, h) for at, dur, h in now]
        pos += sum((d for _, d, _ in now), Fraction(0))
    if not out:
        _fail((1, 1), t("no chords"), t("a chord progression"), _EXAMPLE_CHORDS)
    length = pos
    return [(at + k * length, dur, h) for k in range(times) for at, dur, h in out], length * times


def _low(pc: int, floor: int) -> int:
    return floor + (pc - floor) % 12


def _accompany(chords: list, style: str, velocity: float, octave: int, bpb: int) -> list[_Ev]:
    sounding = [(at, dur, h) for at, dur, h in chords if h]
    shift = 12 * octave
    if style == "basso":  # it
        return [_Ev(at, dur, _low(h.bass, 28 + shift), velocity) for at, dur, h in sounding]
    voicings = lead([h for _, _, h in sounding], voices=4, low=52 + shift, high=76 + shift)
    out: list[_Ev] = []
    for (at, dur, h), notes in zip(sounding, voicings):
        if h.bass != h.root or style in ("ballad", "alberti"):
            out.append(_Ev(at, dur, _low(h.bass, 40 + shift), velocity))
        if style == "tenute":
            out += [_Ev(at, dur, p, velocity) for p in notes]
        elif style in ("arpeggio", "ballad", "alberti"):
            if style == "alberti":
                mid = notes[len(notes) // 2]
                order = [notes[0], notes[-1], mid, notes[-1]]
            else:
                order = notes + notes[-2:0:-1]
            step, k = Fraction(1, 2), 0
            while k * step < dur:
                accent = 0.0 if (at + k * step) % 1 == 0 else -0.12
                out.append(_Ev(at + k * step, min(step, dur - k * step), order[k % len(order)],
                               max(0.05, velocity + accent)))
                k += 1
        else:
            pattern = _RHYTHMS[style]
            step = Fraction(1, 4)
            first = int(at / step)
            for i in range(first, first + int(dur / step)):
                if pattern[i % len(pattern)] != "x":
                    continue
                length = 1
                while (i + length) * step < at + dur and pattern[(i + length) % len(pattern)] == "-":
                    length += 1
                accent = 0.0 if i % 4 == 0 else -0.08
                out += [_Ev(i * step, length * step, p, max(0.05, velocity + accent)) for p in notes]
    return out


# --- ingresso ---------------------------------------------------------------------

_DIRECTIVE = re.compile(r"^\s*(stile|style|griglia|grid|res|swing8|swing)\s*[:=]\s*(.+?)\s*%?\s*$", re.IGNORECASE)


def parse_part(text: str, bpm: float = 120.0, *, beats: list[float] | None = None,
               downbeats: list[float] | None = None, time_signature: tuple[int, int] = (4, 4), at: float = 0.0,
               bars: int | None = None, style: str = "", velocity: float = 0.8, swing: float = 50.0,
               swing8: float = 50.0, octave: int = 0) -> Part:
    """Testo → note, con lunghezza e accordi. Il formato (melodia, accordi, batteria) si riconosce da sé.

    at: inizio della clip sulla timeline (conta con la griglia `beats`); bars: ripete il pezzo fino a N battute;
    style: come suonare un giro di accordi; octave: sposta le parti intonate; swing/swing8: 50 = dritto."""
    clock = Clock(bpm, beats, downbeats, time_signature, at)
    bpb = clock.grid.beats_per_bar
    lines, res = [], None
    for row, raw in enumerate(str(text).replace("\t", " ").splitlines(), 1):
        if m := _DIRECTIVE.match(raw):
            key, value = m[1].lower(), m[2]
            if key in ("stile", "style"):
                style = value
            elif key in ("griglia", "grid", "res"):  # it
                res = _resolution(value, (row, 1), bpb)
            else:
                number = value.rstrip("% ")
                if not re.fullmatch(r"\d+(\.\d+)?", number) or not 50 <= float(number) <= 75:
                    _fail((row, 1), t("swing “{value}”", value=value), t("a number from 50 (straight) to 75"), "swing: 58")
                swing, swing8 = (swing, float(number)) if key == "swing8" else (float(number), swing8)
        elif raw.strip() and not raw.strip().startswith(("//", "```")):
            lines.append((row, raw))
    if not lines:
        raise NotationError(t("Empty text: expected notes, chords or a drum grid. Example: {example}", example=_EXAMPLE))
    if bars is not None and bars < 1:
        raise NotationError(t("“bars” must be at least 1, not {bars}. Example: bars=4", bars=bars))

    found_chords: list = []
    first_bar = None
    lowered = [text.lower() if text.isascii() else _plain(text) for _, text in lines]
    if any(_BAR_LINE.match(t) and ":" in t and "/" in t for _, t in lines):
        kind = "battute"  # it
        events, length, first_bar = _bar_form(lines, bpb, velocity)
    elif any(_DRUM_LINE.match(t) or _DRUMLIKE.match(t) for t in lowered):
        kind = "batteria"  # it
        events, length = _drums(lines, res, bpb, bars)
    elif _chord_mode(lines):
        kind = "accordi"  # it
        found_chords, length = _progression(lines, bpb)
        if bars:
            span = length
            copies = int(Fraction(bars * bpb) / span) + 1
            found_chords = [(a + k * span, min(d, bars * bpb - a - k * span), h) for k in range(copies)
                            for a, d, h in found_chords if a + k * span < bars * bpb]
            length = Fraction(bars * bpb)
        events = _accompany(found_chords, _style(style), velocity, octave, bpb)
    else:
        kind = "note"
        events, length = _melody(lines, bpb, velocity)

    if kind in ("note", "battute"):  # it
        if bars:
            span = Fraction(max(1, -(-length // bpb)) * bpb)
            copies = int(Fraction(bars * bpb) / span) + 1
            events = [e._replace(start=e.start + k * span) for k in range(copies) for e in events
                      if e.start + k * span < bars * bpb]
            events = [e._replace(dur=min(e.dur, bars * bpb - e.start)) for e in events]
            length = Fraction(bars * bpb)
    if kind in ("note", "battute") and octave:  # it
        events = [e._replace(pitch=e.pitch + 12 * octave) for e in events]
        if any(not 0 <= e.pitch <= 127 for e in events):
            raise NotationError(t("With octave={octave} the notes fall out of range. Example: octave=1", octave=octave))

    def warp(beat: Fraction) -> float:
        return swing_beat(swing_beat(float(beat), swing8, 0.5), swing, 0.25)

    unique: dict[tuple[Fraction, int], _Ev] = {}
    for e in events:
        key = (e.start, e.pitch)
        if key not in unique or e.dur > unique[key].dur:
            unique[key] = e
    notes = []
    for e in sorted(unique.values(), key=lambda e: (e.start, e.pitch)):
        start, end = clock.sec(warp(e.start)), clock.sec(warp(e.start + e.dur))
        notes.append(Note(pitch=e.pitch, start=round(start, 6), duration=round(max(end - start, 0.001), 6),
                          velocity=round(e.vel, 3)))
    chords = [Chord(start=round(clock.sec(a), 6), end=round(clock.sec(a + d), 6), name=h.name if h else "N")
              for a, d, h in found_chords]
    return Part(notes, float(length), round(clock.sec(length), 6), kind, chords, first_bar)


def parse(text: str, bpm: float = 120.0, **options: Any) -> list[Note]:
    """Notazione → note (tempi in secondi dall'inizio della clip). Opzioni come in `parse_part`."""
    return parse_part(text, bpm, **options).notes


# --- note → testo ------------------------------------------------------------------

_TICKS = 48  # per movimento: sedicesimi, trentaduesimi e terzine cadono esatti


def _snap(value: float, slack: float = 1.5) -> int:
    """Movimenti → quarantottesimi, preferendo sedicesimi, terzine e trentaduesimi: il microtiming non si scrive."""
    ticks = value * _TICKS
    for grid, near in ((12, slack), (8, 1.5), (6, 1.5)):
        found = round(ticks / grid) * grid
        if abs(found - ticks) <= near:
            return found
    return round(ticks)


def _duration_text(ticks: int) -> str:
    value = Fraction(ticks, _TICKS)
    if 1000 % value.denominator == 0:
        text = f"{float(value):.3f}".rstrip("0").rstrip(".")
        return text[1:] if text.startswith("0.") else text
    return f"{value.numerator}/{value.denominator}"


def _vel_text(velocity: float) -> str:
    value = round(velocity, 2)
    if value == 0.8:
        return ""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "@" + (text[1:] if text.startswith("0.") else text)


def format_notes(notes: list[Note], bpm: float = 120.0, *, beats: list[float] | None = None,
                 downbeats: list[float] | None = None, time_signature: tuple[int, int] = (4, 4), at: float = 0.0,
                 drums: bool = False) -> str:
    """Note → testo che `parse` rilegge. I tempi si portano sulla griglia vicina (al più 1/16 di movimento) e
    i respiri di mezzo sedicesimo tra le note si chiudono: il microtiming non finisce nel testo. Dalla seconda
    riscrittura il testo non cambia più."""
    if not notes:
        return ""
    clock = Clock(bpm, beats, downbeats, time_signature, at)
    bpb = clock.grid.beats_per_bar
    events = []
    for n in notes:
        first, last = clock.beat(n.start), clock.beat(n.start + n.duration)
        start = max(0, first * _TICKS if drums else _snap(first, 3.0))  # in batteria ci pensa la griglia
        end = last * _TICKS if drums else _snap(last, 3.0)
        events.append((start, max(1, end - start), n.pitch, n.velocity))
    if drums:
        return _format_drums(events, bpb)
    # un respiro di al massimo mezzo sedicesimo prima della nota dopo non si scrive
    starts = sorted({e[0] for e in events})
    for i, (start, dur, pitch, vel) in enumerate(events):
        after = bisect.bisect_left(starts, start + dur)
        if after < len(starts) and starts[after] % 12 == 0 and starts[after] - (start + dur) <= 6:
            events[i] = (start, starts[after] - start, pitch, vel)
    return _format_melody(events, bpb)


def _format_melody(events: list[tuple], bpb: int) -> str:
    bar = bpb * _TICKS
    flats_names: dict[tuple[int, int], dict[int, float]] = {}
    for start, dur, pitch, vel in events:
        flats_names.setdefault((start, dur), {})[pitch] = vel
    voices: list[list[tuple]] = []
    ends: list[int] = []
    for (start, dur), tones in sorted(flats_names.items(), key=lambda g: (g[0][0], -max(g[1]), g[0][1])):
        free = next((i for i, end in enumerate(ends) if end <= start), None)
        if free is None:
            voices.append([])
            ends.append(0)
            free = len(voices) - 1
        voices[free].append((start, dur, sorted(tones.items())))
        ends[free] = start + dur
    lines: list[str] = []
    for index, voice in enumerate(voices):
        tokens: list[str] = []
        pos, last = 0, _TICKS

        def emit(length: int, body: str, vel: str = "", tie: str = "") -> None:
            nonlocal pos, last
            tokens.append(body + ("" if length == last else ":" + _duration_text(length)) + vel + tie)
            last = length
            pos += length
            if pos % bar == 0:
                tokens.append("|")

        for start, dur, tones in voice:
            while pos < start:
                emit(min(start, (pos // bar + 1) * bar) - pos, "r")
            end = start + dur
            while pos < end:
                piece = min(end, (pos // bar + 1) * bar) - pos
                tie = "~" if pos + piece < end else ""
                if len(tones) == 1:
                    emit(piece, note_name(tones[0][0]), _vel_text(tones[0][1]), tie)
                else:
                    shared = len({_vel_text(v) for _, v in tones}) == 1
                    inner = " ".join(note_name(p) + ("" if shared else _vel_text(v)) for p, v in tones)
                    emit(piece, f"[{inner}]", _vel_text(tones[0][1]) if shared else "", tie)
        row: list[str] = ["&"] if index else []
        bars = 0
        for token in tokens:
            row.append(token)
            if token == "|":
                bars += 1
                if bars % 4 == 0:
                    lines.append(" ".join(row))
                    row = []
        if row:
            lines.append(" ".join(row))
    return "\n".join(lines)


_SLACK = 1.4  # quanto un colpo può stare fuori casella (in quarantottesimi): il microtiming di un batterista


def _cells(hits: dict[float, float], bpb: int) -> list[str]:
    """Una battuta di un pezzo: prima in sedicesimi (con rullatine), poi terzine, poi trentaduesimi."""
    bar = bpb * _TICKS

    def symbol(vel: float) -> str:
        return "X" if vel >= 0.9 else "x" if vel >= 0.68 else "o" if vel >= 0.45 else "g"

    for width in (bpb * 4, bpb * 6, bpb * 8):
        step = bar // width
        cells = []
        grouped: dict[int, list[float]] = {}
        for t in sorted(hits):
            grouped.setdefault(int((t + _SLACK) // step), []).append(t)
        for i in range(width):
            found = grouped.get(i, [])
            count = len(found)
            even = all(abs(t - i * step - k * step / count) <= _SLACK for k, t in enumerate(found))
            if not found:
                cells.append(".")
            elif count == 1 and even:
                cells.append(symbol(hits[found[0]]))
            elif str(count) in _RATCHETS and even and all(symbol(hits[t]) == "x" for t in found):
                cells.append(str(count))
            else:
                break
        else:
            return cells
    step = bar // (bpb * 8)  # fuori griglia: al trentaduesimo più vicino
    cells = ["."] * (bpb * 8)
    for t, vel in sorted(hits.items()):
        cells[min(bpb * 8 - 1, round(t / step))] = symbol(vel)
    return cells


def _format_drums(events: list[tuple], bpb: int) -> str:
    bar = bpb * _TICKS
    pieces: dict[int, dict[int, float]] = {}
    for start, _, pitch, vel in events:
        pieces.setdefault(pitch, {})[start] = vel
    total = int((max(start for start, *_ in events) + _SLACK) // bar) + 1
    names = {p: _CANON.get(p, str(p)) for p in pieces}
    width = max(len(n) for n in names.values()) + 1
    order = [36, 35, 38, 40, 37, 39, 42, 46, 44]
    lines = []
    for pitch in sorted(pieces, key=lambda p: (order.index(p) if p in order else len(order), p)):
        bars = []
        for number in range(total):
            hits = {t - number * bar: v for t, v in pieces[pitch].items()
                    if number * bar <= t + _SLACK < (number + 1) * bar}
            bars.append("".join(_cells(hits, bpb)))
        lines.append(f"{names[pitch] + ':':<{width}} {'|'.join(bars)}|")
    return "\n".join(lines)
