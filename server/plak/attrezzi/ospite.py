"""Chi risponde al Banco: legge e cambia il progetto vero, dentro al demone. Le richieste sono solo quelle di RICHIESTE."""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from plak.core.errors import PlakError
from plak.core.lang import t
from plak.core.models import SAMPLE_RATE, Project

LONGEST = 20 * 60 * SAMPLE_RATE


class Ospite:
    """`lavoro`: il progetto che si può cambiare; gli altri si leggono e basta."""

    RICHIESTE = ("progetto", "trova", "secondi", "battuta", "movimenti", "audio", "parole", "frase", "ascolta", "intona", "altro", "applica", "nuovo_audio", "avanza")  # it

    def __init__(self, store: Any, lavoro: str, avanza: Callable[[float, str], None] | None = None, autore: str = "claude",
                 annullato: Callable[[], bool] | None = None) -> None:
        self.store, self.lavoro, self.autore, self.annullato = store, lavoro, autore, annullato
        self.passi: list[int] = []      # le modifiche fatte fin qui: se il lavoro si ferma a metà si tolgono
        self._avanza = avanza or (lambda *_: None)
        self._uno = threading.Lock()

    def __call__(self, nome: str, **dati: Any) -> Any:
        if nome not in self.RICHIESTE:
            raise PlakError(t("The bench can’t do “{name}”", name=nome))
        with self._uno:
            try:
                return getattr(self, f"_{nome}" if nome != "avanza" else "_segna")(**dati)
            except Exception as exc:
                if type(exc).__name__ == "ToolError":       # tracce e tempi si cercano col codice degli strumenti: il testo è già quello giusto
                    raise PlakError(str(exc)) from None
                raise

    def _json(self, progetto: str) -> dict[str, Any]:
        return self.store.get(progetto).json_dict()

    def _mio(self, progetto: str) -> None:
        if progetto != self.lavoro:
            raise PlakError(t("This tool can only change the project it works on"))

    def _griglia(self, progetto: str):
        from plak.mcp.timeline import Grid

        return Grid(self._json(progetto))

    def _progetto(self, progetto: str) -> dict[str, Any]:
        return self._json(progetto)

    def _trova(self, progetto: str, quale: str) -> str:
        from plak.mcp import tracks

        brano, voluta = self._json(progetto), str(quale)
        # «vocals» trova anche la traccia che si chiama «Voce», prima di cercare per ruolo (dove le tracce possono essere più d'una)
        if (parole := tracks.ROLE_WORDS.get(voluta)) and not any(tracks.fold(x["name"]) == voluta for x in brano["tracks"]):
            uguali = [x for x in brano["tracks"] if tracks.fold(x["name"]) in parole]
            if len(uguali) == 1:
                return uguali[0]["id"]
        return tracks.find(brano, voluta)["id"]

    def _secondi(self, progetto: str, quando: str | float) -> float:
        return self._griglia(progetto).time(quando)

    def _battuta(self, progetto: str, secondi: float) -> str:
        return self._griglia(progetto).label(secondi)

    def _movimenti(self, progetto: str) -> list[float]:
        p: Project = self.store.get(progetto)
        if p.beats:
            return list(p.beats)
        step = 60 / p.bpm
        return [i * step for i in range(int(p.duration / step) + 1)]

    def _audio(self, progetto: str, traccia: str | None, da: float, a: float | None, asciutta: bool) -> np.ndarray:
        from plak.core import handlers, mixdown

        traccia = self._voce(progetto, traccia)
        handlers.settle(self.store, progetto, self.annullato, 60)       # le note appena scritte si sentono solo a resa finita
        p: Project = self.store.get(progetto)
        end = min(p.duration, a if a is not None else p.duration)
        if (end - da) * SAMPLE_RATE > LONGEST:
            raise PlakError(t("Too much audio at once: at most 20 minutes"))
        if traccia:         # da sola si sente anche se è muta
            plain = {"effects": [], "automation": {}, "gain_db": 0.0, "pan": 0.0} if asciutta else {}
            p = p.model_copy(update={"tracks": [x.model_copy(update={"mute": False, "solo": False, **plain}) if x.id == traccia else x for x in p.tracks]})
        return mixdown.render(p, max(0.0, da), end, track_ids=[traccia] if traccia else None, apply_master=not traccia)

    def _parole(self, progetto: str, traccia: str | None) -> list[dict[str, Any]]:
        from plak.music import lyrics

        return lyrics.sheet(self.store.get(progetto), traccia)

    def _voce(self, progetto: str, traccia: str | None) -> str | None:
        return self._trova(progetto, traccia) if traccia else None

    def _frase(self, progetto: str, parole: str, traccia: str | None) -> dict[str, Any]:
        from plak.remix import hear

        return hear.phrase(self.store.get(progetto), parole, self._voce(progetto, traccia), self.annullato)

    def _ascolta(self, progetto: str, traccia: str | None, da: float, a: float) -> list[dict[str, Any]]:
        from plak.remix import hear

        return hear.sung(self.store.get(progetto), da, a, self._voce(progetto, traccia), self.annullato)

    def _intona(self, audio: np.ndarray, semitoni: float, durata: float, voce: bool) -> np.ndarray:
        from plak.instruments import stretch

        try:
            return stretch.process(audio, semitoni, durata, voce)
        except ValueError as exc:
            raise PlakError(str(exc)) from None

    def _altro(self, quale: str) -> str:
        rows, name = self.store.list_projects(), quale.casefold().strip()
        # «Pablo» è il brano, non il remix che lo ha nel titolo: prima il nome esatto, poi un altro progetto, non una variante, col nome più corto
        near = sorted((r for r in rows if name in r["name"].casefold()),
                      key=lambda r: (r["name"].casefold() != name, r["id"] == self.lavoro, bool(r.get("parent")), len(r["name"])))
        found = [r["id"] for r in rows if r["id"] == quale] or [r["id"] for r in near]
        if not found:
            raise PlakError(t("There is no project “{name}”", name=quale[:60]))
        return found[0]

    def _applica(self, progetto: str, operazioni: list[dict[str, Any]], etichetta: str) -> None:
        self._mio(progetto)
        operazioni = [self._nomi(progetto, op) for op in operazioni]
        fatto = self.store.apply_json(progetto, operazioni, label=str(etichetta)[:80], author=self.autore)
        self.passi.append(json.loads(fatto)["revision"])

    def _nomi(self, progetto: str, op: dict[str, Any]) -> dict[str, Any]:
        """Dove va l'id di una traccia vale anche il suo nome."""
        for k in ("trackId", "target"):
            if isinstance(ref := op.get(k), str) and ref != "master" and not ref.startswith("trk_"):
                op = {**op, k: self._trova(progetto, ref)}
        return op

    def _nuovo_audio(self, progetto: str, audio: np.ndarray) -> str:
        self._mio(progetto)
        sound = np.asarray(audio, np.float32)
        if sound.ndim == 1:
            sound = np.stack([sound, sound], 1)
        if sound.ndim != 2 or sound.shape[1] != 2 or not 0 < len(sound) <= LONGEST:
            raise PlakError(t("The sound must be stereo ([n, 2]) and shorter than 20 minutes"))
        return self.store.add_asset(progetto, np.clip(np.nan_to_num(sound), -8, 8)).id

    def _segna(self, quanto: float, testo: str) -> None:
        self._avanza(min(1.0, max(0.0, quanto)), str(testo)[:120])
