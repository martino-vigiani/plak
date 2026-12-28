"""Beat completi per genere: tracce, clip per sezione, accordi, strumenti, effetti e volumi di partenza.

`make("house", bpm=124, key="A minor", bars=16, seed=7)` → `Beat`; `Beat.ops()` sono le operazioni per lo store.
Stesso seme, stesso brano; senza seme ne esce uno nuovo ogni volta (resta scritto in `Beat.seed`).
"""
from __future__ import annotations

import math
import random
import re
import secrets
import unicodedata
from dataclasses import dataclass, field, replace

from plak.core.lang import mark, t
from plak.core.models import Chord, Note, Section, new_id

from . import patterns_harmony as harmony
from .notation import swing_beat
from .patterns_drums import PERCUSSION, Kit
from .patterns_genres import GENRES, Genre, Hit
from .patterns_levels import LEVELS
from .patterns_lines import Arpeggio, Bass, Melody
from .theory import FLATS, SCALES, SHARPS, parse_key, uses_flats

LABELS = ("intro", "A", "B", "break", "finale")     # ids: "finale" is the outro
# the name each part of the form takes in the project
_SECTION = {"intro": mark("intro##section"), "A": "A", "B": "B", "break": mark("break##section"), "finale": mark("outro##section")}


@dataclass
class BeatClip:
    name: str
    start: float
    duration: float
    notes: list[Note]


@dataclass
class BeatTrack:
    name: str
    role: str
    part: str            # kick drums perc bass chords pad arp melody texture
    instrument: str
    gain_db: float
    pan: float
    effects: list[dict]
    clips: list[BeatClip] = field(default_factory=list)
    id: str = field(default_factory=lambda: new_id("trk"))

    def notes(self) -> list[Note]:
        """Tutte le note, con i tempi della timeline."""
        return [n.model_copy(update={"start": c.start + n.start}) for c in self.clips for n in c.notes]


@dataclass
class Beat:
    genre: str
    name: str
    bpm: float
    key: str
    bars: int
    seed: int
    swing: float
    duration: float
    tracks: list[BeatTrack]
    chords: list[Chord]
    sections: list[Section]
    variant: int = 0

    def track(self, part: str) -> BeatTrack | None:
        return next((t for t in self.tracks if t.part == part), None)

    def ops(self, *, include_bpm: bool = True) -> list[dict]:
        """Per `store.apply`: dati del progetto, poi le tracce (la cassa prima di chi le fa spazio)."""
        patch: dict = {"key": self.key, "chords": [c.json_dict() for c in self.chords],
                       "sections": [s.json_dict() for s in self.sections]}
        if include_bpm:
            patch["bpm"] = self.bpm
        ops = [{"op": "project.update", "patch": patch}]
        origin = (t("beat {genre}, seed {seed}, variant {variant}", genre=self.name, seed=self.seed, variant=self.variant) if self.variant
                  else t("beat {genre}, seed {seed}", genre=self.name, seed=self.seed))
        for track in self.tracks:
            ops.append({"op": "track.add", "track": {
                "id": track.id, "name": track.name, "kind": "midi", "role": track.role, "instrument": track.instrument,
                "gainDb": track.gain_db, "pan": track.pan, "origin": origin,
                "effects": [{"type": e["type"], "params": dict(e["params"])} for e in track.effects],
                "clips": [{"name": c.name, "start": c.start, "duration": c.duration,
                           "notes": [n.json_dict() for n in c.notes]} for c in track.clips]}})
        return ops

    def summary(self) -> str:
        names = [c.name for c in self.chords]
        turn = [n for i, n in enumerate(names) if i == 0 or n != names[i - 1]][:8]
        form = " · ".join(f"{s.label} {round((s.end - s.start) * self.bpm / 240)}" for s in self.sections)
        return (f"{self.name}, {self.bpm:g} bpm, {self.key}, {self.bars} bars, seed {self.seed}{f', variant {self.variant}' if self.variant else ''}\n"
                f"Chords: {' '.join(turn)}\nForm (bars): {form}\n"
                "Tracks: " + ", ".join(f"{x.name} ({x.instrument})" for x in self.tracks))


# --- scelte ---------------------------------------------------------------------

def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower().strip()


def genres() -> list[str]:
    return list(GENRES)


def genre_id(text: str) -> str:
    """«lo-fi», «drum & bass», «bossa» → id del genere."""
    wanted = re.sub(r"\s+", " ", _plain(text))
    for g in GENRES.values():
        if wanted in (g.id, _plain(g.name), *(_plain(a) for a in g.aliases.split("|"))):
            return g.id
    found = [g.id for g in GENRES.values() for a in g.aliases.split("|")
             if re.search(rf"(?<![a-z]){re.escape(_plain(a))}(?![a-z])", wanted)]
    if found:
        return found[-1] if "bossa" in wanted else found[0]
    raise ValueError(f"Unknown genre “{text}”. Available: {', '.join(GENRES)}. Example: lofi")


# parole che dicono l'umore, dentro al nome del genere («trap scuro»): modo, giri, timbri e registro
MOODS = {"scuro": r"dark|sad|melanchol|gloomy|evil|aggressiv|scur|cup[oi]|cupa|trist|malinconic|cattiv",  # it
         "solare": r"happy|bright|sunny|cheerful|summer|allegr|solar|felic|estiv|luminos"}  # it
_TIMBRES = {
    "scuro": {"pad.dark", "choir.oo", "strings.ensemble", "piano.grand", "bell.church", "bell.fm", "bass.808.dist", "bass.reese",
              "bass.sub", "pad.lofi", "strings.violins", "synth.poly", "guitar.electric.distortion", "keys.fm.soft"},
    "solare": {"pad.air", "pad.warm", "piano.grand", "bell.crystal", "pluck.soft", "pluck.glass", "guitar.acoustic", "keys.rhodes",
               "guitar.electric.clean", "winds.flute", "perc.marimba", "world.kalimba", "perc.steeldrum"},
}


def mood_of(text: str) -> str:
    wanted = _plain(text)
    return next((m for m, words in MOODS.items() if re.search(rf"(?<![a-z])(?:{words})", wanted)), "")


def _mood_turns(options: tuple[str, ...], mood: str) -> tuple[str, ...]:
    """Per i brani scuri si evita il giro che si apre sul relativo maggiore."""
    return tuple(o for o in options if "bIII" not in o) or options if mood == "scuro" else options


_ITALIAN = {"do": "C", "re": "D", "mi": "E", "fa": "F", "sol": "G", "la": "A", "si": "B"}
_KEY = re.compile(r"^\s*(do|re|mi|fa|sol|la|si|[a-g])\s*(#|♯|sharp|diesis|flat|b|♭|bemolle)?\s*"  # it
                  r"(m|min|minor|minore|maj|major|maggiore|dorian|dorico|phrygian|frigio|lydian|lidio|mixolydian|misolidio)?\s*$",
                  re.IGNORECASE)
_MODES = {"m": "minor", "min": "minor", "minor": "minor", "minore": "minor", "dorico": "dorian", "frigio": "phrygian",
          "lidio": "lydian", "misolidio": "mixolydian", "maj": "major", "major": "major", "maggiore": "major", None: "major"}


def normalize_key(text: str) -> str:
    """«la minore», «F#m», «Bb major» → «A minor», «F# minor», «Bb major»."""
    m = _KEY.match(str(text))
    if not m:
        raise ValueError(f"Key “{text}” not understood. Examples: “A minor”, “F# major”, “Bbm”")
    note = _ITALIAN.get(m[1].lower(), m[1].upper())
    sign = {"#": "#", "♯": "#", "sharp": "#", "diesis": "#", "b": "b", "♭": "b", "flat": "b", "bemolle": "b"}.get((m[2] or "").lower(), "")  # it
    mode = (m[3] or "").lower() or None
    mode = mode if mode in SCALES else _MODES[mode]
    tonic, _ = parse_key(note + sign)
    name = note + sign if sign else (FLATS if uses_flats(f"{note} {mode}") else SHARPS)[tonic]
    return f"{name} {mode}"


def plan(bars: int) -> list[tuple[str, int]]:
    """La forma: fino a 8 battute un solo giro; oltre, intro, strofe, stacco e finale."""
    if bars <= 8:
        return [("A", bars)]
    out = [("intro", 4)]
    ending = 4 if bars >= 16 else 0
    left = bars - 4 - ending
    cycle = (("A", 8), ("B", 8), ("break", 4))
    i = 0
    while left > 0:
        label, size = cycle[i % 3]
        if label == "break" and left <= 4:
            label = "A"  # non si finisce in stacco
        take = min(size, left)
        if take < 4 and len(out) > 1:
            out[-1] = (out[-1][0], out[-1][1] + take)
        else:
            out.append((label, take))
        left -= take
        i += 1
    if ending:
        out.append(("finale", ending))
    return out


def _installed(instrument_id: str) -> bool:
    try:
        from plak.instruments import catalog

        return catalog.installato(instrument_id)
    except Exception:  # catalogo non disponibile: si tiene la scelta così com'è
        return True


def _instrument(rng: random.Random, candidates: tuple[str, ...], mood: str = "") -> str:
    if mood:
        candidates = tuple(c for c in candidates if c in _TIMBRES[mood]) or candidates
    choice = rng.choice(candidates)
    if _installed(choice):
        return choice
    return next((c for c in candidates if _installed(c)), choice)


def _band(instrument_id: str) -> tuple[int, int]:
    """Estensione dello strumento scelto."""
    try:
        from plak.instruments import catalog

        info = catalog.get(instrument_id)
        return info.low, info.high
    except Exception:
        return 0, 127


def _within(register: tuple[int, int], band: tuple[int, int]) -> tuple[int, int]:
    """Il registro del genere portato, a ottave intere, dentro quello dello strumento."""
    (low, high), (floor, top) = register, band
    if high > top and top - low >= 9:      # sporge di poco: si scende quanto basta, non di un'ottava intera
        return max(floor, top - (high - low)), top
    while high > top and low - 12 >= floor:
        low, high = low - 12, high - 12
    while low < floor and high + 12 <= top:
        low, high = low + 12, high + 12
    return max(low, floor), min(high, top)


def _fold(pitch: int, band: tuple[int, int]) -> int:
    while pitch < band[0]:
        pitch += 12
    while pitch > band[1] and pitch - 12 >= band[0]:
        pitch -= 12
    return pitch


# --- mix di partenza ---------------------------------------------------------------

def _fx(kind: str, **params) -> dict:
    return {"type": kind, "params": params}


_NAMES = {"kick": mark("Kick"), "drums": mark("Drums"), "perc": mark("Percussion"), "bass": mark("Bass"), "chords": mark("Chords"),
          "pad": mark("Pad"), "arp": mark("Arpeggio"), "melody": mark("Melody"), "texture": mark("Vinyl")}


# batterie registrate da vero: i colpi superano di 20 dB la media e terrebbero basso tutto il brano
ACOUSTIC = ("drums.standard", "drums.room", "drums.rock", "drums.jazz", "drums.brush")
SOFT = ("jazz", "bossanova", "ambient")   # generi da lasciare respirare
# timbri quasi mono: senza un filo di chorus gli accordi restano incollati al centro
NARROW = ("keys.rhodes", "keys.dx", "keys.clavinet", "keys.wurlitzer", "keys.fm.soft", "guitar.funk", "guitar.electric.clean",
          "synth.stab", "synth.poly", "pluck.square", "pluck.supersaw", "organ.house")
PLUCKED = ("bass.electric.finger", "bass.electric.picked", "bass.electric.slap", "bass.upright", "bass.upright.soft")


def kick_pitch(kit: str) -> int:
    """La cassa lunga di 808 e trap terrebbe il sub al posto del basso: si usa quella corta (nota 35)."""
    return 35 if kit in ("drums.808", "drums.trap") else 36


def _drum_bus(genre: Genre, part: str) -> list[dict]:
    """Compressore che spinge nella saturazione: arrotonda le punte e tiene il corpo del colpo."""
    push, drive = (5.0, 0.4) if genre.id in SOFT else (8.0, 0.6)
    bus = [_fx("compressor", threshold=-16, ratio=3, attackMs=10, releaseMs=100, makeupDb=push), _fx("saturation", drive=drive, mix=1)]
    # la spinta alza anche i piatti: si riportano indietro
    bus.append(_fx("eq", highFreq=7500, highGain=-7))
    return bus if part == "kick" else [*bus, _fx("reverb", space="room", mix=0.1, decay=0.6)]


def _mix(genre: Genre, part: str, bpm: float, kick_track: str, instrument: str = "") -> tuple[float, float, list[dict]]:
    dotted = round(45000 / bpm, 1)  # ottavo puntato
    gain, pan, effects = {
        "kick": (0.0, 0.0, []),
        "drums": (-2.0, 0.0, [_fx("compressor", threshold=-16, ratio=3, attackMs=18, releaseMs=110, makeupDb=1.5),
                              _fx("reverb", space="room", mix=0.07, decay=0.6)]),
        "perc": (-9.0, 0.3, [_fx("reverb", space="room", mix=0.15, decay=0.8)]),
        "bass": (-4.0, 0.0, [_fx("compressor", threshold=-18, ratio=4, attackMs=12, releaseMs=140)]),
        "chords": (-9.0, 0.18, [_fx("filter", mode="hp", freq=140), _fx("reverb", space="hall", mix=0.14, decay=1.6)]),
        "pad": (-15.0, -0.1, [_fx("filter", mode="hp", freq=220), _fx("width", width=1.4),
                              _fx("reverb", space="hall", mix=0.28, decay=3.0)]),
        "arp": (-13.0, -0.3, [_fx("delay", timeMs=dotted, feedback=0.3, mix=0.22, pingpong=1)]),
        "melody": (-9.0, -0.12, [_fx("delay", timeMs=dotted, feedback=0.25, mix=0.14),
                                 _fx("reverb", space="plate", mix=0.16, decay=1.5)]),
        "texture": (-6.0, 0.0, []),
    }[part]
    if part in ("kick", "drums") and instrument in ACOUSTIC:
        effects = _drum_bus(genre, part)
    if part == "bass" and instrument in PLUCKED:   # il dito sulla corda: attacco pronto e un filo di calore
        effects = [_fx("compressor", threshold=-20, ratio=4, attackMs=3, releaseMs=120, makeupDb=4), _fx("saturation", drive=0.45, mix=0.8)]
    if part == "chords" and instrument in NARROW and not any(e["type"] == "chorus" for e in genre.fx.get(part, ())):
        effects.insert(1, _fx("chorus", rate=0.45, depth=0.45, mix=0.4))
    extra = genre.fx.get("drums" if part == "kick" else part, ())
    if part == "kick":
        extra = tuple(e for e in extra if e["type"] in ("saturation", "eq"))
    if part in ("kick", "drums") and instrument in ACOUSTIC:
        extra = tuple(e for e in extra if e["type"] not in ("saturation", "eq"))   # ci sono già quelli del bus
    kinds = {e["type"] for e in extra if e["type"] != "filter"}
    modes = {e["params"].get("mode") for e in extra if e["type"] == "filter"}
    effects = [e for e in effects if e["type"] not in kinds and e["params"].get("mode", 0) not in modes] + list(extra)
    if genre.duck and part in ("bass", "chords", "pad", "arp") and kick_track:
        amount = genre.duck * (1.0 if part in ("bass", "pad") else 0.75)
        effects.append(_fx("duck", source=kick_track, amountDb=round(amount, 1), attackMs=3,
                           releaseMs=round(min(260.0, 24000 / bpm))))
    return LEVELS[genre.id].get(part, gain), pan, effects


def _role(part: str, instrument: str) -> str:
    fixed = {"kick": "kick", "drums": "drums", "perc": "drums", "bass": "bass", "pad": "pad", "arp": "synth", "melody": "lead", "texture": "fx"}
    if part in fixed:
        return fixed[part]
    head = instrument.split(".")[0]
    return {"piano": "piano", "keys": "keys", "organ": "keys", "guitar": "guitar", "strings": "strings",
            "brass": "brass", "pad": "pad"}.get(head, "synth")


# --- il brano ------------------------------------------------------------------

def _clips(spans: list, hits: list[tuple[int, Hit]], bpm: float, swing: float, swing8: float,
           mono: bool, drums: bool) -> list[BeatClip]:
    """Movimenti → secondi (swing e microtiming), una clip per sezione, senza accavallamenti."""
    spb = 60 / bpm

    def at(beat: float) -> float:
        return swing_beat(swing_beat(beat, swing8, 0.5), swing, 0.25) * spb

    clips = []
    for number, (label, first_bar, bars) in enumerate(spans):
        start, length = first_bar * 4 * spb, bars * 4 * spb
        rows = []
        for section, h in hits:
            if section != number:
                continue
            begin = max(0.0, at(h.beat) + h.ms / 1000 - start)
            span = at(h.beat + h.dur) - at(h.beat)
            if not drums:
                span = min(span, length - begin)
            if begin >= length - 0.005 or span <= 0.01:
                continue
            rows.append([begin, span, h])
        rows.sort(key=lambda r: (r[0], r[2].pitch))
        later: dict[int | None, float] = {}
        kept = []
        for begin, span, h in reversed(rows):
            key = None if mono else h.pitch
            nxt = later.get(key)
            if nxt is not None:
                if nxt - begin < 0.012:  # stessa nota nello stesso istante: resta quella dopo
                    continue
                if not drums:
                    # il basso lascia un respiro; adiacenti = legato, cioè scivolata sui sintetizzatori mono
                    room = nxt - begin - (0.0 if h.slide or not mono else 0.04)
                    span = nxt - begin if h.slide else min(span, max(0.03, room))
            later[key] = begin
            begin = round(begin, 6)
            span = math.floor(span * 1e6) / 1e6
            kept.append(Note(pitch=h.pitch, start=begin, duration=max(0.001, span), velocity=round(min(1.0, h.vel), 3)))
        if kept:
            clips.append(BeatClip(t(_SECTION[label]), round(start, 6), round(length, 6), kept[::-1]))
    return clips


def _double(track: BeatTrack, rng: random.Random) -> BeatTrack:
    """La seconda presa: stesse note, altra mano (qualche millisecondo e un po' di forza di differenza), dall'altro lato."""
    clips = []
    for c in track.clips:
        shift = {round(n.start, 1): rng.gauss(0, 0.007) for n in c.notes}
        notes = []
        for n in c.notes:
            start = max(0.0, n.start + shift[round(n.start, 1)])
            room = min(n.duration, c.duration - start)
            notes.append(Note(pitch=n.pitch, start=round(start, 6), duration=max(0.001, math.floor(room * 1e6) / 1e6 - 1e-6),
                              velocity=round(min(1.0, max(0.1, n.velocity * (1 + rng.gauss(0, 0.05)))), 3)))
        clips.append(BeatClip(c.name, c.start, c.duration, sorted(notes, key=lambda n: (n.start, n.pitch))))
    effects = [{"type": e["type"], "params": dict(e["params"])} for e in track.effects]
    return BeatTrack(t("{name} (right)", name=track.name), track.role, track.part, track.instrument, track.gain_db, -track.pan, effects, clips)


def make(genre: str, *, bpm: float | None = None, key: str = "", bars: int = 8, seed: int | None = None,
         melody: bool = True, sections: list[tuple[str, int]] | None = None,
         instruments: dict[str, str] | None = None, variant: int = 0) -> Beat:
    """Compone un beat. sections: [(«intro»|«A»|«B»|«break»|«finale», battute)]; se data, comanda sulle battute.

    `genre` può portare l'umore («trap scuro»). `instruments`: parte → id, al posto di quelli del genere.
    `variant`: come il seme (tonalità, accordi, strumenti, forma), ma con motivo, basso, batteria e ritmi nuovi.
    """
    g, mood, instruments = GENRES[genre_id(genre)], mood_of(genre), dict(instruments or {})
    if unknown := set(instruments) - set(_NAMES):
        raise ValueError(f"Unknown parts: {', '.join(sorted(unknown))}. There are: {', '.join(_NAMES)}")
    if "pad" in instruments:
        g = replace(g, pad=True)
    if "arp" in instruments and not g.arp:
        g = replace(g, arp="16")
    form = [("finale" if label == "outro" else label, size) for label, size in sections or plan(int(bars))]
    for label, size in form:
        if label not in LABELS or size < 1:
            raise ValueError(f"Section “{label}” of {size} bars is not valid: intro, A, B, break, outro. Example: [('intro', 4), ('A', 8)]")
    total = sum(size for _, size in form)
    if not 1 <= total <= 256:
        raise ValueError(f"bars goes from 1 to 256, not {total}. Example: bars=8")
    seed = secrets.randbelow(1_000_000) if seed is None else int(seed)

    def rng(what: str) -> random.Random:
        fresh = f":{variant}" if variant and what not in ("base", "strumenti") else ""  # it
        return random.Random(f"{g.id}:{seed}:{what}{fresh}")

    setup = rng("base")
    tempo = setup.randint(*g.bpm)
    tempo = float(bpm) if bpm else float(tempo)
    if not 40 <= tempo <= 240:
        raise ValueError(f"bpm must be between 40 and 240, not {tempo:g}. Example: bpm=92")
    modes = {"scuro": "minor", "solare": "major"}
    keys = [k for k in g.keys if not mood or k.endswith(modes[mood])] or [f"{k.split()[0]} {modes[mood]}" for k in g.keys]
    own_key = setup.choice(keys)
    key = normalize_key(key or own_key)
    minor = 3 in SCALES[key.split()[1]]
    options = _mood_turns(g.minor if minor else g.major, mood)
    turn_a = setup.choice(options)
    turn_b = setup.choice([p for p in options if p != turn_a] or [turn_a]) if setup.random() < 0.65 else turn_a
    swing = round(setup.uniform(*g.swing), 1)
    swing8 = round(setup.uniform(*g.swing8), 1)

    spans, first = [], 0
    for label, size in form:
        spans.append((label, first, size))
        first += size
    short = len(form) == 1

    # accordi di tutto il brano, poi le disposizioni in un colpo solo (così i rivolti si legano tra le sezioni)
    chords: list[harmony.ChordEvent] = []
    for label, first_bar, size in spans:
        turn = turn_b if label in ("B", "break") else turn_a
        if label == "finale":   # si chiude a casa: l'ultima battuta è la tonica
            home = next((t for o in (turn, *options) for t in o.split("_") if re.match(r"[iI](?![iIvV])", t)), "i" if minor else "I")
            chords += harmony.events(turn, key, first_bar * 4, size - 1, g.chord_bars)
            chords += harmony.events(home, key, (first_bar + size - 1) * 4, 1, 1)
        else:
            chords += harmony.events(turn, key, first_bar * 4, size, g.chord_bars)
    harmonies = [e.chord for e in chords]
    shapes = harmony.voicings(g, harmonies)

    pick = rng("strumenti")  # it
    drum_kit = instruments.get("drums") or (_instrument(pick, g.instruments["drums"]) if g.drums else "")
    chosen = {part: drum_kit for part in ("kick", "drums") if drum_kit}
    for part in _NAMES:
        options = g.instruments.get(part) or (("synth.arp",) if part == "arp" and g.arp else ())
        if part not in ("kick", "drums") and options:
            chosen[part] = _instrument(pick, options, mood)
        if part in instruments:
            chosen[part] = instruments[part]
    if mood == "scuro":
        g = replace(g, melody_range=(g.melody_range[0] - 5, g.melody_range[1] - 5))
    bands = {part: _band(i) for part, i in chosen.items() if part not in ("kick", "drums", "perc", "texture")}
    floor, top = bands["bass"]
    g = replace(g, bass_range=(max(g.bass_range[0], floor), g.bass_range[1]),
                melody_range=_within(g.melody_range, bands["melody"]))

    kit = Kit(g, rng("batteria"))  # it
    bass = Bass(g, key, rng("basso"))  # it
    tune = Melody(g, key, rng("melodia"))
    arp = Arpeggio(g, rng("arpeggio")) if g.arp else None
    comp_rng = rng("accordi")  # it
    comp_a = comp_rng.choice(g.comp)
    comp_b = comp_rng.choice(g.comp)
    pad_shapes = harmony.voicings(g, harmonies, low=60, high=81, voices=3) if g.pad else []
    arp_shapes = harmony.voicings(g, harmonies, low=57, high=76, voices=4) if arp else []

    hits: dict[str, list[tuple[int, Hit]]] = {p: [] for p in _NAMES}
    ambient = not g.drums
    for number, (label, first_bar, size) in enumerate(spans):
        kicks: set[int] = set()
        for bar in range(size):
            full = short and bar >= size // 2 and size >= 8
            for piece, hit in kit.bar(label, bar, size, first_bar, full):
                if piece == "kick":
                    kicks.add(round(hit.beat * 4))
                    if not (label == "finale" and bar == size - 1):
                        hit.pitch = kick_pitch(drum_kit)
                elif drum_kit in ACOUSTIC and g.id not in SOFT and piece not in ("snare", "clap", "tom", "tomhigh", "floortom", "crash"):
                    hit.vel *= 0.72   # il bus alza ciò che è piano: piatti e bordo si suonano più leggeri
                part = "drums"
                if piece == "kick" and g.split_kick:
                    part = "kick"
                elif piece in PERCUSSION and "perc" in g.instruments:
                    part = "perc"
                hits[part].append((number, hit))
        final = label == "finale"
        add = lambda part, found: hits[part].extend((number, h) for h in found)  # noqa: E731

        if label in ("A", "B", "finale") or (ambient and label == "break"):
            if not (ambient and label == "intro"):
                add("bass", bass.section(chords, first_bar, size, kicks, final))

        pattern = "hold" if label in ("intro", "break") and g.id not in ("jazz", "bossanova", "reggaeton", "afrobeat") \
            else comp_b if label == "B" else comp_a
        if final and size > 1:
            add("chords", harmony.comp(g, pattern, chords, shapes, first_bar, size - 1, comp_rng))
        if final:
            last = (first_bar + size - 1) * 4
            index = max(i for i, e in enumerate(chords) if e.beat <= last)
            add("chords", [Hit(last, 3.9, p, 0.7, ms=i * max(12, g.strum_ms)) for i, p in enumerate(shapes[index])])
        else:
            add("chords", harmony.comp(g, pattern, chords, shapes, first_bar, size, comp_rng,
                                       0.58 if label in ("intro", "break") else 0.67))
        if g.pad and (label != "A" or short or ambient) and not (short and g.id in ("house", "techno", "funk")):
            add("pad", harmony.comp(g, "hold", chords, pad_shapes, first_bar, size, comp_rng, 0.55))
        if arp:
            add("arp", arp.section(chords, arp_shapes, first_bar, size, 0.5 if label in ("intro", "break") else 0.64))
        if melody and (label in ("B", "break", "finale") or short or (label == "A" and number > 2)):
            lift = 4 if label == "B" else 0
            add("melody", tune.section(chords, first_bar, size, lift, final))
        elif melody and label == "intro" and g.id in ("trap", "drill"):   # il motivo si presenta da solo
            add("melody", [replace(h, vel=h.vel * 0.8) for h in tune.section(chords, first_bar, size, 0, False)])
        elif melody and label == "A" and not any(name == "B" for name, _ in form):  # brano breve: entra a metà
            add("melody", tune.section(chords, first_bar + size // 2, size - size // 2, 0, False))

        if "texture" in chosen:
            add("texture", [Hit(first_bar * 4.0, size * 4.0, 60, 0.8)])

    tracks: list[BeatTrack] = []
    for part, english in _NAMES.items():
        instrument = chosen.get(part)
        name = t("Rain") if part == "texture" and instrument == "fx.rain" else t(english)
        if not hits[part] or not instrument:
            continue
        if part in bands:
            for _, h in hits[part]:
                h.pitch = _fold(h.pitch, bands[part])
        kick_track = next((x.id for x in tracks if x.part == "kick"), "")
        gain, pan, effects = _mix(g, part, tempo, kick_track, instrument)
        clips = _clips(spans, hits[part], tempo, swing, swing8, mono=part in ("bass", "melody"),
                       drums=part in ("kick", "drums", "perc"))
        if clips and part == "chords" and g.power:   # la chitarra ritmica si suona due volte, una per lato
            tracks.append(BeatTrack(name, _role(part, instrument), part, instrument, gain, -0.65, effects, clips))
            tracks.append(_double(tracks[-1], rng("raddoppio")))
        elif clips:
            tracks.append(BeatTrack(name, _role(part, instrument), part, instrument, gain, pan, effects, clips))

    spb = 60 / tempo
    listed: list[Chord] = []
    for e in chords:
        start, end = round(e.beat * spb, 6), round((e.beat + e.beats) * spb, 6)
        if listed and listed[-1].name == e.chord.name:
            listed[-1] = listed[-1].model_copy(update={"end": end})
        else:
            listed.append(Chord(start=start, end=end, name=e.chord.name))
    parts = [Section(start=round(f * 4 * spb, 6), end=round((f + n) * 4 * spb, 6), label=t(_SECTION[label])) for label, f, n in spans]
    return Beat(g.id, g.name, tempo, key, total, seed, swing if g.swing8 == (50, 50) else swing8,
                round(total * 4 * spb, 6), tracks, listed, parts, variant)
