"""Ciò che un attrezzo ha in mano. Ogni richiesta passa da `chiama(nome, **dati)`, che risponde dall'altra parte (`ospite.py`).

I nomi sono inglesi; quelli italiani di prima (metodi e argomenti) valgono ancora, perché gli attrezzi già scritti li usano."""
from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

import numpy as np

from plak.core.lang import t

SR = 48_000
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
BLOCK = 10.0        # seconds of sound played in one go when a program asks for many short pieces
BLOCKS = 48         # how many are kept, about 180 MB: a big project has twenty tracks, looked at side by side
MICRO = 96 / SR     # the fade the engine gives to the edges of a cut clip (`MICRO` in engine/src/track.rs)


def _anche(**vecchi: str) -> Callable[[Callable], Callable]:
    """Gli argomenti per nome valgono anche col nome italiano di prima: `vecchio="new"`."""
    def su(f: Callable) -> Callable:
        @functools.wraps(f)
        def g(*args: Any, **kwargs: Any) -> Any:
            for vecchio, nuovo in vecchi.items():
                if vecchio in kwargs:
                    if nuovo in kwargs:
                        raise TypeError(f"{f.__name__}() got both {vecchio!r} and {nuovo!r}")
                    kwargs[nuovo] = kwargs.pop(vecchio)
            return f(*args, **kwargs)
        return g
    return su


MEASURES = ("level", "peak", "sub", "low", "mid", "high", "air", "width", "onset", "onset_at", "pitch", "sure")      # then the 12 of chroma: as in music/frames.py


def innesta(vecchi: list[dict[str, float]], nuovi: list[dict[str, float]], base: float) -> list[dict[str, float]]:
    """Una curva messa dentro a un'altra: fuori dai tempi di `nuovi` resta com'era. `base`: quanto vale dove non c'è nessun punto."""
    nuovi = sorted(nuovi, key=lambda p: p["time"])
    da, a = nuovi[0]["time"], nuovi[-1]["time"]

    def vale(s: float) -> float:
        return float(np.interp(s, [p["time"] for p in vecchi], [p["value"] for p in vecchi])) if vecchi else base

    vecchi = sorted(vecchi, key=lambda p: p["time"])
    prima, dopo = [p for p in vecchi if p["time"] < da - 0.01], [p for p in vecchi if p["time"] > a + 0.01]
    bordi = ([{"time": da - 0.01, "value": vale(da - 0.01)}] if da > 0.01 else []), [{"time": a + 0.01, "value": vale(a + 0.01)}]
    return [{"time": round(float(p["time"]), 4), "value": round(float(p["value"]), 3)} for p in [*prima, *bordi[0], *nuovi, *bordi[1], *dopo]]


def _clean(notes: list[dict[str, Any]], zero: float = 0.0) -> list[dict[str, Any]]:
    """Notes as the project wants them, from `zero` on."""
    if not notes:
        raise ValueError(t("There are no notes to play"))
    if min(float(n["start"]) for n in notes) < zero - 1e-6:
        raise ValueError(t("Some notes come before `start`"))
    return [{"pitch": int(round(n["pitch"])), "start": round(max(0.0, float(n["start"]) - zero), 5), "duration": round(float(n["duration"]), 5),
             "velocity": round(min(1.0, max(0.0, float(n.get("velocity", 0.8)))), 4)} for n in notes]


def _without(track: dict[str, Any], a: float, b: float) -> tuple[list[dict[str, Any]], bool]:
    """The operations that leave [a, b) of an audio track free, and whether something was playing right up to `a`. What is cut goes on for MICRO inside: the
    engine fades cut edges over exactly that long, one down and the other up, so old and new sound cross there and outside nothing changes."""
    ops, before = [], False
    for c in track["clips"]:
        start, end, base = c["start"], c["start"] + c["duration"], {"trackId": track["id"], "clipId": c["id"]}
        if c["muted"] or end <= a + 1e-6 or start >= b - 1e-6:
            continue
        back = b - MICRO
        tail = {"start": back, "offset": c["offset"] + back - start, "duration": end - back, "fadeIn": 0.0, "fadeOut": min(c["fadeOut"], end - back)}
        head = a - start > MICRO / 2
        before |= head
        if head and end > a + MICRO:
            ops.append({"op": "clip.update", **base, "patch": {"duration": a + MICRO - start, "fadeIn": min(c["fadeIn"], a - start), "fadeOut": 0.0}})
        if end - b > MICRO / 2:
            keep = {k: c[k] for k in ("name", "gainDb", "assetId", "transpose", "stretch")}
            ops.append({"op": "clip.add", "trackId": track["id"], "clip": keep | tail} if head else {"op": "clip.update", **base, "patch": tail})
        elif not head:
            ops.append({"op": "clip.remove", **base})
    return ops, before


class Banco:
    """Un progetto aperto sul banco. Tempi in secondi, audio a 48 kHz stereo (float32, forma [n, 2])."""

    def __init__(self, chiama: Callable[..., Any], progetto: str, use: Callable[..., str] | None = None, person: bool = False) -> None:
        """`use(bench, name, code, params)` runs another tool: only the sandbox gives it (`dentro.py`). `person`: see `say`."""
        self._chiama, self._id, self._use, self._person = chiama, progetto, use, person
        self._letto: dict[str, Any] | None = None
        self._known: dict[tuple, Any] = {}      # answers that hold until the project changes
        self._asked: dict[tuple, int] = {}      # how many short pieces of each track so far
        self._sound: dict[tuple, np.ndarray] = {}       # blocks of sound, the least recently used first: see `audio`

    def _once(self, name: str, **data: Any) -> Any:
        """Each question goes to the other side: a program that asks “bar 9” for every note would spend minutes on it."""
        key = (name, repr(data))
        if key not in self._known:
            self._known[key] = self._chiama(name, progetto=self._id, **data)
        return self._known[key]

    def _on(self, project: str) -> Banco:
        return Banco(self._chiama, project, self._use, self._person)

    # The commonest slips of a program: a whole track where its id goes, “bar 9” where seconds go. Both are clear, so both are fine.

    def _ref(self, track: Any) -> str | None:
        """The track as Plak takes it: a name, an id, or the dict that `track` and `tracks` give. The whole song: None."""
        if isinstance(track, dict) and "id" in track:
            return track["id"]
        if track is not None and not isinstance(track, str):
            raise ValueError(t("A track goes here (its name, its id or what `o.track` gives), not {type}", type=type(track).__name__))
        return None if track in ("master", "everything", "all") else track

    def _stretch(self, start: Any, end: Any) -> tuple[float, float | None]:
        if isinstance(start, str) and end is None:      # “bars 9-16”, “chorus”: a stretch by itself
            return self.span(start)
        return self._at(start), None if end is None else self._at(end)

    def _at(self, when: Any) -> float:
        return self.seconds(when) if isinstance(when, str) else float(when)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        raise AttributeError(t("the bench has no “{name}”. It has: {names}", name=name, names=", ".join(sorted(HELPERS))))

    # --- leggere ---

    @property
    def project(self) -> dict[str, Any]:
        """Il progetto come nell'API: name, bpm, timeSignature, key, duration, downbeats, beats, chords, sections, tracks, master."""
        if self._letto is None:
            self._letto = self._chiama("progetto", progetto=self._id)  # it
        return self._letto

    @_anche(accese="audible")
    def tracks(self, *roles: str, audible: bool = True) -> list[dict[str, Any]]:
        """Le tracce, tutte o di certi ruoli («vocals», «drums», «bass»…). `audible`: solo quelle che si sentono."""
        tutte = self.project["tracks"]
        solo = any(x["solo"] for x in tutte)
        return [x for x in tutte if (not roles or x["role"] in roles) and (not audible or (not x["mute"] and (x["solo"] or not solo)))]

    @_anche(quale="which")
    def track(self, which: str) -> dict[str, Any]:
        """Una traccia per nome, id o parola comune («vocals», «drums», «bass»…). Errore chiaro se non c'è."""
        voluta = self._once("trova", quale=self._ref(which) or str(which))
        return next(x for x in self.project["tracks"] if x["id"] == voluta)

    @_anche(quando="when")
    def seconds(self, when: str | float) -> float:
        """«1:23.5», «bar 9», «bar 9.3», «chorus», «12.5» → secondi."""
        return float(self._once("secondi", quando=when))  # it

    def bar(self, t: float) -> str:
        """Secondi → «9» o «9.3» (battuta.movimento, da 1)."""
        return self._once("battuta", secondi=float(t))  # it

    def beats(self) -> np.ndarray:
        """L'istante di ogni movimento (beat) del brano."""
        return np.array(self._once("movimenti"), dtype=float)

    @_anche(traccia="track", da="start", a="end", asciutta="dry")
    def audio(self, track: str | None = None, start: float = 0.0, end: float | None = None, dry: bool = False) -> np.ndarray:
        """Ciò che si sente: il mix, o una traccia sola (id). `dry`: senza effetti, volume e automazioni."""
        a, b = self._stretch(start, end)
        ref = self._ref(track)
        if b is not None and 0 <= a < b <= self.project["duration"] and b - a <= BLOCK / 2:
            # Many short pieces, one after the other: from the third on they come out of longer ones, already played.
            self._asked[ref, dry] = self._asked.get((ref, dry), 0) + 1
            if self._asked[ref, dry] > 2:
                return self._from_blocks(ref, dry, a, b)
        return self._chiama("audio", progetto=self._id, traccia=ref, da=a, a=b, asciutta=dry)

    def _from_blocks(self, ref: str | None, dry: bool, a: float, b: float) -> np.ndarray:
        first, last = round(a * SR), round(b * SR)
        size, out = round(BLOCK * SR), []
        for n in range(first // size, (last - 1) // size + 1):
            block = self._sound.pop((ref, dry, n), None)
            if block is None:
                while len(self._sound) >= BLOCKS:
                    del self._sound[next(iter(self._sound))]
                block = self._chiama("audio", progetto=self._id, traccia=ref, da=n * BLOCK, a=min((n + 1) * BLOCK, self.project["duration"]), asciutta=dry)
            self._sound[ref, dry, n] = block
            out.append(block[max(0, first - n * size):last - n * size])
        return np.concatenate(out)

    @_anche(traccia="track")
    def lyrics(self, track: str | None = None) -> list[dict[str, Any]]:
        """I versi cantati, se il brano è già stato ascoltato: [{start, end, text, sure, trackId, words: [{start, end, text}]}]. Se no, vuoto."""
        return self._chiama("parole", progetto=self._id, traccia=self._ref(track))

    @_anche(parole="words", traccia="track")
    def phrase(self, words: str, track: str | None = None) -> dict[str, Any]:
        """Dove si dicono queste parole, coi bordi presi dal suono (al centesimo): {start, end, text, like, trackId}. Va bene anche per sapere dove attacca una parola."""
        return self._chiama("frase", progetto=self._id, parole=words, traccia=self._ref(track))

    @_anche(da="start", a="end", traccia="track")
    def hear(self, start: float, end: float | None = None, track: str | None = None) -> list[dict[str, Any]]:
        """Riascolta le voci com'è adesso il montaggio (al massimo 40 s) e dice cosa si capisce: [{text, start, end, sure}]."""
        a, b = self._stretch(start, end)
        return self._chiama("ascolta", progetto=self._id, traccia=self._ref(track), da=a, a=self.project["duration"] if b is None else b)

    @_anche(semitoni="semitones", durata="duration", voce="voice")
    def retune(self, audio: np.ndarray, semitones: float = 0.0, duration: float = 1.0, voice: bool = False) -> np.ndarray:
        """Cambia altezza e durata senza rovinare il suono (`duration` 0.5 = il doppio più veloce). `voice`: tiene il timbro."""
        return self._chiama("intona", audio=np.asarray(audio, np.float32), semitoni=float(semitones), durata=float(duration), voce=bool(voice))

    @_anche(traccia="track", da="start", a="end", asciutta="dry")
    def level(self, track: str | None = None, start: float = 0.0, end: float | None = None, dry: bool = False) -> float:
        """Quanto suona forte un tratto, in dB (RMS)."""
        suono = self.audio(track, start, end, dry)
        return round(20 * float(np.log10(max(1e-6, np.sqrt(np.mean(np.square(suono, dtype=np.float64)))))), 2) if len(suono) else -120.0

    @_anche(progetto="project")
    def other(self, project: str) -> Banco:
        """Un altro progetto (id o nome), solo da leggere."""
        return self._on(self._chiama("altro", quale=project))

    def span(self, when: str | float) -> tuple[float, float]:
        """A stretch of the song → (start, end) in seconds: “bars 9-16”, “chorus”, “12.5-20”, “1:23-1:40”, “bar 9”. Empty: the whole song."""
        a, b = self._chiama("span", project=self._id, when=when)
        return a, b

    def bars(self) -> list[dict[str, Any]]:
        """The real bars: [{n, start, end, beats: [seconds], chord, chords: [{name, start, end, root, bass, tones}], section}].
        `chord` is the longest one, "" if unknown; root, bass and tones are pitch classes, 0 = C."""
        return self._chiama("bars", project=self._id)

    # --- notes and instruments ---

    def notes(self, track: str, start: float = 0.0, end: float | None = None) -> list[dict[str, Any]]:
        """What a track of notes plays: [{pitch, start, end, duration, velocity}], in seconds of the song."""
        a, b = self._stretch(start, end)
        return self._chiama("notes", project=self._id, track=self._ref(track), start=max(0.0, a), end=b)

    def instruments(self, text: str = "") -> list[dict[str, Any]]:
        """Plak's instruments, the fittest first: [{id, name, low, high, role}]."""
        return self._chiama("instruments", text=text)

    def play(self, instrument: str, notes: list[dict[str, Any]], start: float = 0.0) -> np.ndarray:
        """How these notes sound on one of Plak's instruments (id or description), without touching the project. The sound begins at `start`."""
        return self._chiama("play", instrument=instrument, notes=_clean(notes, start))

    def new_part(self, name: str, instrument: str, notes: list[dict[str, Any]], role: str = "", label: str = "") -> str:
        """A new track of notes played by one of Plak's instruments (id or description). The notes are in seconds of the song. Gives its id."""
        found = self.instruments(instrument)
        if not found:
            raise ValueError(t("No instrument for “{text}”", text=instrument[:60]))
        first = min((float(n["start"]) for n in notes), default=0.0)
        written = _clean(notes, first)
        long = max(n["start"] + n["duration"] for n in written)
        ring = min(1.0, max(0.05, self.project["duration"] - first - long))      # room for the last note to fade, without lengthening the song
        clip = {"name": name, "start": first, "duration": long + ring, "notes": written}
        track = {"name": name, "kind": "midi", "role": role or found[0]["role"], "instrument": found[0]["id"], "clips": [clip]}
        return self._add(track, label or t("Added “{name}”", name=name))

    # --- measuring ---

    def check(self, start: float = 0.0, end: float | None = None, at: float | None = None) -> dict[str, Any]:
        """What Plak measures on a stretch: {metrics: {lufs, truePeakDb…}, findings: [{severity, code, message, start, end}], faults: [{severity, kind, text, start, end}]}.
        `faults` (cut words, voices on top of each other, holes, hits out of time around `at`, the middle if not given) only up to 2 minutes, else None."""
        a, b = self._stretch(start, end)
        return self._chiama("check", project=self._id, start=a, end=float(self.project["duration"]) if b is None else b, at=None if at is None else self._at(at))

    def analyze(self, audio: np.ndarray) -> dict[str, Any]:
        """Listens to a sound: {bpm, timeSignature, key, beats, downbeats, chords, sections}, times from its beginning."""
        return self._chiama("analyze", audio=np.asarray(audio, np.float32))

    def transcribe(self, track: str, start: float = 0.0, end: float | None = None) -> list[dict[str, Any]]:
        """The notes heard in an audio track, as `notes` gives them."""
        a, b = self._stretch(start, end)
        return self._chiama("transcribe", project=self._id, track=self._ref(track), start=max(0.0, a), end=b)

    def separate(self, audio: np.ndarray) -> dict[str, np.ndarray]:
        """Splits a sound (at most 3 minutes): {vocals, drums, bass, guitar, piano, other}. Together they give it back."""
        return dict(zip(STEMS, self._chiama("separate", audio=np.asarray(audio, np.float32))))

    def timeline(self, every: str | float = "beat", start: float = 0.0, end: float | None = None, tracks: list[str] | None = None) -> dict[str, Any]:
        """The song instant by instant, every measure on the same steps, ready to compare and combine. `every`: “beat”, “1/2 beat”, “1/4 beat”, “bar”, “2 bars”, “section” or seconds (0.01 and up).
        {start, end, bar, beat, section, chord, words} one array each, one item per step; `mix` and `tracks[name]`: {level, peak, sub, low, mid, high, air} in dB, `width` 0-1 (0 mono),
        `onset` strength of the hit and `onset_at` its second, `pitch` the strongest note (MIDI, nan if none) and `sure` 0-1, `chroma` [steps, 12] from C. `tracks`: only these; else the audible ones."""
        a, b = self._stretch(start, end)
        found = self._chiama("timeline", project=self._id, every=every, start=a, end=b, tracks=None if tracks is None else [self._ref(x) for x in ([tracks] if isinstance(tracks, (str, dict)) else tracks)])
        data, steps = self._chiama("frames"), found["steps"]

        def columns(m: np.ndarray) -> dict[str, Any]:
            return {**{name: m[:, i] for i, name in enumerate(MEASURES)}, "chroma": m[:, len(MEASURES):]}

        out: dict[str, Any] = {k: np.array([s[k] for s in steps]) for k in ("start", "end", "bar", "beat", "section", "chord", "words")}
        named: dict[str, Any] = {}
        for track, m in zip(found["tracks"], data[1:]):
            named[track["name"] if track["name"] not in named else track["id"]] = {"id": track["id"], "role": track["role"], **columns(m)}
        return {**out, "mix": columns(data[0]), "tracks": named}

    # --- trials, variants, other tools ---

    def trial(self) -> Prova:
        """`with o.trial() as t:` a copy to change, hear and measure, which disappears at the end. The project does not change."""
        return Prova(self._chiama, self._chiama("trial", project=self._id), self._use, self._person)

    def variant(self, name: str) -> Banco:
        """A new variant of the project, which stays: a bench on it, that can change it. If the tool stops, it is removed."""
        return self._on(self._chiama("variant", name=name))

    def tool(self, name: str, **params: Any) -> str:
        """Uses another tool, built in or personal, on this same project, and gives the text it returns."""
        if self._use is None:
            raise RuntimeError("tools run only in the sandbox")
        found = self._chiama("tool", name=name, params=params)
        return self._use(self, name, found["code"], found["params"])

    def say(self, text: str, **values: Any) -> str:
        """For the built-in tools: English for Claude, the user's language when someone runs the tool from the Tools window."""
        return t(text, **values) if self._person else text.partition("##")[0].format(**values)

    # --- cambiare (ogni chiamata è un passo che si annulla) ---

    @_anche(operazioni="operations", etichetta="label")
    def apply(self, operations: list[dict[str, Any]], label: str) -> None:
        """Le operazioni del contratto (docs/CONTRACT.md), tutte insieme: un solo passo nello storico."""
        self._chiama("applica", progetto=self._id, operazioni=operations, etichetta=label)
        self._letto = None
        self._known.clear()
        self._sound.clear()
        self._asked.clear()

    @_anche(traccia="track", punti="points")
    def curve(self, track: str, points: list[tuple[float, float]], param: str = "gainDb") -> dict[str, Any]:
        """L'operazione che disegna una curva nel tempo e lascia com'era il resto della traccia. `points`: [(tempo, valore)], il tempo in secondi o “bar 9”; per `gainDb` il valore è il volume
        vero della traccia in dB, non di quanto cambia. `param`: «gainDb», «pan» o «<id effetto>.freq». Si dà ad `apply` con le altre."""
        chi = self.track(track)
        base = chi["gainDb"] if param == "gainDb" else chi["pan"] if param == "pan" else next(
            (e["params"][param.partition(".")[2]] for e in chi["effects"] if e["id"] == param.partition(".")[0]), points[0][1])
        nuovi = [{"time": self._at(s), "value": float(v)} for s, v in points]
        return {"op": "automation.set", "trackId": chi["id"], "param": param, "points": innesta(chi["automation"].get(param, []), nuovi, float(base))}

    def new_audio(self, audio: np.ndarray) -> str:
        """Salva un suono nel progetto e ne dà l'id, da usare come `assetId` di una clip."""
        return self._chiama("nuovo_audio", progetto=self._id, audio=np.asarray(audio, np.float32))

    @_anche(nome="name", inizio="start", ruolo="role", etichetta="label")
    def new_track(self, name: str, audio: np.ndarray, start: float = 0.0, role: str = "fx", label: str = "") -> str:
        """Una traccia nuova con questo suono dentro. Restituisce il suo id."""
        clip = {"start": self._at(start), "duration": len(audio) / SR, "assetId": self.new_audio(audio), "name": name}
        return self._add({"name": name, "kind": "audio", "role": role, "clips": [clip]}, label or t("Added “{name}”", name=name))

    def _add(self, track: dict[str, Any], label: str) -> str:
        before = {x["id"] for x in self.project["tracks"]}
        self.apply([{"op": "track.add", "track": track}], label)
        return next(x["id"] for x in self.project["tracks"] if x["id"] not in before)

    def replace(self, track: str, audio: np.ndarray, start: float, label: str = "") -> None:
        """From `start` on, for as long as `audio` lasts, an audio track sounds like this: the rest of it does not change. The volume, effects and
        automation of the track still apply on top, so work on the sound taken with `o.audio(track, start, end, dry=True)`."""
        chi = self.track(track)
        if chi["kind"] != "audio":
            raise ValueError(t("“{name}” is made of notes: its sound can’t be replaced, change the notes or add a track", name=chi["name"]))
        new = np.array(audio, np.float32)
        new = np.stack([new, new], 1) if new.ndim == 1 else new
        if len(new) < SR // 100:
            raise ValueError(t("The sound is too short"))
        a = max(0, round(self._at(start) * SR)) / SR
        b = a + len(new) / SR
        name = next((c["name"] for c in chi["clips"] if c["start"] <= a < c["start"] + c["duration"]), "") or chi["name"]
        ops, joins = _without(chi, a, b)
        # a sound that starts from inside its asset is one the engine fades in: one sample is enough to say so
        sound = self.new_audio(np.concatenate([new[:1], new]) if joins else new)
        clip = {"name": name, "start": a, "offset": 1 / SR if joins else 0.0, "duration": b - a, "assetId": sound}
        self.apply([*ops, {"op": "clip.add", "trackId": chi["id"], "clip": clip}], label or t("New sound on “{name}” from bar {bar}", name=chi["name"], bar=self.bar(a)))

    def mark(self, time: float, text: str, end: float | None = None) -> None:
        """A marker with a note on the timeline, or on a stretch if there is `end`."""
        marker = {"start": self._at(time), "end": None if end is None else self._at(end), "text": str(text)[:200], "by": "claude"}
        self.apply([{"op": "marker.add", "marker": marker}], t("Marker “{text}”", text=str(text)[:40]))

    @_anche(quanto="amount", testo="text")
    def progress(self, amount: float, text: str = "") -> None:
        """Dove si è arrivati, da 0 a 1."""
        self._chiama("avanza", quanto=float(amount), testo=str(text))

    # --- i nomi di prima ---
    progetto = project
    tracce = tracks
    traccia = track
    secondi = seconds
    battuta = bar
    movimenti = beats
    parole = lyrics
    frase = phrase
    ascolta = hear
    intona = retune
    livello = level
    altro = other
    applica = apply
    curva = curve
    nuovo_audio = new_audio
    nuova_traccia = new_track
    avanza = progress


_OLD = {"progetto", "tracce", "traccia", "secondi", "battuta", "movimenti", "parole", "frase", "ascolta", "intona", "livello", "altro", "applica", "curva", "nuovo_audio", "nuova_traccia", "avanza"}  # it
HELPERS = {k for k in vars(Banco) if not k.startswith("_")} - _OLD


class Prova(Banco):
    """A trial copy. Without `with` it works too: Plak throws it away when the program ends (`Ospite.tidy`)."""

    def __enter__(self) -> Prova:
        return self

    def __exit__(self, *_: Any) -> None:
        self._chiama("discard", project=self._id)
