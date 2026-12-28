"""Chi risponde al Banco: legge e cambia il progetto vero, dentro al demone. Le richieste sono solo quelle di RICHIESTE."""
from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import numpy as np

from plak.core import files, paths
from plak.core.draft import draft
from plak.core.errors import PlakError
from plak.core.jobs import JobCancelled
from plak.core.lang import t
from plak.core.models import SAMPLE_RATE, Project

LONGEST = 20 * 60 * SAMPLE_RATE
PLAYED = 10 * 60.0          # seconds of notes played in one go
SEPARATED = 3 * 60          # seconds: six stems of this length already take 400 MB on both sides
CHECKED = 2 * 60.0          # beyond this the hits and voices are not compared, only the sound is measured
OPEN, TRIALS, VARIANTS = 3, 60, 4
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")


class Ospite:
    """`lavoro`: il progetto che si può cambiare, con le prove e le varianti che ne nascono qui; gli altri si leggono e basta."""

    RICHIESTE = ("progetto", "trova", "secondi", "battuta", "movimenti", "audio", "parole", "frase", "ascolta", "intona", "altro", "applica", "nuovo_audio", "avanza",  # it
                 "span", "bars", "notes", "instruments", "play", "check", "analyze", "transcribe", "separate", "trial", "discard", "variant", "tool", "timeline", "frames")

    def __init__(self, store: Any, lavoro: str, avanza: Callable[[float, str], None] | None = None, autore: str = "claude",
                 annullato: Callable[[], bool] | None = None, alone: Callable[..., Any] | None = None) -> None:
        """`alone(work, stop)`: runs `work` when no other large model is computing (`JobContext.alone`)."""
        self.store, self.lavoro, self.autore, self.annullato = store, lavoro, autore, annullato
        self.passi: list[int] = []      # le modifiche fatte fin qui: se il lavoro si ferma a metà si tolgono
        self.variants: list[dict[str, str]] = []
        self.deadline = float("inf")    # `recinto` sets it: no request may last longer than the tool itself
        self._drafts: dict[str, Any] = {}
        self._tried = 0
        self._numbers: np.ndarray | None = None
        self._alone = alone or (lambda work, stop: work())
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
        if progetto != self.lavoro and progetto not in self._drafts and all(progetto != v["id"] for v in self.variants):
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
        if quale in self._drafts:       # one this same tool has just made
            return quale
        found = [r["id"] for r in rows if r["id"] == quale] or [r["id"] for r in near]
        if not found:
            raise PlakError(t("There is no project “{name}”", name=quale[:60]))
        return found[0]

    def _applica(self, progetto: str, operazioni: list[dict[str, Any]], etichetta: str) -> None:
        self._mio(progetto)
        operazioni = [self._nomi(progetto, op) for op in operazioni]
        fatto = self.store.apply_json(progetto, operazioni, label=str(etichetta)[:80], author=self.autore)
        if progetto == self.lavoro:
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
        if not np.isfinite(sound).all():    # turned into silence it would look like a job well done
            raise PlakError(t("The sound has broken samples (NaN or infinite): usually a root or logarithm of a number below zero, or a division by zero"))
        return self.store.add_asset(progetto, np.clip(sound, -8, 8)).id

    # --- time and notes -------------------------------------------------------------

    def _span(self, project: str, when: str | float) -> list[float]:
        """A stretch as a person or Claude writes it: “bars 9-16”, “chorus”, “12.5-20”, “1:23-1:40”, a marker with an end, one bar. Empty: the whole song."""
        grid, text = self._griglia(project), str(when).replace("–", "-").replace("—", "-").strip()
        if not text:
            return [0.0, float(grid.project["duration"])]
        if found := re.fullmatch(r"([\d.:,]+)\s*s?\s*-\s*([\d.:,]+)\s*s?", text):
            a, b = grid.time(found[1]), grid.time(found[2])
        elif one := re.fullmatch(r"(?:bar|battuta)\s*(\d+)", text, re.I):  # it
            a, b = grid.bar_start(int(one[1])), grid.bar_start(int(one[1]) + 1)
        else:
            sides = re.fullmatch(r"(.+?)\s+-\s+(.+)", text)
            try:
                a, b = grid.span(text, "")
            except Exception:       # not a name nor “bars 9-16”: perhaps two moments
                if not sides:
                    raise
                a, b = grid.time(sides[1]), grid.time(sides[2])
        if a is None or b is None or b <= a:
            raise PlakError(t("“{when}” isn’t a stretch: write “bars 9-16”, “12.5-20” or the name of a section", when=text[:60]))
        return [a, b]

    def _bars(self, project: str) -> list[dict[str, Any]]:
        from plak.music.theory import loose_chord

        grid, beats = self._griglia(project), self._movimenti(project)
        p, out = grid.project, []
        said = {c["name"]: loose_chord(c["name"]) for c in p["chords"]}
        read = {name: {"root": h.root, "bass": h.bass, "tones": sorted({(h.root + i) % 12 for i in h.intervals})} if h else {"root": None, "bass": None, "tones": []}
                for name, h in said.items()}
        while len(out) < 3000 and (start := grid.bar_start(len(out) + 1)) < p["duration"] - 0.02:
            end = grid.bar_start(len(out) + 2)
            chords = [{"name": c["name"], "start": max(start, c["start"]), "end": min(end, c["end"]), **read[c["name"]]}
                      for c in p["chords"] if min(end, c["end"]) - max(start, c["start"]) > 0.02]
            middle = (start + end) / 2
            out.append({"n": len(out) + 1, "start": start, "end": end, "beats": [b for b in beats if start - 0.02 <= b < end - 0.02], "chords": chords,
                        "chord": max(chords, key=lambda c: c["end"] - c["start"])["name"] if chords else "",
                        "section": next((s["label"] for s in p["sections"] if s["start"] <= middle < s["end"]), "")})
        return out

    def _notes(self, project: str, track: str, start: float, end: float | None) -> list[dict[str, Any]]:
        from plak.music import work

        found = self._own(project, track)
        if found.kind != "midi":
            raise PlakError(t("“{name}” is audio, not notes: `transcribe` hears them", name=found.name))
        return self._written(work.written_notes(found, start, end if end is not None else float("inf")))

    def _own(self, project: str, track: str) -> Any:
        wanted = self._trova(project, track)
        return next(x for x in self.store.get(project).tracks if x.id == wanted)

    @staticmethod
    def _written(notes: list[Any]) -> list[dict[str, Any]]:
        return [{"pitch": n.pitch, "start": round(n.start, 4), "end": round(n.start + n.duration, 4), "duration": round(n.duration, 4), "velocity": round(n.velocity, 3)} for n in notes]

    # --- instruments ------------------------------------------------------------------

    def _instruments(self, text: str) -> list[dict[str, Any]]:
        from plak.instruments import catalog
        from plak.mcp import instruments

        ready = {i.id: i.json_dict() for i in catalog.list_instruments()}
        found = [ready[text]] if text in ready else [ready[i.id] for i in catalog.search(text) if i.id in ready] if text else list(ready.values())
        return [{"id": i["id"], "name": i["name"], "low": i["low"], "high": i["high"], "role": instruments.role(i)} for i in found[:40]]

    def _play(self, instrument: str, notes: list[dict[str, Any]]) -> np.ndarray:
        if max(n["start"] + n["duration"] for n in notes) > PLAYED:
            raise PlakError(t("Too much to play at once: at most {n} minutes", n=round(PLAYED / 60)))
        if not (found := self._instruments(instrument)):
            raise PlakError(t("No instrument for “{text}”", text=instrument[:60]))
        # the same process and the same sound a track of notes gets
        return self._worker("plak.core.renderer:play", {"instrument": found[0]["id"], "notes": [[n["pitch"], n["start"], n["duration"], n["velocity"]] for n in notes]},
                            affinity=found[0]["id"])

    def _worker(self, target: str, arguments: dict[str, Any], **more: Any) -> Any:
        from plak.core.workers import WorkerCancelled, workers

        try:
            return workers.call(target, arguments, cancelled=self._stop, **more)
        except WorkerCancelled:
            raise self._stopped() from None

    def _stop(self) -> bool:
        return bool(self.annullato and self.annullato()) or time.monotonic() > self.deadline

    def _stopped(self) -> Exception:
        return JobCancelled() if self.annullato and self.annullato() else PlakError(t("This is taking too long for one tool"))

    # --- measuring --------------------------------------------------------------------

    def _check(self, project: str, start: float, end: float, at: float | None) -> dict[str, Any]:
        """The report of `listen_back` and the faults of `check_transition` (without reading the words again)."""
        from plak.core import handlers, mixdown
        from plak.remix import seam

        handlers.settle(self.store, project, self.annullato, 60)
        p: Project = self.store.get(project)
        start, end = max(0.0, start), min(end, p.duration)
        if end - start < 0.5:
            raise PlakError(t("The point is outside the song"))
        if (end - start) * SAMPLE_RATE > LONGEST:
            raise PlakError(t("Too much audio at once: at most 20 minutes"))
        heard = self._worker("plak.core.mixdown:listen", {"project": p.json_dict(), "start": start, "end": end})
        out = {"start": start, "end": end, "metrics": heard["metrics"], "faults": None,
               "findings": [{k: f[k] for k in ("severity", "code", "message", "start", "end")} for f in heard["findings"]]}
        if end - start <= CHECKED:
            half = (end - start) / 2
            middle = start + half if at is None else max(start, min(at, end))
            faults = seam.inspect(p, middle, max(middle - start, end - middle), mixdown.render)["faults"]
            out["faults"] = [{k: f[k] for k in ("severity", "kind", "text", "start", "end")} for f in faults if f["end"] > start and f["start"] < end]
        for f in (*out["findings"], *(out["faults"] or [])):
            f["severity"] = SEVERITY.get(f["severity"], f["severity"])
        return out

    def _timeline(self, project: str, every: str | float, start: float, end: float | None, tracks: list[str] | None) -> dict[str, Any]:
        from plak.core import handlers
        from plak.core.workers import WorkerCancelled
        from plak.music import frames

        handlers.settle(self.store, project, self.annullato, 60)
        p: Project = self.store.get(project)
        try:
            found = frames.read(p, max(0.0, start), p.duration if end is None else min(end, p.duration), every,
                                None if tracks is None else [self._trova(project, x) for x in tracks], cancelled=self._stop)
        except WorkerCancelled:
            raise self._stopped() from None
        self._numbers = found["data"]
        return {k: v for k, v in found.items() if k != "data"}

    def _frames(self) -> np.ndarray:
        """The measures of the last `timeline`: they travel as numbers, not as text."""
        data, self._numbers = self._numbers, None
        if data is None:
            raise PlakError(t("Ask for the timeline first"))
        return data

    def _model(self, name: str, missing: bool, work: Callable[[], Any]) -> Any:
        """A large model: never together with another one, never downloaded from here."""
        from plak.media.processo import Annullato

        if missing:
            raise PlakError(t("The model for this isn’t on this Mac yet ({name}): use the same function once in Plak and it gets downloaded", name=name))
        try:
            return self._alone(work, lambda: time.monotonic() > self.deadline)
        except (JobCancelled, Annullato):
            raise self._stopped() from None

    def _analyze(self, audio: np.ndarray) -> dict[str, Any]:
        from plak.media import analysis

        found = self._model(t("tempo and chords"), analysis.da_scaricare() > 0, lambda: analysis.analyze(_stereo(audio), cancelled=self._stop))
        return json.loads(json.dumps({"bpm": found["bpm"], "timeSignature": found["time_signature"], **{k: found[k] for k in ("key", "beats", "downbeats", "chords", "sections")}}))

    def _transcribe(self, project: str, track: str, start: float, end: float | None) -> list[dict[str, Any]]:
        from plak.core import handlers, ram
        from plak.music import transcribe_env

        found = self._own(project, track)
        if found.kind == "midi":
            return self._notes(project, track, start, end)
        handlers.settle(self.store, project, self.annullato, 60)
        p = self.store.get(project).json_dict()

        def work() -> dict[str, Any]:
            ram.only("trascrizione")  # it
            return self._worker("plak.music.work:transcribe_track", {"project": p, "track_id": found.id, "start": start, "end": end, "threads": paths.threads()})

        made = self._model(t("notes"), not transcribe_env.ready(), work)
        return [{"pitch": n["pitch"], "start": round(n["start"] + made["start"], 4), "end": round(n["start"] + made["start"] + n["duration"], 4),
                 "duration": round(n["duration"], 4), "velocity": round(n["velocity"], 3)} for n in made["notes"]]

    def _separate(self, audio: np.ndarray) -> np.ndarray:
        """[stem, n, 2], the stems in the order of STEMS."""
        from plak.media import separation

        if len(audio) > SEPARATED * SAMPLE_RATE:
            raise PlakError(t("Too much to separate at once: at most {n} minutes", n=SEPARATED // 60))
        stems = self._model(t("separation"), not separation.convertito("6stem").exists(), lambda: separation.separate(_stereo(audio), cancelled=self._stop))
        return np.stack([stems[name] for name in STEMS])

    # --- copies -----------------------------------------------------------------------

    def _trial(self, project: str) -> str:
        self._mio(project)
        self._tried += 1
        if len(self._drafts) >= OPEN or self._tried > TRIALS:
            raise PlakError(t("Too many trial copies: at most {open} open together and {n} in all", open=OPEN, n=TRIALS))
        return self._copy(project)

    def _copy(self, project: str) -> str:
        opened = draft(self.store, project)
        made = opened.__enter__()
        self._drafts[made] = opened
        return made

    def _discard(self, project: str) -> None:
        if opened := self._drafts.pop(project, None):
            opened.__exit__(None, None, None)

    def _variant(self, name: str) -> str:
        if len(self.variants) >= VARIANTS:
            raise PlakError(t("Too many variants for one tool: at most {n}", n=VARIANTS))
        from plak.core.store import HIDDEN

        hidden = self.lavoro.startswith(HIDDEN)       # a test, or a program tried on a copy: the variant is a trial too
        made = self._copy(self.lavoro) if hidden else self.store.fork(self.lavoro, name=name.strip()[:80], author=self.autore).id
        self.variants.append({"id": made, "name": name.strip()[:80] if hidden else self.store.get(made).name})
        return made

    def tidy(self, failed: bool = False) -> None:
        """At the end nothing is left of the trials; if the tool stopped, not even its variants."""
        for made in list(self._drafts):
            with suppress(Exception):
                self._discard(made)
        if failed:
            from plak.core.store import trash_dir

            for v in self.variants:
                with suppress(Exception):
                    self.store.delete(v["id"])
                    files.remove(trash_dir() / v["id"], paths.projects_dir())
            self.variants = []

    # --- other tools ------------------------------------------------------------------

    def _tool(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        """The code of another tool, which the sandbox runs on its own side. A personal one must have passed its test."""
        from . import scaffale

        a = scaffale.leggi(name)
        if not a["serie"] and not (a["prova"] or {}).get("ok"):  # it
            raise PlakError(t("“{name}” hasn’t passed its test yet: test it before using it in another tool", name=name))
        return {"code": a["codice"], "params": scaffale.valori(a["parametri"], params, a.get("alias"))}

    def _segna(self, quanto: float, testo: str) -> None:
        self._avanza(min(1.0, max(0.0, quanto)), str(testo)[:120])


SEVERITY = {"alto": "severe", "medio": "medium", "basso": "minor", "grave": "severe", "media": "medium", "lieve": "minor"}  # it


def _stereo(audio: np.ndarray) -> np.ndarray:
    sound = np.nan_to_num(np.asarray(audio, np.float32))
    return np.clip(np.stack([sound, sound], 1) if sound.ndim == 1 else sound, -8, 8)
