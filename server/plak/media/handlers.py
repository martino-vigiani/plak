"""I lavori del modulo media: importa, separa, analizza."""
from __future__ import annotations

import logging
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from plak.core import lang, paths, pulizia
from plak.core.jobs import JobCancelled, JobContext, JobError, job
from plak.core.models import Clip, Track

from . import strumenti

log = logging.getLogger("plak.media")

NOMI = {
    "vocals": lang.mark("Vocals"), "drums": lang.mark("Drums"), "bass": lang.mark("Bass"), "guitar": lang.mark("Guitar"), "piano": lang.mark("Piano"), "other": lang.mark("Other"),
    "kick": lang.mark("Kick"), "snare": lang.mark("Snare"), "toms": lang.mark("Toms"), "hihat": lang.mark("Hi-hat"), "cymbals": lang.mark("Cymbals"),
}
ORDINE = ("vocals", "drums", "bass", *(n for n in strumenti.POSTI if n != "other"), "other", "kick", "snare", "toms", "hihat", "cymbals")
MELODICI = {"other", "piano", "guitar", "keys", "synth", "strings", "brass", "winds", "pad", "lead"}
ORIGINALE = lang.mark("Original song")
FATTO_ANALISI, FATTO_SEPARA = lang.mark("Song analysis"), lang.mark("Track separation")


@job("import.url", heavy=True)
def import_url(ctx: JobContext, url: str, separate: bool = True, name: str | None = None) -> dict[str, Any]:
    from . import importer

    cartella = paths.cache_dir() / "media-tmp" / uuid.uuid4().hex
    try:
        info = importer.fetch(url, cartella, _tratto(ctx, 0.0, 0.12), ctx.cancelled)
        audio = importer.decode(info["path"], _tratto(ctx, 0.12, 0.15), ctx.cancelled)
    finally:
        shutil.rmtree(cartella, ignore_errors=True)
    titolo = pulisci_titolo(info["title"], info["artist"])
    fonte = {"url": _web(info["url"]), "title": titolo, "artist": info["artist"], "thumbnail": _web(info["thumbnail"])}
    return _importa(ctx, audio, name or titolo, fonte, separate)


@job("import.file", heavy=True)
def import_file(ctx: JobContext, path: str, separate: bool = True, name: str | None = None) -> dict[str, Any]:
    from . import importer

    p = Path(path).expanduser()
    try:
        info = importer.sonda(p)
        audio = importer.decode(p, _tratto(ctx, 0.0, 0.15), ctx.cancelled)
    finally:
        pulizia.caricato(p)
    titolo = info["title"] or p.stem.replace("_", " ").strip()
    return _importa(ctx, audio, name or titolo, {"title": titolo, "artist": info["artist"]}, separate)


def _importa(ctx: JobContext, audio, nome: str, fonte: dict, separa: bool) -> dict[str, Any]:
    ctx.progress(0.15, lang.t("Preparing the project"))
    if ctx.project_id:  # si aggiunge a un progetto aperto: una traccia e basta
        asset = ctx.store.add_asset(ctx.project_id, audio)
        traccia = _traccia(nome, "other", asset, "importazione")
        ctx.store.apply(ctx.project_id, [{"op": "track.add", "track": traccia.json_dict()}], label=lang.t("Imported “{name}”", name=nome), author="sistema")
        return {"projectId": ctx.project_id, "trackId": traccia.id}

    # L'importazione non entra nell'annullamento: il progetto nasce com'è, e un ⌘Z appena dopo non lo smonta.
    progetto = ctx.store.create(nome, source=fonte)
    ctx.project_id = progetto.id
    asset = ctx.store.add_asset(progetto.id, audio)
    traccia = _traccia(lang.t(ORIGINALE), "mix", asset, "importazione")
    ctx.store.apply(progetto.id, [{"op": "track.add", "track": traccia.json_dict()}], label=lang.t("Song imported"),
                    author="sistema", record=False)
    esito: dict[str, Any] = {"projectId": progetto.id}
    # Prima le tracce (quello che si aspetta per lavorare), poi tempo e accordi.
    errore = None
    if separa:
        try:
            esito["trackIds"] = _separa(ctx, progetto.id, traccia.id, "6stem", 0.15, 0.6, record=False)
        except (JobCancelled, MemoryError):
            raise
        except Exception as e:
            ctx.check()
            log.exception("separation failed")
            errore = e
    if not separa and (mega := _analisi_da_scaricare()):
        # Chi chiede solo di importare un file non si aspetta gigabyte di modelli: l'analisi si fa quando la chiede.
        esito["warning"] = lang.t("Tempo and chords were not analyzed: this needs a {size} GB model, which downloads when you start the analysis.", size=lang.number(mega / 1000, 1))
        return esito
    try:
        _analizza(ctx, progetto.id, audio, 0.6 if separa else 0.16, 0.99, record=False)
    except (JobCancelled, MemoryError):
        raise
    except Exception as e:
        ctx.check()
        log.exception("analysis failed")
        esito["warning"] = lang.t("Tempo and chords were not recognized: {error}", error=e)
    if errore:
        raise JobError(lang.t("The song is imported but not separated. {error}", error=errore)) from errore
    return esito


@job("separate", heavy=True)
def separate_job(ctx: JobContext, trackId: str, model: str = "6stem") -> dict[str, Any]:
    """Il brano nei suoi strumenti; una traccia che è già una parte (per esempio «Altro») negli strumenti che ci sono dentro."""
    ruolo = next((t.role for t in ctx.store.get(_progetto(ctx)).tracks if t.id == trackId), None)
    if model == "instruments" or model == "6stem" and ruolo in MELODICI:
        model = "strumenti"  # it
    return {"trackIds": _separa(ctx, _progetto(ctx), trackId, model, 0.0, 0.99)}


@job("separate.drums", heavy=True)
def separate_drums_job(ctx: JobContext, trackId: str) -> dict[str, Any]:
    return {"trackIds": _separa(ctx, _progetto(ctx), trackId, "drums", 0.0, 0.99)}


@job("analyze", heavy=True)
def analyze_job(ctx: JobContext) -> dict[str, Any]:
    pid = _progetto(ctx)
    ctx.progress(0.0, lang.t("Preparing the analysis"))
    r = _analizza(ctx, pid, _audio_da_analizzare(ctx.store, pid), 0.05, 1.0)
    return {k: r[k] for k in ("bpm", "key", "time_signature")} | {"chords": len(r["chords"]), "sections": len(r["sections"])}


# --- pezzi comuni ----------------------------------------------------------------------------------

def _progetto(ctx: JobContext) -> str:
    if not ctx.project_id:
        raise JobError(lang.t("No project"))
    return ctx.project_id


def _tratto(ctx: JobContext, da: float, a: float):
    """L'avanzamento 0..1 di una fase dentro quello del lavoro intero."""
    return lambda f, testo=None: ctx.progress(da + (a - da) * f, testo)


def _traccia(nome: str, ruolo: str, asset, origine: str) -> Track:
    return Track(name=nome, kind="audio", role=ruolo, origin=origine, clips=[Clip(name=nome, duration=asset.duration, asset_id=asset.id)])


def _web(url: str | None) -> str | None:
    """Gli indirizzi arrivano dalla pagina: nel progetto entrano solo quelli http e https."""
    return url if url and re.match(r"https?://[^\s/]", url, re.I) else None


def pulisci_titolo(titolo: str, artista: str = "") -> str:
    """Toglie «(Official Video)» e simili, e l'artista ripetuto davanti."""
    rumore = r"official|video|audio|lyrics?|visuali[sz]er|remaster(ed)?|\bhd\b|\b4k\b|\bhq\b|royalty|\.com|free music|testo"  # it
    t = re.sub(rf"\s*[\(\[][^\)\]]*({rumore})[^\)\]]*[\)\]]", "", titolo, flags=re.I)
    if artista:  # solo «Artista - Titolo»: in «Tizio x Caio - Titolo» il nome fa parte del titolo
        t = re.sub(rf"^\s*{re.escape(artista)}\s*[-–—:|]\s*(?=\S)", "", t, flags=re.I)
        t = re.sub(rf"\s+[-–—|]\s+{re.escape(artista)}\s*$", "", t, flags=re.I) or t
    return re.sub(r"\s{2,}", " ", t).strip(" -–—|") or titolo.strip() or lang.t("Untitled")


def _audio_da_analizzare(store, pid: str):
    """Il brano originale se c'è ed è intero, altrimenti quello che si sente."""
    import numpy as np

    p = store.get(pid)
    for t in p.tracks:
        if t.role == "mix" and len(t.clips) == 1:
            c = t.clips[0]
            if c.asset_id and c.start == 0 and c.offset == 0 and c.stretch == 1 and c.transpose == 0 and c.duration >= p.duration - 0.05:
                return np.array(store.read_asset(pid, c.asset_id))
    if p.duration <= 0:
        raise JobError(lang.t("The project is empty: there is nothing to analyze"))
    from plak.core import mixdown

    return mixdown.render(p, apply_master=False)


def _analisi_da_scaricare() -> int:
    from . import analysis

    return analysis.da_scaricare()


def _analizza(ctx: JobContext, pid: str, audio, da: float, a: float, record: bool = True) -> dict[str, Any]:
    from . import analysis

    r = analysis.analyze(audio, progress=_tratto(ctx, da, a), cancelled=ctx.cancelled)
    # Durante un'importazione le tracce si possono già suonare e cambiare: se l'audio è stato stirato o trasposto,
    # tempi e accordi del brano originale non valgono più.
    if not record and any(c.stretch != 1 or c.transpose != 0 for t in ctx.store.get(pid).tracks for c in t.clips):
        raise JobError(lang.t("tempo or key changed in the meantime: the analysis can be run again"))
    if not r["beats"]:
        return r  # niente ritmo riconoscibile: la griglia resta quella del progetto
    patch = {"bpm": r["bpm"], "timeSignature": list(r["time_signature"]), "key": r["key"],
             "beats": r["beats"], "downbeats": r["downbeats"], "chords": r["chords"], "sections": r["sections"]}
    ctx.store.apply(pid, [{"op": "project.update", "patch": patch}], label=lang.t(FATTO_ANALISI), author="sistema", record=record)
    return r


def _separa(ctx: JobContext, pid: str, track_id: str, model: str, da: float, a: float, record: bool = True) -> list[str]:
    from . import separation

    store = ctx.store
    traccia = next((t for t in store.get(pid).tracks if t.id == track_id), None)
    if traccia is None:
        raise JobError(lang.t("The track to separate no longer exists"))
    audio_clip = [c for c in traccia.clips if c.asset_id]
    if traccia.kind != "audio" or not audio_clip:
        raise JobError(lang.t("“{name}” has no audio to separate", name=traccia.name))
    if model == "drums" and traccia.role == "mix":
        raise JobError(lang.t("Separate the song first; then split the Drums track into its pieces"))

    # Si separa ogni audio per intero e si ripetono le clip com'erano: tagli e spostamenti restano validi.
    origini = list(dict.fromkeys(c.asset_id for c in audio_clip))
    resto = "cymbals" if model == "drums" else "other"
    nuovi: dict[str, dict[str, Any]] = {}  # voce -> {asset di partenza: asset nuovo}
    nomi = {k: lang.t(v) for k, v in NOMI.items()}
    fine = a - 0.04 * (a - da)
    for i, origine in enumerate(origini):
        x = store.read_asset(pid, origine)
        passo = (fine - da) / len(origini)
        tratto = _tratto(ctx, da + i * passo, da + (i + 1) * passo)
        if model == "drums":
            voci = separation.solo_presenti(separation.separate_drums(x, tratto, ctx.cancelled), x, resto)
        elif model == "strumenti":  # it
            voci, visti = separation.riconosci({"other": x}, tratto, ctx.cancelled, a_fondo=True)
            nomi |= visti
        else:
            voci = separation.solo_presenti(separation.separate(x, model, lambda f, m=None: tratto(f * 0.6, m), ctx.cancelled), x, resto)
            try:
                voci, visti = separation.riconosci(voci, lambda f, m=None: tratto(0.6 + f * 0.4, m), ctx.cancelled)
                nomi |= visti
            except separation.weights.ErroreModello as e:  # senza rete o senza spazio restano le sei tracce di sempre
                log.warning("instruments not recognized: %s", e)
        ctx.progress(da + (i + 1) * passo, lang.t("Saving the tracks"))
        for nome, dati in voci.items():
            ctx.check()
            nuovi.setdefault(nome, {})[origine] = store.add_asset(pid, dati)

    adesso = store.get(pid)  # nel frattempo l'utente può aver spostato o tagliato le clip
    posto = next((i for i, t in enumerate(adesso.tracks) if t.id == track_id), None)
    if posto is None:
        raise JobError(lang.t("The track was removed while it was being separated"))
    base = adesso.tracks[posto]
    di = f" · {base.name.split(' · ', 1)[1]}" if " · " in base.name else ""  # in un remix «Altro · Pablo» resta di Pablo
    if model == "strumenti" and len(nuovi) == 1:  # it
        nome = next(iter(nuovi))
        if nome == "other":
            raise JobError(lang.t("No instruments to split can be recognized in “{name}”: it stays as it is", name=traccia.name))
        store.apply(pid, [{"op": "track.update", "trackId": track_id, "patch": {"name": nomi[nome] + di, "role": strumenti.RUOLI[nome]}}],
                    label=lang.t("“{name}” is {instrument}", name=base.name, instrument=nomi[nome].lower()), author="sistema", record=record)  # uno solo: è lei, col suo nome
        return [track_id]
    ops: list[dict[str, Any]] = []
    for nome in (n for n in ORDINE if n in nuovi):
        clip = [Clip(**{**c.model_dump(include={"start", "offset", "duration", "gain_db", "fade_in", "fade_out", "muted", "transpose", "stretch"}),
                        "name": nomi[nome], "asset_id": nuovi[nome][c.asset_id].id})
                for c in base.clips if c.asset_id in nuovi[nome]]
        t = Track(name=nomi[nome] + di, kind="audio", role=strumenti.RUOLI.get(nome, nome), origin="separazione", gain_db=base.gain_db, pan=base.pan, clips=clip)
        dati = t.json_dict()
        dati.pop("color")  # lo sceglie il core dal ruolo
        ops.append({"op": "track.add", "track": dati, "index": posto + len(ops)})
    ids = [o["track"]["id"] for o in ops]
    ops.append({"op": "track.update", "trackId": track_id, "patch": {"mute": True, "solo": False}})
    if model == "drums":
        etichetta = lang.plural(len(ids), "Drums split into {n} piece", "Drums split into {n} pieces")
    elif model == "strumenti":  # it
        etichetta = lang.plural(len(ids), "“{name}” split into {n} instrument", "“{name}” split into {n} instruments", name=traccia.name)
    else:
        etichetta = lang.t(FATTO_SEPARA)
    store.apply(pid, ops, label=etichetta, author="sistema", record=record)
    return ids
