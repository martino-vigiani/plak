"""Ciò che un attrezzo ha in mano. Ogni richiesta passa da `chiama(nome, **dati)`, che risponde dall'altra parte (`ospite.py`).

I nomi sono inglesi; quelli italiani di prima (metodi e argomenti) valgono ancora, perché gli attrezzi già scritti li usano."""
from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

import numpy as np

from plak.core.lang import t

SR = 48_000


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


class Banco:
    """Un progetto aperto sul banco. Tempi in secondi, audio a 48 kHz stereo (float32, forma [n, 2])."""

    def __init__(self, chiama: Callable[..., Any], progetto: str) -> None:
        self._chiama, self._id = chiama, progetto
        self._letto: dict[str, Any] | None = None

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
        voluta = self._chiama("trova", progetto=self._id, quale=which)
        return next(x for x in self.project["tracks"] if x["id"] == voluta)

    @_anche(quando="when")
    def seconds(self, when: str | float) -> float:
        """«1:23.5», «bar 9», «bar 9.3», «chorus», «12.5» → secondi."""
        return float(self._chiama("secondi", progetto=self._id, quando=when))  # it

    def bar(self, t: float) -> str:
        """Secondi → «9» o «9.3» (battuta.movimento, da 1)."""
        return self._chiama("battuta", progetto=self._id, secondi=float(t))  # it

    def beats(self) -> np.ndarray:
        """L'istante di ogni movimento (beat) del brano."""
        return np.asarray(self._chiama("movimenti", progetto=self._id), dtype=float)

    @_anche(traccia="track", da="start", a="end", asciutta="dry")
    def audio(self, track: str | None = None, start: float = 0.0, end: float | None = None, dry: bool = False) -> np.ndarray:
        """Ciò che si sente: il mix, o una traccia sola (id). `dry`: senza effetti, volume e automazioni."""
        return self._chiama("audio", progetto=self._id, traccia=track, da=float(start), a=None if end is None else float(end), asciutta=dry)

    @_anche(traccia="track")
    def lyrics(self, track: str | None = None) -> list[dict[str, Any]]:
        """I versi cantati, se il brano è già stato ascoltato: [{start, end, text, sure, trackId, words: [{start, end, text}]}]. Se no, vuoto."""
        return self._chiama("parole", progetto=self._id, traccia=track)

    @_anche(parole="words", traccia="track")
    def phrase(self, words: str, track: str | None = None) -> dict[str, Any]:
        """Dove si dicono queste parole, coi bordi presi dal suono (al centesimo): {start, end, text, like, trackId}. Va bene anche per sapere dove attacca una parola."""
        return self._chiama("frase", progetto=self._id, parole=words, traccia=track)

    @_anche(da="start", a="end", traccia="track")
    def hear(self, start: float, end: float, track: str | None = None) -> list[dict[str, Any]]:
        """Riascolta le voci com'è adesso il montaggio (al massimo 40 s) e dice cosa si capisce: [{text, start, end, sure}]."""
        return self._chiama("ascolta", progetto=self._id, traccia=track, da=float(start), a=float(end))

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
        return Banco(self._chiama, self._chiama("altro", quale=project))

    # --- cambiare (ogni chiamata è un passo che si annulla) ---

    @_anche(operazioni="operations", etichetta="label")
    def apply(self, operations: list[dict[str, Any]], label: str) -> None:
        """Le operazioni del contratto (docs/CONTRACT.md), tutte insieme: un solo passo nello storico."""
        self._chiama("applica", progetto=self._id, operazioni=operations, etichetta=label)
        self._letto = None

    @_anche(traccia="track", punti="points")
    def curve(self, track: str, points: list[tuple[float, float]], param: str = "gainDb") -> dict[str, Any]:
        """L'operazione che disegna una curva nel tempo e lascia com'era il resto della traccia. `points`: [(secondi, valore)]; per `gainDb` il valore è il volume
        vero della traccia in dB, non di quanto cambia. `param`: «gainDb», «pan» o «<id effetto>.freq». Si dà ad `apply` con le altre."""
        chi = self.track(track)
        base = chi["gainDb"] if param == "gainDb" else chi["pan"] if param == "pan" else next(
            (e["params"][param.partition(".")[2]] for e in chi["effects"] if e["id"] == param.partition(".")[0]), points[0][1])
        nuovi = [{"time": float(s), "value": float(v)} for s, v in points]
        return {"op": "automation.set", "trackId": chi["id"], "param": param, "points": innesta(chi["automation"].get(param, []), nuovi, float(base))}

    def new_audio(self, audio: np.ndarray) -> str:
        """Salva un suono nel progetto e ne dà l'id, da usare come `assetId` di una clip."""
        return self._chiama("nuovo_audio", progetto=self._id, audio=np.asarray(audio, np.float32))

    @_anche(nome="name", inizio="start", ruolo="role", etichetta="label")
    def new_track(self, name: str, audio: np.ndarray, start: float = 0.0, role: str = "fx", label: str = "") -> str:
        """Una traccia nuova con questo suono dentro. Restituisce il suo id."""
        clip = {"start": float(start), "duration": len(audio) / SR, "assetId": self.new_audio(audio), "name": name}
        prima = {x["id"] for x in self.project["tracks"]}
        self.apply([{"op": "track.add", "track": {"name": name, "kind": "audio", "role": role, "clips": [clip]}}], label or t("Added “{name}”", name=name))
        return next(x["id"] for x in self.project["tracks"] if x["id"] not in prima)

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
