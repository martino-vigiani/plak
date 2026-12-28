"""Modifiche: operazioni grezze e le scorciatoie di tutti i giorni."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import balance, fmt, labels, slicing, tracks
from .app import tool
from .stdio import ToolError
from .studio import studio
from .view import effect as effect_text
from .view import header

EFFECT_WORDS = {
    "eq": ("eq", "equalizzatore", "equalizzazione"),
    "filter": ("filter", "filtro", "passa alto", "passa basso"),
    "compressor": ("compressor", "compressore", "compressione"),
    "saturation": ("saturation", "saturazione", "calore", "distorsione"),
    "reverb": ("reverb", "riverbero", "spazio"),
    "delay": ("delay", "eco", "echo", "ritardo"),
    "chorus": ("chorus", "coro"),
    "tremolo": ("tremolo",),
    "crush": ("crush", "bitcrusher", "lofi", "lo-fi"),
    "width": ("width", "larghezza", "stereo", "ampiezza"),
    "duck": ("duck", "ducking", "sidechain", "pompaggio"),
}


def _target(project: dict[str, Any], ref: str) -> str:
    """Id di traccia o «master» per gli effetti."""
    if str(ref).strip().lower() == "master":
        return "master"
    return tracks.find(project, ref, studio.selected())["id"]


def _named(project: dict[str, Any], op: dict[str, Any]) -> dict[str, Any]:
    """Accetta nomi di traccia dove il contratto vuole un id."""
    op = dict(op)
    if op.get("op") == "marker.add" and isinstance(op.get("marker"), dict):
        op["marker"] = {**op["marker"], "by": "claude"}
    ref = op.get("trackId") or op.pop("track_id", None) or (op.pop("traccia", None))
    if ref and not str(ref).startswith("trk_"):
        op["trackId"] = tracks.find(project, ref, studio.selected())["id"]
    elif ref:
        op["trackId"] = ref
    if (target := op.get("target")) and not str(target).startswith("trk_"):
        op["target"] = _target(project, target)
    for holder in (op.get("effect"), op.get("patch")):
        if isinstance(holder, dict) and isinstance(holder.get("params"), dict):
            source = holder["params"].get("source")
            if source and not str(source).startswith("trk_"):
                holder["params"]["source"] = tracks.find(project, source)["id"]
    return op


@tool("edit_project")
def modifica(operazioni: list[dict[str, Any]], etichetta: str, progetto: str = "") -> str:
    """Operazioni grezze sul progetto, tutte o nessuna, in un passo solo da annullare: per ciò che `mix_tracks`, `set_effect`, `edit_clips`, `set_tempo_and_key` e `write_part` non fanno (automazioni, dissolvenze di una clip, segnaposti, più modifiche insieme). `etichetta`: cosa cambia, breve e in parole semplici, la legge l'utente.

    Ogni operazione è {"op": ..., ...}. trackId e target accettano il nome della traccia; target anche "master". Tempi in secondi.
    project.update{patch:{name,key,sections,chords}}
    track.add{track:{name,kind:"audio"|"midi",role,instrument,clips:[{start,duration,notes:[{pitch,start,duration,velocity}]}]},index?}
    track.update{trackId,patch:{name,gainDb,pan,mute,solo,role,color,instrument,instrumentParams}} · track.remove|duplicate{trackId} · track.move{trackId,index}
    clip.add{trackId,clip} · clip.update{trackId,clipId,patch:{start,offset,duration,gainDb,fadeIn,fadeOut,muted,transpose,stretch,name,notes}} · clip.remove{trackId,clipId} · clip.split{trackId,clipId,time} · clip.duplicate{trackId,clipId,times,gap?}
    notes.set{trackId,clipId,notes} · notes.edit{trackId,clipId,add?,update?,remove?} (start relativo alla clip)
    effect.add{target,effect:{type,params},index?} · effect.update{target,effectId,patch:{enabled,params}} · effect.remove{target,effectId} · effect.move{target,effectId,index}
    automation.set{trackId,param:"gainDb"|"pan"|"<effectId>.<parametro>",points:[{time,value}]} (vuota = togli)
    master.update{patch:{gainDb,limiter,ceilingDb}}
    marker.add{marker:{start,end?,text}} · marker.update{markerId,patch} · marker.remove{markerId}"""
    project = studio.project(progetto)
    ops = [_named(project, op) for op in operazioni]
    after = studio.apply(project["id"], ops, etichetta)
    count = "1 operazione" if len(ops) == 1 else f"{len(ops)} operazioni"
    return (f"Fatto: {fmt.quote(etichetta)} ({count}, revisione {after['revision']}). "
            f"{header(after)}\nProssimo passo: `listen_back` la parte toccata (o `read_project` per gli id nuovi).")


class Regolazione(BaseModel):
    model_config = ConfigDict(extra="forbid")

    traccia: str = Field(description="Nome o id della traccia, oppure «master» (solo volume)")
    volume_db: float | None = Field(None, description="Volume assoluto in dB (0 = quello della registrazione)")
    cambia_db: float | None = Field(None, description="Variazione rispetto a ora, es. -3")
    pan: float | None = Field(None, ge=-1, le=1, description="-1 sinistra, 0 centro, 1 destra")
    muto: bool | None = None
    solo: bool | None = None
    nome: str | None = Field(None, description="Nuovo nome")
    da: str = Field("", description="Solo in un tratto («ritornello», «battute 9-12» con la 12 compresa, «0:40»): con cambia_db, volume_db o muto")
    a: str = Field("", description="Fine del tratto, se `da` non basta")


@tool("mix_tracks")
def mixa(regolazioni: list[Regolazione] | None = None, lufs: float | None = None, progetto: str = "") -> str:
    """Volume, panorama, muto, solo e nome di una o più tracce in un colpo solo, in tutto il brano o solo in un tratto (da/a): lì si abbassa, si alza o si zittisce senza scatti ai bordi. `lufs`: poi porta il brano a quel volume (es. -14) col master, riascoltando."""
    project = studio.project(progetto)
    ops: list[dict[str, Any]] = []
    changes: list[str] = []
    named: list[tuple[str | None, dict[str, Any], float]] = []
    grid, head = studio.grid(project), studio.ui().get("playhead")
    clips = {t["id"]: t.get("clips") or [] for t in project["tracks"]}
    zones: list[str] = []
    empty: list[str] = []       # chi lì non ha niente si salta: le altre regolazioni valgono lo stesso
    lanes: dict[str, list[dict[str, float]]] = {}
    for item in regolazioni or []:
        master = item.traccia.strip().lower() == "master"
        track = None if master else tracks.find(project, item.traccia, studio.selected())
        now = (project["master"] if master else track).get("gainDb") or 0
        if item.da or item.a:
            if track is None:
                raise ToolError("Un tratto si regola sulle tracce, non sul master.")
            zone, after, points = _zone(track, clips[track["id"]], lanes.get(track["id"]), item, now, *grid.span(item.da, item.a, head), grid)
            if after is None:
                empty.append(zone)
                continue
            clips[track["id"]] = after
            if points:
                lanes[track["id"]] = points
            zones.append(zone)
            continue
        patch: dict[str, Any] = {}
        said: list[str] = []
        volume = item.volume_db
        if item.cambia_db is not None:
            volume = (now if volume is None else volume) + item.cambia_db
        if volume is not None:
            patch["gainDb"] = round(volume, 2)
            said.append(f"volume {fmt.db(now)} → {fmt.db(volume)}")
        if not master:
            if item.pan is not None:
                patch["pan"] = item.pan
                said.append(f"pan {fmt.pan(item.pan)}")
            for key, value, on, off in (("mute", item.muto, "muta", "si sente"), ("solo", item.solo, "solo", "non più solo")):
                if value is not None:
                    patch[key] = value
                    said.append(on if value else off)
            if item.nome:
                patch["name"] = item.nome
                said.append(f"ora si chiama {fmt.quote(item.nome, 40)}")
        if not patch:
            raise ToolError(f"Per {fmt.quote(item.traccia)} non c'è niente da cambiare" +
                            (" (sul master solo il volume)." if master else "."))
        named.append((None if master else track["name"], patch, now))
        if master:
            ops.append({"op": "master.update", "patch": patch})
            changes.append("master: " + ", ".join(said))
        else:
            ops.append({"op": "track.update", "trackId": track["id"], "patch": patch})
            changes.append(f"{fmt.quote(track['name'], 40)}: " + ", ".join(said))
    for track in project["tracks"]:
        ops += slicing.ops(track["id"], track.get("clips") or [], clips[track["id"]])
    # prima del volume di traccia, che sposta con sé i punti
    ops = [{"op": "automation.set", "trackId": k, "param": "gainDb", "points": v} for k, v in lanes.items()] + ops
    changes += zones
    if empty and not changes:
        raise ToolError("; ".join(empty) + ".")
    if not ops and lufs is None:
        raise ToolError("Indica le regolazioni, o `lufs` per il volume del brano intero.")
    if ops:
        studio.apply(project["id"], ops, " e ".join(([labels.mix(named)] if named else []) + zones[:2]))
    said = "Fatto. " + "; ".join(changes) + "." if changes else "Fatto."
    said += f" Saltate: {'; '.join(empty)}." if empty else ""
    if lufs is None:
        return said + "\nVerifica con `listen_back`."
    if not -40 <= lufs <= -6:
        raise ToolError("`lufs` va da -40 a -6; per l'ascolto normale -14.")
    return f"{said} {balance.reach(project['id'], lufs)[0]}"


def _zone(track: dict[str, Any], clips: list[dict[str, Any]], points: list[dict[str, float]] | None, item: Regolazione, now: float,
          start: float | None, end: float | None, grid) -> tuple[str, list[dict[str, Any]] | None, list[dict[str, float]]]:
    """Nell'audio il tratto diventa una clip a sé, più piano, più forte o muta: il motore raccorda i volumi dove le clip si toccano.
    Nelle parti a note cambia l'automazione del volume, così le note tenute non si spezzano."""
    if start is None or end is None or end <= start:
        raise ToolError("Indica dove comincia e dove finisce il tratto (`da`, `a`), o usa «battute 9-12» / un nome di sezione.")
    change, level = item.cambia_db, item.volume_db
    if change is None and level is None and item.muto is None or item.pan is not None or item.solo is not None or item.nome:
        raise ToolError("In un tratto si regolano solo `cambia_db`, `volume_db` e `muto`; per effetti e pan che cambiano nel tempo c'è `automation.set` in `edit_project`.")
    notes = track["kind"] == "midi"
    touched = any(c["start"] < end - slicing.EPS and c["start"] + c["duration"] > start + slicing.EPS for c in clips)
    out: list[dict[str, Any]] = []
    for clip in clips if notes else slicing.split(clips, [start, end]):
        if slicing.within(clip, start, end):
            clip = dict(clip)
            if notes:
                if item.muto is False:
                    clip["muted"] = False
                out.append(clip)
                continue
            if change is not None or level is not None:
                gain = (clip.get("gainDb") or 0) + change if change is not None else level - now
                clip["gainDb"] = round(min(24.0, max(-60.0, gain)), 2)
            if item.muto is not None:
                clip["muted"] = item.muto
        out.append(clip)
    if notes:
        points = slicing.lane(points or (track.get("automation") or {}).get("gainDb") or [], now, start, end,
                              change=change or 0.0, level=level if change is None else None, mute=item.muto)
    where = f"battute {grid.label(start)}→{grid.label(end)}"
    if not touched:
        return f"{fmt.quote(track['name'], 40)} non ha niente alle {where}", None, []
    how = [f"{abs(change):g} dB più {'piano' if change < 0 else 'forte'}"] if change else [f"a {fmt.db(level)}"] if change is None and level is not None else []
    how += [] if item.muto is None else ["muta" if item.muto else "di nuovo in ascolto"]
    return f"{fmt.quote(track['name'], 40)} {' e '.join(how) or 'invariata'} alle {where}", out, points


def _effect_type(name: str) -> str:
    text = name.strip().lower()
    for kind, words in EFFECT_WORDS.items():
        if text in words:
            return kind
    raise ToolError(f"Effetto sconosciuto {fmt.quote(name)}. Disponibili: {', '.join(EFFECT_WORDS)}.")


@tool("set_effect")
def effetto(traccia: str, tipo: str, parametri: dict[str, float | str] | None = None,
            azione: Literal["imposta", "aggiungi", "togli", "spegni", "accendi"] = "imposta",
            progetto: str = "") -> str:
    """Effetti su una traccia (nome) o su «master»: riverbero, eco, equalizzatore, filtro, compressore, calore… `imposta` cambia l'effetto di quel tipo o lo aggiunge; `aggiungi` ne mette un altro.

    tipo e parametri (i non indicati restano com'erano):
    eq: lowGain, lowFreq, midGain, midFreq, midQ, highGain, highFreq · filter: mode(hp|lp|bp), freq, q
    compressor: threshold, ratio, attackMs, releaseMs, kneeDb, makeupDb · saturation: drive 0-1, mix
    reverb: space(room|hall|plate|cathedral), mix 0-1, decay s, predelayMs, damping · delay: timeMs, feedback, mix, pingpong 0|1
    chorus: rate, depth, mix · tremolo: rate, depth · crush: bits, rateHz, mix · width: width 0-2
    duck: source (traccia che comanda, es. la cassa), amountDb, attackMs, releaseMs"""
    project = studio.project(progetto)
    kind = _effect_type(tipo)
    target = _target(project, traccia)
    track = next((t for t in project["tracks"] if t["id"] == target), None)
    chain = (track or project["master"]).get("effects") or []
    where = fmt.quote(track["name"], 40) if track else "master"
    params = dict(parametri or {})
    if params.get("source"):
        params["source"] = tracks.find(project, str(params["source"]))["id"]
    if kind == "duck" and azione in ("imposta", "aggiungi") and not params.get("source") \
            and not any(f["type"] == "duck" for f in chain):
        raise ToolError("Al duck serve `source`: la traccia che deve farsi spazio (es. la cassa o la voce).")
    same = [f for f in chain if f["type"] == kind]
    if azione in ("togli", "spegni", "accendi"):
        if not same:
            raise ToolError(f"Su {where} non c'è nessun {kind}.")
        if azione == "togli":
            ops = [{"op": "effect.remove", "target": target, "effectId": f["id"]} for f in same]
        else:
            ops = [{"op": "effect.update", "target": target, "effectId": f["id"],
                    "patch": {"enabled": azione == "accendi"}} for f in same]
    elif azione == "imposta" and same:
        patch: dict[str, Any] = {"enabled": True}
        if params:
            patch["params"] = params
        ops = [{"op": "effect.update", "target": target, "effectId": same[-1]["id"], "patch": patch}]
    else:
        ops = [{"op": "effect.add", "target": target, "effect": {"type": kind, "params": params}}]
    names = {t["id"]: t["name"] for t in project["tracks"]}
    act = "ritocca" if azione == "imposta" and same else azione
    after = studio.apply(project["id"], ops, labels.effect(act, kind, track["name"] if track else None, names.get(params.get("source"))))
    holder = next((t for t in after["tracks"] if t["id"] == target), after["master"])
    names = {t["id"]: t["name"] for t in after["tracks"]}
    chain_text = " | ".join(effect_text(f, names) for f in holder.get("effects") or []) or "nessuno"
    return f"Fatto. Effetti su {where}: {chain_text}\nVerifica con `listen_back`."


_PITCH = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11,
          "do": 0, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11}


def _key(text: str) -> tuple[int, bool]:
    """«A minor», «Am», «la minore», «F# maggiore» → (classe d'altezza, è minore)."""
    import re

    match = re.fullmatch(r"\s*(do|re|mi|fa|sol|la|si|[a-g])\s*(#|b|♯|♭|diesis|bemolle)?\s*"
                         r"(m|min|minor|minore|maj|major|maggiore)?\s*", text.lower())
    if not match:
        raise ToolError(f"Tonalità non capita: {fmt.quote(text)}. Esempi: «A minor», «F# major», «la minore».")
    pitch = _PITCH[match.group(1)]
    pitch += {"#": 1, "♯": 1, "diesis": 1, "b": -1, "♭": -1, "bemolle": -1}.get(match.group(2) or "", 0)
    return pitch % 12, match.group(3) in ("m", "min", "minor", "minore")


@tool("set_tempo_and_key")
def tempo_e_tonalita(bpm: float = 0, tonalita: str = "", semitoni: int = 0, correggi: bool = False,
                     progetto: str = "") -> str:
    """Cambia velocità (bpm) e/o altezza di tutto il brano: l'audio si stira o si traspone, le note si riscrivono, la batteria non si traspone.

    semitoni: +2 = un tono su. tonalita: in alternativa, quella di arrivo (stesso modo). correggi=true: cambia solo l'etichetta, se bpm o tonalità erano rilevati male."""
    project = studio.project(progetto)
    ops: list[dict[str, Any]] = []
    if correggi:
        patch = {k: v for k, v in (("bpm", bpm), ("key", tonalita)) if v}
        ops = [{"op": "project.update", "patch": patch}] if patch else []
    else:
        if tonalita and not semitoni:
            if not project.get("key"):
                raise ToolError("La tonalità attuale è ignota: indica `semitoni`, oppure prima `correggi=true`.")
            (now, now_minor), (goal, goal_minor) = _key(project["key"]), _key(tonalita)
            if now_minor != goal_minor:
                raise ToolError(f"Il brano è in {project['key']}: trasporre non cambia il modo "
                                "(da minore a maggiore si riscrivono le parti).")
            semitoni = (goal - now + 6) % 12 - 6
            if semitoni == 0:
                raise ToolError(f"Il brano è già in {project['key']}.")
        if bpm and abs(bpm - project["bpm"]) > 0.001:
            ops.append({"op": "project.setTempo", "bpm": bpm})
        if semitoni:
            ops.append({"op": "project.transpose", "semitones": semitoni})
    if not ops:
        raise ToolError("Indica bpm, semitoni o tonalita (diversi da quelli attuali).")
    after = studio.apply(project["id"], ops, "Corretti tempo e tonalità" if correggi else labels.tempo(project["bpm"], bpm if ops[0]["op"] == "project.setTempo" else 0, semitoni))
    return (f"Fatto. Prima {fmt.num(project['bpm'])} bpm {project.get('key') or '?'}; ora {header(after)}.\n"
            "Le clip audio si rielaborano in pochi secondi; poi `listen_back`.")


@tool("edit_clips")
def taglia(traccia: str, azione: Literal["dividi", "duplica", "sposta", "silenzia", "riaccendi", "elimina", "accorcia"],
           da: str, a: str = "", verso: str = "", volte: int = 1, sovrapponi: bool = False,
           progetto: str = "") -> str:
    """Lavora su un pezzo di una traccia (o di «tutte»): tagliare, ripetere, spostare, togliere. Per abbassarlo o zittirlo basta `mix_tracks` con da/a.

    da/a: a=«battuta 13» si ferma dove comincia la 13. Una sezione o «battute 9-12» (12 compresa) in `da` bastano da sole.
    dividi: taglia a `da` (e ad `a`). duplica: copia il pezzo subito dopo o in `verso`, `volte` volte. sposta: lo porta in `verso`. duplica e sposta sostituiscono ciò che c'è all'arrivo, salvo sovrapponi=true. elimina: resta il vuoto. accorcia: toglie il tratto da tutto il brano e chiude il buco, con griglia, sezioni, accordi, segnaposti e automazioni («togli l'intro»)."""
    project = studio.project(progetto)
    head = studio.ui().get("playhead")
    grid = studio.grid(project)
    if azione == "dividi":
        start = grid.time(da, head)
        end = grid.time(a, head) if a else None
    else:
        start, end = grid.span(da, a, head)
        if end is None:
            raise ToolError("Indica dove finisce il pezzo (`a`), o usa «battute 9-12» / un nome di sezione in `da`.")
    whole = traccia.strip().lower() in ("tutte", "tutto", "all", "*")
    if azione == "accorcia":
        if not whole:
            raise ToolError("«accorcia» vale per tutto il brano: traccia=«tutte». Su una traccia sola le altre andrebbero fuori tempo.")
        if start <= 0.01 and end >= project["duration"] - 0.01:
            raise ToolError("Così non resterebbe niente del brano.")
        done = studio.apply(project["id"], slicing.ripple(project, start, end), labels.cut(azione, [], f"battute {grid.label(start)}→{grid.label(end)}"))
        return (f"Tolte le battute {grid.label(start)}→{grid.label(end)} ({fmt.clock(start)}–{fmt.clock(end)}) e chiuso il buco: il brano dura {fmt.clock(done['duration'])} "
                f"e la giuntura è a {fmt.clock(start)}. Griglia, sezioni e accordi si sono spostati insieme.\nVerifica con `listen_back`.")
    if whole:
        chosen = project["tracks"]
    else:
        chosen = [tracks.find(project, traccia, studio.selected())]
    target = grid.time(verso, head) if verso else end
    if azione == "sposta" and not verso:
        raise ToolError("Per spostare indica `verso`.")
    if not 1 <= volte <= 64:
        raise ToolError("`volte` va da 1 a 64.")
    ops: list[dict[str, Any]] = []
    for track in chosen:
        before = track.get("clips") or []
        if azione == "dividi":
            after = slicing.split(before, [start] + ([end] if end is not None else []))
        elif azione in ("silenzia", "riaccendi"):
            after = [dict(c, muted=azione == "silenzia") if slicing.within(c, start, end) else c
                     for c in slicing.split(before, [start, end])]
        elif azione == "elimina":
            after = slicing.erase(before, start, end)
        else:
            times = volte if azione == "duplica" else 1
            new = slicing.copies(before, start, end, target, times)
            after = slicing.erase(before, start, end) if azione == "sposta" else before
            if new and not sovrapponi:
                after = slicing.erase(after, target, target + (end - start) * times)
            after = after + new
        ops += slicing.ops(track["id"], before, after)
    if not ops:
        raise ToolError(f"In quel punto non c'è niente da modificare ({fmt.clock(start)}"
                        f"{' → ' + fmt.clock(end) if end is not None else ''}).")
    who = "tutte le tracce" if len(chosen) > 1 else chosen[0]["name"]
    span = f"battute {grid.label(start)}→{grid.label(end)}" if end is not None else f"battuta {grid.label(start)}"
    after_project = studio.apply(project["id"], ops, labels.cut(azione, [t["name"] for t in chosen], span))
    into = f" in battuta {grid.label(target)}" + (f" ×{volte}" if volte > 1 else "") if azione in ("duplica", "sposta") else ""
    return (f"Fatto: {azione} {fmt.quote(who, 40)} {span}{into}. Il brano dura {fmt.clock(after_project['duration'])}.\n"
            "Verifica con `listen_back`; `read_project` per le clip nuove.")


def _groups(entries: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Un comando solo può scrivere più passi (crea e poi pareggia i volumi): si annullano insieme. Dal più vecchio."""
    out: list[list[dict[str, Any]]] = []
    for e in entries:
        label, last = str(e.get("label")), str(out[-1][-1].get("label")) if out else ""
        follows = (label in balance.FOLLOWS or label == balance.LOUD == last
                   or (" suonata da " in label and last.startswith("Copia di ")))
        if out and follows and e.get("author") == out[-1][-1].get("author"):
            out[-1].append(e)
        else:
            out.append([e])
    return out


@tool("undo_changes")
def annulla(passi: int = 1, ripeti: bool = False, progetto: str = "") -> str:
    """Annulla le ultime modifiche (di Claude o dell'utente), o le rifà con ripeti=true. `passi`: quante; dice quali ha tolto, e `manage_forks` «albero» le elenca. Per tenerle altrove invece di perderle: `manage_forks` «sposta»."""
    pid = studio.project_id(progetto)
    history = studio.demone.get(f"/api/projects/{pid}/history")
    history = history.get("history", []) if isinstance(history, dict) else history
    queue = _groups([e for e in history if bool(e.get("undone")) == ripeti])
    if not queue:
        raise ToolError("Non c'è niente da " + ("ripetere." if ripeti else "annullare."))
    said = []
    after: dict[str, Any] = {}
    for group in (queue if ripeti else queue[::-1])[:max(1, min(passi, 30))]:
        for _ in group:
            after = studio.demone.post(f"/api/projects/{pid}/{'redo' if ripeti else 'undo'}")
        author = "" if group[0].get("author") == "claude" else f" (di {group[0].get('author')})"
        said.append(fmt.quote(group[0]["label"], 60) + author)
    return f"{'Ripetuto' if ripeti else 'Annullato'}: {', '.join(said)}.\nOra: {header(after)}, {len(after['tracks'])} tracce."
