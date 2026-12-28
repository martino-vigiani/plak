"""I salvati: tracce col segnalibro, da ritrovare e riusare in altri progetti anche se quello di partenza non c'è più.

Un salvato è un piccolo progetto con quella traccia sola e il contesto che serve a capirla: tempo, tonalità, accordi, sezioni.
Un insieme è un salvato di più tracce, belle perché stanno insieme: un testo che spiega a un'AI come rifarlo, il tratto com'era
(`scena` e `ascolto.m4a`) e, dentro, i suoi pezzi. I pezzi non sono salvati a sé: vivono e spariscono con lui.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from . import assets, events, files, lang, paths
from .errors import NotFound, PlakError
from .models import Project, Track, new_id
from .files import write_atomic
from .store import store as the_store

_ID = re.compile(r"^sav_[0-9a-f]{10}$")
NOTE, TEXT, SPAN, PIECES = 600, 4000, 90.0, 24      # caratteri della nota di una traccia e del testo di un insieme; secondi; tracce
HEARD = "ascolto.m4a"
_lock = threading.RLock()       # due salvataggi insieme farebbero due segnalibri della stessa traccia


def folder() -> Path:
    path = paths.home() / "salvati"
    path.mkdir(exist_ok=True)
    return path


def _read(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads((path / "salvato.json").read_text())
    except (OSError, ValueError):
        return None


def _all() -> list[dict[str, Any]]:
    found = [data for path in folder().iterdir() if _ID.match(path.name) and (data := _read(path))]
    return sorted(found, key=lambda d: -d["created"])


def _shape(t: dict[str, Any]) -> dict[str, Any]:
    return {"kind": t["kind"], "instrument": t.get("instrument"), "role": t["role"], "color": t["color"],
            "effects": [e["type"] for e in t["effects"]], "notes": sum(len(c.get("notes") or []) for c in t["clips"])}


def summary(data: dict[str, Any]) -> dict[str, Any]:
    base = {**{k: data[k] for k in ("id", "name", "note", "created", "projectId", "projectName", "trackId")},
            "bpm": data["project"]["bpm"], "key": data["project"]["key"]}
    tracks = data["project"]["tracks"]
    if (notes := data.get("pieces")) is None:
        return {**base, **_shape(tracks[0])}
    return {**base, "kind": "insieme", "instrument": None, "role": "other", "color": tracks[0]["color"], "effects": [], "notes": 0,
            "start": data["start"], "end": data["end"], "heard": bool(data.get("heard")),
            "pieces": [{"trackId": t["id"], "name": t["name"], "note": notes.get(t["id"], ""), **_shape(t)} for t in tracks]}


def listing() -> list[dict[str, Any]]:
    return [summary(d) for d in _all()]


def get(saved_id: str) -> dict[str, Any]:
    data = _read(folder() / saved_id) if _ID.match(saved_id) else None
    if data is None:
        raise NotFound(lang.t("Saved item “{id}” does not exist", id=saved_id))
    return data


def _alone(p: Project, *track_ids: str) -> Project:
    """Il progetto con quelle tracce sole, nell'ordine chiesto."""
    known = {t.id: t for t in p.tracks}
    if missing := [i for i in track_ids if i not in known]:
        raise NotFound(lang.t("Track “{id}” does not exist in “{name}”", id=missing[0], name=p.name))
    return p.model_copy(update={"tracks": [known[i].model_copy(update={"mute": False, "solo": False}) for i in track_ids]})


def _refs(p: Project) -> set[str]:
    return {i for t in p.tracks for c in t.clips for i in (c.asset_id, c.render_asset_id) if i}


def save(project_id: str, track_id: str, name: str = "", note: str | None = None, store=the_store) -> dict[str, Any]:
    """Salva la traccia com'è adesso. Se era già salvata la aggiorna."""
    whole = store.get(project_id)
    p = _alone(whole, track_id)
    with _lock:
        return _save(whole, p, track_id, name, note, store)


def save_together(project_id: str, pieces: dict[str, str], name: str, note: str, start: float, end: float, store=the_store) -> dict[str, Any]:
    """Salva un insieme: `pieces` sono le tracce che lo fanno, ognuna con ciò che fa lì. Con lo stesso nome, dallo stesso progetto, lo aggiorna."""
    from . import workers
    from .handlers import settle

    store.get_json(project_id)
    settle(store, project_id)
    whole = store.get(project_id)
    end = min(end, whole.duration)
    if not name.strip() or not note.strip():
        raise PlakError(lang.t("A set needs a name and a note on how to rebuild it"))
    if not 0 < len(pieces) <= PIECES:
        raise PlakError(lang.t("A set has 1 to {n} tracks", n=PIECES))
    if len(note) > TEXT:
        raise PlakError(lang.t("The note is {n} characters long: {max} at most", n=len(note), max=TEXT))
    if not 0 <= start < end or end - start > SPAN:
        raise PlakError(lang.t("The range must be between 0 and {end} s and at most {max} s long", end=f"{whole.duration:.1f}", max=f"{SPAN:.0f}"))
    p = _alone(whole, *pieces)
    # Chi suona e come suona si prendono dal brano intero, basi e vuoti compresi, prima di toccare l'archivio.
    heard = paths.cache_dir() / f"export-{os.urandom(8).hex()}.m4a"
    try:
        seen = workers.workers.call("plak.core.momento:take", {"project": whole.json_dict(), "start": start, "end": end, "path": str(heard)})
        with _lock:
            return _save(whole, p, None, name, note, store, {
                "start": start, "end": end, **seen, "pieces": {k: v.strip()[:NOTE] for k, v in pieces.items()}}, heard)
    finally:
        heard.unlink(missing_ok=True)


def _twin(d: dict[str, Any], project_id: str, track_id: str | None, name: str) -> bool:
    """Lo stesso segnalibro: per una traccia conta la traccia, per un insieme il nome."""
    return d["projectId"] == project_id and d["trackId"] == track_id and (track_id is not None or d["name"].casefold() == name.strip()[:120].casefold())


def _save(whole: Project, p: Project, track_id: str | None, name: str, note: str | None, store, more: dict[str, Any] | None = None, heard: Path | None = None) -> dict[str, Any]:
    project_id = whole.id
    old = next((d for d in _all() if _twin(d, project_id, track_id, name)), None)
    saved_id = old["id"] if old else new_id("sav")
    target = folder() / saved_id
    (target / "assets").mkdir(parents=True, exist_ok=True)
    for i in _refs(p):
        if not assets.exists(target / "assets", i):
            try:
                assets.link(store.asset_path(project_id, i).parent, target / "assets", i)
            except NotFound:
                continue        # una resa non ancora pronta: si rifà quando serve
    data = {"id": saved_id, "name": name.strip()[:120] or (old["name"] if old else p.tracks[0].name), "created": time.time(),
            "note": (note if note is not None else old["note"] if old else "").strip()[:TEXT if more else NOTE],
            "projectId": project_id, "projectName": whole.name, "trackId": track_id, **(more or {}), "project": p.json_dict()}
    if heard is not None:
        shutil.move(heard, target / HEARD)
        data["heard"] = True
    write_atomic(target / "salvato.json", json.dumps(data, ensure_ascii=False).encode())
    for i in {f.name.split(".")[0] for f in (target / "assets").iterdir() if not f.name.startswith(".")} - _refs(p):
        assets.remove(target / "assets", i)     # l'audio di com'era prima dell'aggiornamento
    events.publish({"type": "saved"})
    return summary(data)


def _trash() -> Path:
    path = folder() / ".cestino"
    path.mkdir(exist_ok=True)
    return path


def remove(saved_id: str) -> None:
    """Va nel cestino dei salvati: `restore` lo riporta, per un mese."""
    with _lock:
        get(saved_id)
        target = _trash() / saved_id
        if os.path.lexists(target) and not files.remove(target, folder()):
            raise PlakError(lang.t("The trash of saved items is not accessible"))
        os.utime(folder() / saved_id, follow_symlinks=False)       # da adesso contano i giorni
        (folder() / saved_id).rename(target)
    events.publish({"type": "saved"})


def heard(saved_id: str) -> Path:
    path = folder() / saved_id / HEARD
    if not get(saved_id).get("heard") or not path.exists():
        raise NotFound(lang.t("This saved item has no audio"))
    return path


def restore(saved_id: str) -> dict[str, Any]:
    source, target = _trash() / saved_id, folder() / saved_id
    with _lock:
        if not _ID.match(saved_id) or (data := _read(source)) is None or target.exists():
            raise NotFound(lang.t("Saved item “{id}” is not in the trash", id=saved_id))
        if any(_twin(d, data["projectId"], data["trackId"], data["name"]) for d in _all()):
            raise PlakError(lang.t("“{name}” is already back among the saved items", name=data["name"]))
        source.rename(target)
    events.publish({"type": "saved"})
    return summary(get(saved_id))


def use(target_id: str, how: str, saved_id: str | None = None, project_id: str | None = None, track_id: str | None = None,
        onto: str | None = None, name: str = "", author: str = "utente", at: float | None = None, store=the_store) -> dict[str, Any]:
    """Riusa una traccia salvata (`saved_id`; di un insieme `track_id` dice quale pezzo) o di un altro progetto (`project_id`, `track_id`).
    `at` (secondi, solo per un insieme con «copy»): porta lì il suo tratto; senza pezzo, tutti i pezzi insieme.

    how «copy»: la stessa parte, portata al tempo e alla tonalità del progetto. «sound»: solo strumento ed effetti, sulla
    traccia `onto` o su una nuova vuota."""
    if saved_id:
        data = get(saved_id)
        source, home = Project.model_validate(data["project"]), folder() / saved_id / "assets"
        if "pieces" in data:
            if how == "copy":
                return _together(target_id, data, source, home, [track_id] if track_id else [t.id for t in source.tracks], at, author, store)
            if not track_id:
                raise PlakError(lang.t("“{name}” is a set: say which part you want the sound of", name=data["name"]))
            source = _alone(source, track_id)
    elif project_id and track_id:
        source, home = _alone(store.get(project_id), track_id), store.asset_folder(project_id)
    else:
        raise PlakError(lang.t("Give a saved item, or a project and a track to take from"))
    target, track = store.get(target_id), source.tracks[0]
    effects = [{**e.json_dict(), "id": new_id("fx")} for e in track.effects if e.type != "duck"]   # il duck cita una traccia che qui non c'è
    label = lang.t("Sound of {name}", name=track.name) if how == "sound" else lang.t("{name} from another project", name=track.name)
    if how == "sound":
        ops, made = _sound(target, track, effects, onto, name)
    elif how == "copy":
        for i in _refs(source):
            if assets.exists(home, i):
                assets.link(home, store.asset_folder(target_id), i)
        made, copy = new_id("trk"), _fitted(source, target, store.asset_folder(target_id))
        copy.update(id=made, name=name.strip()[:120] or track.name, origin=lang.t("from {name}", name=source.name)[:120])
        ops = [{"op": "track.add", "track": copy}]
    else:
        raise PlakError(lang.t("“how” can be copy or sound"))
    after = store.apply(target_id, ops, label=label, author=author)
    return {"projectId": target_id, "trackId": made, "revision": after.revision}


def _together(target_id: str, data: dict[str, Any], source: Project, home: Path, which: list[str], at: float | None, author: str, store) -> dict[str, Any]:
    """I pezzi di un insieme, in una modifica sola. Con `at` solo il loro tratto, che comincia nella battuta più vicina."""
    target, ops, made = store.get(target_id), [], []
    for i in _refs(p := _alone(source, *which)):
        if assets.exists(home, i):
            assets.link(home, store.asset_folder(target_id), i)
    for t in p.tracks:
        one = _alone(p, t.id)
        if at is not None and (one := _moved(one, data["start"], data["end"], at, target)) is None:
            continue        # nel tratto non suona
        copy = _fitted(one, target, store.asset_folder(target_id))
        made.append(new_id("trk"))
        copy.update(id=made[-1], name=t.name, origin=lang.t("from {name}", name=data["name"])[:120])
        ops.append({"op": "track.add", "track": copy})
    if not ops:
        raise PlakError(lang.t("These parts do not play in that range"))
    after = store.apply(target_id, ops, label=lang.t("“{name}” from another project", name=data["name"])[:120], author=author)
    return {"projectId": target_id, "trackId": made[0], "trackIds": made, "revision": after.revision}


def _moved(one: Project, start: float, end: float, at: float, target: Project) -> Project | None:
    """Il tratto [start, end] spostato di battute intere, così che `_fitted` lo faccia cadere dove si vuole."""
    from plak.mcp.slicing import copies
    from plak.remix.align import pulse, tempo_ratio

    here, there = pulse(target), pulse(one)
    scale = there.bar * tempo_ratio(there.bpm, here.bpm) / here.bar
    bar = there.bars(start)
    by = round(here.bars(at) / scale - bar)
    while there.seconds(bar + by) < 0:
        by += 1
    first = there.seconds(bar + by)
    t = one.tracks[0].json_dict()
    t["clips"] = copies(t["clips"], start, end, first)
    if not t["clips"]:
        return None
    for key, points in t["automation"].items():
        times, values = [q["time"] for q in points], [q["value"] for q in points]
        inside = [q for q in points if start < q["time"] < end]
        value = lambda x: _between(x, times, values)      # noqa: E731
        t["automation"][key] = [{"time": first, "value": value(start)}, *({"time": q["time"] - start + first, "value": q["value"]} for q in inside),
                                {"time": first + end - start, "value": value(end)}] if points else []
    return Project.model_validate({**one.json_dict(), "tracks": [t]})


def _between(x: float, times: list[float], values: list[float]) -> float:
    import numpy as np

    return float(np.interp(x, times, values))


def _sound(target: Project, track: Track, effects: list[dict[str, Any]], onto: str | None, name: str) -> tuple[list[dict[str, Any]], str]:
    if onto is None:
        if track.kind != "midi":
            raise PlakError(lang.t("“{name}” is audio: you can reuse its effects on another track, or the whole part", name=track.name))
        made = new_id("trk")
        return [{"op": "track.add", "track": {"id": made, "name": name.strip()[:120] or track.name, "kind": "midi", "role": track.role, "gainDb": track.gain_db, "pan": track.pan,
                 "instrument": track.instrument, "instrumentParams": track.instrument_params, "effects": effects, "origin": "salvato"}}], made     # un codice, lo legge la dashboard: # it
    other = next((t for t in target.tracks if t.id == onto), None)
    if other is None:
        raise NotFound(lang.t("Track “{id}” is not in the project", id=onto))
    ops: list[dict[str, Any]] = []
    if track.kind == other.kind == "midi":
        ops.append({"op": "track.update", "trackId": onto, "patch": {"instrument": track.instrument, "instrumentParams": track.instrument_params}})
    ops += [{"op": "effect.remove", "target": onto, "effectId": e.id} for e in other.effects if e.type != "duck"]
    ops += [{"op": "effect.add", "target": onto, "effect": e} for e in effects]
    if not ops:
        raise PlakError(lang.t("“{name}” has no instrument or effects to reuse", name=track.name))
    return ops, onto


def _fitted(source: Project, target: Project, folder: Path) -> dict[str, Any]:
    """La traccia di `source` sulle battute di `target`. In `folder`, quella del progetto d'arrivo, ci sono già i suoi audio."""
    from plak.remix.align import STEADY, align, pulse, window
    from plak.remix.match import mild

    here, there = pulse(target), pulse(source)
    drums = source.tracks[0].role in ("drums", "kick", "snare", "toms", "hihat", "cymbals")
    shift = 0 if drums else mild(target.key, source.key)
    if max(here.drift, there.drift) > STEADY:
        out = _bent(source, target, folder, here, there, shift)
    else:
        song = align(source, here.bar, shift, lambda i: info.duration if (info := assets.load_info(folder, i)) else None, there, beats=here.beats)
        first = song.first if here.first + song.first * here.bar >= -0.02 else 0
        out = window(song, song.tracks[0], first, song.last, first)
        for c in out["clips"]:
            c["start"] = max(0.0, c["start"] + here.first)
        for points in out["automation"].values():
            for pt in points:
                pt["time"] = max(0.0, pt["time"] + here.first)
    for c in out["clips"]:
        c.pop("id", None)
    ducks = {e["id"] for e in out["effects"] if e["type"] == "duck"}
    out["effects"] = [e for e in out["effects"] if e["id"] not in ducks]
    out["automation"] = {k: v for k, v in out["automation"].items() if k.split(".")[0] not in ducks}
    for k in ("src", "color", "mute", "solo"):
        out.pop(k, None)
    return out


def _bent(source: Project, target: Project, folder: Path, here, there, shift: int) -> dict[str, Any]:
    """Se uno dei due è suonato a mano il tempo respira: ogni battuta va su quella vera, non su una retta."""
    from plak.mcp.slicing import copies
    from plak.remix.align import fresh_ids, tempo_ratio
    from plak.remix.handlers import relocate

    # una battuta di là ne vale mezza, una o due di qua (o meno, se i movimenti per battuta sono diversi)
    scale = there.bar * tempo_ratio(there.bpm, here.bpm) / here.bar
    end = max(c.start + c.duration for c in source.tracks[0].clips)
    halves = range(int(there.bars(0) * 2) - 2, int(there.bars(end) * 2) + 3)
    durations: dict[str, float] = {}
    q = source.model_copy(update={"id": target.id})     # i suoi audio adesso stanno lì
    q = relocate(q, lambda t: here.seconds(there.bars(t) * scale), [there.seconds(k / 2) for k in halves], folder, durations)
    if shift:
        from .ops import apply_ops

        q = apply_ops(q, [{"op": "project.transpose", "semitones": shift}], durations.get)
    out = fresh_ids([q.tracks[0].json_dict()])[0]
    out["clips"] = copies(out["clips"], 0.0, max(c["start"] + c["duration"] for c in out["clips"]), 0.0)
    for points in out["automation"].values():
        for pt in points:
            pt["time"] = max(0.0, pt["time"])
    return out
