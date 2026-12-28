"""Ciò che un attrezzo ha in mano. Ogni richiesta passa da `chiama(nome, **dati)`, che risponde dall'altra parte (`ospite.py`)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

SR = 48_000


def innesta(vecchi: list[dict[str, float]], nuovi: list[dict[str, float]], base: float) -> list[dict[str, float]]:
    """Una curva messa dentro a un'altra: fuori dai tempi di `nuovi` resta com'era. `base`: quanto vale dove non c'è nessun punto."""
    nuovi = sorted(nuovi, key=lambda p: p["time"])
    da, a = nuovi[0]["time"], nuovi[-1]["time"]

    def vale(t: float) -> float:
        return float(np.interp(t, [p["time"] for p in vecchi], [p["value"] for p in vecchi])) if vecchi else base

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
    def progetto(self) -> dict[str, Any]:
        """Il progetto come nell'API: name, bpm, timeSignature, key, duration, downbeats, beats, chords, sections, tracks, master."""
        if self._letto is None:
            self._letto = self._chiama("progetto", progetto=self._id)
        return self._letto

    def tracce(self, *ruoli: str, accese: bool = True) -> list[dict[str, Any]]:
        """Le tracce, tutte o di certi ruoli («vocals», «drums», «bass»…). `accese`: solo quelle che si sentono."""
        tutte = self.progetto["tracks"]
        solo = any(t["solo"] for t in tutte)
        return [t for t in tutte if (not ruoli or t["role"] in ruoli) and (not accese or (not t["mute"] and (t["solo"] or not solo)))]

    def traccia(self, quale: str) -> dict[str, Any]:
        """Una traccia per nome, id o parola comune («voce», «batteria», «basso»…). Errore chiaro se non c'è."""
        voluta = self._chiama("trova", progetto=self._id, quale=quale)
        return next(t for t in self.progetto["tracks"] if t["id"] == voluta)

    def secondi(self, quando: str | float) -> float:
        """«1:23.5», «battuta 9», «battuta 9.3», «ritornello», «12.5» → secondi."""
        return float(self._chiama("secondi", progetto=self._id, quando=quando))

    def battuta(self, t: float) -> str:
        """Secondi → «9» o «9.3» (battuta.movimento, da 1)."""
        return self._chiama("battuta", progetto=self._id, secondi=float(t))

    def movimenti(self) -> np.ndarray:
        """L'istante di ogni movimento (beat) del brano."""
        return np.asarray(self._chiama("movimenti", progetto=self._id), dtype=float)

    def audio(self, traccia: str | None = None, da: float = 0.0, a: float | None = None, asciutta: bool = False) -> np.ndarray:
        """Ciò che si sente: il mix, o una traccia sola (id). `asciutta`: senza effetti, volume e automazioni."""
        return self._chiama("audio", progetto=self._id, traccia=traccia, da=float(da), a=None if a is None else float(a), asciutta=asciutta)

    def parole(self, traccia: str | None = None) -> list[dict[str, Any]]:
        """I versi cantati, se il brano è già stato ascoltato: [{start, end, text, sure, trackId, words: [{start, end, text}]}]. Se no, vuoto."""
        return self._chiama("parole", progetto=self._id, traccia=traccia)

    def frase(self, parole: str, traccia: str | None = None) -> dict[str, Any]:
        """Dove si dicono queste parole, coi bordi presi dal suono (al centesimo): {start, end, text, like, trackId}. Va bene anche per sapere dove attacca una parola."""
        return self._chiama("frase", progetto=self._id, parole=parole, traccia=traccia)

    def ascolta(self, da: float, a: float, traccia: str | None = None) -> list[dict[str, Any]]:
        """Riascolta le voci com'è adesso il montaggio (al massimo 40 s) e dice cosa si capisce: [{text, start, end, sure}]."""
        return self._chiama("ascolta", progetto=self._id, traccia=traccia, da=float(da), a=float(a))

    def intona(self, audio: np.ndarray, semitoni: float = 0.0, durata: float = 1.0, voce: bool = False) -> np.ndarray:
        """Cambia altezza e durata senza rovinare il suono (`durata` 0.5 = il doppio più veloce). `voce`: tiene il timbro."""
        return self._chiama("intona", audio=np.asarray(audio, np.float32), semitoni=float(semitoni), durata=float(durata), voce=bool(voce))

    def livello(self, traccia: str | None = None, da: float = 0.0, a: float | None = None, asciutta: bool = False) -> float:
        """Quanto suona forte un tratto, in dB (RMS)."""
        suono = self.audio(traccia, da, a, asciutta)
        return round(20 * float(np.log10(max(1e-6, np.sqrt(np.mean(np.square(suono, dtype=np.float64)))))), 2) if len(suono) else -120.0

    def altro(self, progetto: str) -> Banco:
        """Un altro progetto (id o nome), solo da leggere."""
        return Banco(self._chiama, self._chiama("altro", quale=progetto))

    # --- cambiare (ogni chiamata è un passo che si annulla) ---

    def applica(self, operazioni: list[dict[str, Any]], etichetta: str) -> None:
        """Le operazioni del contratto (docs/CONTRACT.md), tutte insieme: un solo passo nello storico."""
        self._chiama("applica", progetto=self._id, operazioni=operazioni, etichetta=etichetta)
        self._letto = None

    def curva(self, traccia: str, punti: list[tuple[float, float]], param: str = "gainDb") -> dict[str, Any]:
        """L'operazione che disegna una curva nel tempo e lascia com'era il resto della traccia. `punti`: [(secondi, valore)]; per `gainDb` il valore è il volume
        vero della traccia in dB, non di quanto cambia. `param`: «gainDb», «pan» o «<id effetto>.freq». Si dà ad `applica` con le altre."""
        t = self.traccia(traccia)
        base = t["gainDb"] if param == "gainDb" else t["pan"] if param == "pan" else next(
            (e["params"][param.partition(".")[2]] for e in t["effects"] if e["id"] == param.partition(".")[0]), punti[0][1])
        nuovi = [{"time": float(s), "value": float(v)} for s, v in punti]
        return {"op": "automation.set", "trackId": t["id"], "param": param, "points": innesta(t["automation"].get(param, []), nuovi, float(base))}

    def nuovo_audio(self, audio: np.ndarray) -> str:
        """Salva un suono nel progetto e ne dà l'id, da usare come `assetId` di una clip."""
        return self._chiama("nuovo_audio", progetto=self._id, audio=np.asarray(audio, np.float32))

    def nuova_traccia(self, nome: str, audio: np.ndarray, inizio: float = 0.0, ruolo: str = "fx", etichetta: str = "") -> str:
        """Una traccia nuova con questo suono dentro. Restituisce il suo id."""
        clip = {"start": float(inizio), "duration": len(audio) / SR, "assetId": self.nuovo_audio(audio), "name": nome}
        prima = {t["id"] for t in self.progetto["tracks"]}
        self.applica([{"op": "track.add", "track": {"name": nome, "kind": "audio", "role": ruolo, "clips": [clip]}}], etichetta or f"Aggiunta «{nome}»")
        return next(t["id"] for t in self.progetto["tracks"] if t["id"] not in prima)

    def avanza(self, quanto: float, testo: str = "") -> None:
        """Dove si è arrivati, da 0 a 1."""
        self._chiama("avanza", quanto=float(quanto), testo=str(testo))
