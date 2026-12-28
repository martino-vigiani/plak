"""Scrivere musica: parti in notazione compatta, batteria a griglia, beat completi."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal

from . import balance, fmt, instruments, labels, slicing, tracks
from .app import tool
from .stdio import ToolError
from .studio import studio
from .timeline import Grid, fold

DEFAULT_KIT = "drums.standard"
PARTS = {"batteria": ("kick", "drums", "perc"), "cassa": ("kick",), "percussioni": ("perc",), "basso": ("bass",),
         "accordi": ("chords",), "tappeto": ("pad",), "pad": ("pad",), "arpeggio": ("arp",), "melodia": ("melody",),
         "drums": ("kick", "drums", "perc"), "kick": ("kick",), "perc": ("perc",), "bass": ("bass",),
         "chords": ("chords",), "arp": ("arp",), "melody": ("melody",), "rumore": ("texture",), "vinile": ("texture",),
         "pioggia": ("texture",)}


def _parse(project: dict[str, Any], text: str, at: float, **options: Any):
    from plak.music.notation import parse_part  # numpy solo quando serve

    try:
        return parse_part(text, float(project.get("bpm") or 120), beats=project.get("beats") or None,
                          downbeats=project.get("downbeats") or None,
                          time_signature=tuple(project.get("timeSignature") or (4, 4)), at=at, **options)
    except ValueError as error:
        raise ToolError(str(error)) from None


def _unique(project: dict[str, Any], name: str) -> str:
    taken = {fold(t["name"]) for t in project["tracks"]}
    candidate, number = name, 2
    while fold(candidate) in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def _drum_track(project: dict[str, Any]) -> dict[str, Any] | None:
    """La batteria suonata a note in cui riscrivere, se ce n'è una sola ovvia."""
    found = [t for t in project["tracks"] if t["kind"] == "midi" and t.get("role") == "drums"]
    named = [t for t in found if fold(t["name"]) == "batteria"]
    return (named or (found if len(found) == 1 else []) or [None])[0]


def _write(text: str, *, project: dict[str, Any], strumento: str, da: str, traccia: str, battute: int,
           modo: str, nome: str, drums_only: bool, **options: Any) -> str:
    grid = Grid(project)
    track = tracks.find(project, traccia, studio.selected()) if traccia else None
    start, end = grid.span(da, "", studio.ui().get("playhead"))
    start = start or 0.0
    if end is not None and not battute:  # «ritornello», «battute 9-16»: si ripete fino a riempirli
        battute = max(1, round((end - start) / grid.bar_length))
    part = _parse(project, text, start, bars=battute or None, **options)
    if part.first_bar and not da:  # testo di `read_notes`: torna alle sue battute
        start = grid.bar_start(part.first_bar)
        part = _parse(project, text, start, bars=battute or None, **options)
    if drums_only and part.kind != "batteria":
        raise ToolError("Non sembra una griglia di batteria. Esempio: «kick: x...x...x...x...» su una riga e "
                        "«snare: ....x.......x...» sulla successiva. Per note e accordi usa `write_part`.")
    if not part.notes:
        raise ToolError("Il testo non contiene note (solo pause).")

    drums = part.kind == "batteria"
    if track is None and drums and not nome:
        track = _drum_track(project)
    if track is not None and track["kind"] != "midi":
        raise ToolError(f"{fmt.quote(track['name'], 40)} è audio: non ci si scrivono note. Togli `traccia` per "
                        "crearne una nuova.")
    item = instruments.resolve(strumento) if strumento else None
    if track is None and item is None:
        if not drums:
            raise ToolError("Per una traccia nuova indica `strumento` (cercalo con `find_instruments`).")
        item = instruments.resolve(DEFAULT_KIT)

    end = start + part.duration
    label_name = fmt.clean(nome, 40, quotes=True)
    clip = {"name": label_name, "start": round(start, 6), "duration": part.duration,
            "notes": [n.json_dict() for n in part.notes]}
    ops: list[dict[str, Any]] = []
    if track is None:
        name = _unique(project, label_name or ("Batteria" if drums else item["name"]))
        ops.append({"op": "track.add", "track": {
            "name": name, "kind": "midi", "role": "drums" if drums else instruments.role(item),
            "instrument": item["id"], "clips": [clip]}})
    else:
        name = track["name"]
        if item and item["id"] != track.get("instrument"):
            ops.append({"op": "track.update", "trackId": track["id"], "patch": {"instrument": item["id"]}})
        before = track.get("clips") or []
        kept = before if modo == "sovrapponi" else slicing.erase(before, start, end)
        ops += slicing.ops(track["id"], before, [*kept, clip])
    if part.chords and not project.get("chords"):
        ops.append({"op": "project.update", "patch": {"chords": [
            {**c.json_dict(), "start": round(c.start + start, 6), "end": round(c.end + start, 6)}
            for c in part.chords]}})
    studio.apply(project["id"], ops, f"Aggiunta la traccia {name}" if track is None else
                 f"Note {'aggiunte' if modo == 'sovrapponi' else 'riscritte'} in {name}")

    after = studio.project(project["id"])
    written = next((t for t in after["tracks"] if track and t["id"] == track["id"]), None) or next(
        t for t in after["tracks"] if t["name"] == name)
    span = f"{grid.label(start)}→{grid.label(end)}"
    lines = [f"Scritto in {fmt.quote(written['name'], 40)} {written['id']} ({written.get('instrument')}): "
             f"{len(part.notes)} {'colpi' if drums else 'note'}, battute {span}."]
    if part.chords:
        names = [c.name for c in part.chords]
        lines.append("Accordi: " + " ".join(n for i, n in enumerate(names) if i == 0 or n != names[i - 1])[:120])
    if str(written.get("instrument")) == "organ.church.pedal":
        manuals = [t for t in after["tracks"] if str(t.get("instrument")).startswith("organ.church.") and t["id"] != written["id"]
                   and (t.get("instrumentParams") or {}).get("pedale") != 0]
        if manuals:
            lines.append(f"I manuali ({', '.join(fmt.quote(t['name'], 40) for t in manuals)}) raddoppiano già il basso al pedale: "
                         "con una traccia di pedale vera spegnilo, `edit_project` track.update patch {instrumentParams:{pedale:0}}.")
    if drums:
        others = [t for t in after["tracks"] if t["id"] != written["id"] and t["kind"] == "midi"
                  and t.get("role") in ("kick", "drums") and not t.get("mute")
                  and any(c["start"] < end - 0.01 and c["start"] + c["duration"] > start + 0.01 for c in t["clips"])]
        if others:
            lines.append("Nello stesso tratto suonano anche: "
                         + ", ".join(fmt.quote(t["name"], 40) for t in others) + " (controlla i doppioni).")
    lines.append(f"Prossimo passo: `listen_back` battute {span}, poi `mix_tracks`.")
    return "\n".join(lines)


@tool("write_part")
def scrivi_parte(musica: str, strumento: str = "", da: str = "", traccia: str = "", battute: int = 0,
                 stile: str = "", ottava: int = 0, swing: float = 50,
                 modo: Literal["sostituisci", "sovrapponi"] = "sostituisci", nome: str = "",
                 progetto: str = "") -> str:
    """Scrive note o un giro di accordi suonati da uno strumento: una melodia, un basso, un pianoforte. Per farlo fare da solo: `add_accompaniment`. Sintassi: read_guide("notazione").

    musica: «C4:1 E4:.5 G4 | …» (durate in quarti), «Am7 | F | C | G», o le righe «b9 1:C4/1» di `read_notes`.
    strumento: id o descrizione, per una traccia nuova. traccia: scrive in una che c'è; nel tratto «sostituisci» toglie ciò che c'era.
    da: dove comincia; «battute 9-16» ripete fino a riempirle. battute: ripete o taglia a N.
    stile (solo accordi): tenute, quarti, ottavi, levare, stab, charleston, arpeggio, ballad, alberti, basso. ottava -2..2. swing 50-75."""
    return _write(musica, project=studio.project(progetto), strumento=strumento, da=da, traccia=traccia,
                  battute=battute, modo=modo, nome=nome, drums_only=False, style=stile, octave=ottava, swing=swing)


@tool("write_drums")
def scrivi_batteria(griglia: str, da: str = "", battute: int = 0, traccia: str = "", kit: str = "",
                    swing: float = 50, modo: Literal["sostituisci", "sovrapponi"] = "sostituisci",
                    nome: str = "", progetto: str = "") -> str:
    """Scrive la batteria a griglia, un pezzo per riga, 16 caselle = 1 battuta:
    kick: x.....x.x.......
    snare: ....x.......x...
    hat: x.x.x.x.x.x.x.x.
    x colpo, X accento, g fantasma, . pausa, «|» divide le battute.

    Riscrive la traccia «Batteria» o la crea (con `nome`, un'altra). «sostituisci» rifà tutto il tratto; per aggiungere un pezzo «sovrapponi». da/battute come in `write_part`. kit: es. «drums.lofi». swing 50-75."""
    return _write(griglia, project=studio.project(progetto), strumento=kit, da=da, traccia=traccia,
                  battute=battute, modo=modo, nome=nome, drums_only=True, swing=swing)


def _wanted(elementi: list[str] | None) -> set[str] | None:
    if not elementi:
        return None
    out: set[str] = set()
    for word in elementi:
        if fold(word) not in PARTS:
            raise ToolError(f"Elemento {fmt.quote(word, 30)} sconosciuto. Scegli tra: batteria, cassa, percussioni, "
                            "basso, accordi, tappeto, arpeggio, melodia, rumore.")
        out.update(PARTS[fold(word)])
    return out


@tool("create_beat")
def crea_beat(genere: str, bpm: float = 0, tonalita: str = "", battute: int = 8,
              elementi: list[str] | None = None, strumenti: dict[str, str] | None = None,
              seme: int | None = None, variante: int = 0, nome: str = "", progetto: str = "") -> str:
    """Compone un beat completo a più tracce (batteria, basso, accordi, melodia…) con effetti, lo ascolta e ne regola i volumi (circa -14 LUFS), in una decina di secondi.

    genere: boombap, lofi, trap, drill, house, techno, dnb, reggaeton, afrobeat, pop, rock, jazz, bossanova, funk, disco, synthwave, ambient; anche con l'umore («trap scuro», «house solare»). bpm e tonalita vuoti = tipici del genere. battute: oltre 8 aggiunge intro, parti, stacco e finale (32 = brano breve).
    strumenti: parte → strumento, es. {"melodia": "sax tenore", "rumore": "vinile"}.
    elementi: solo alcune parti tra batteria, cassa, percussioni, basso, accordi, tappeto, arpeggio, melodia, rumore. seme: stesso seme, stesso beat; con variante=1, 2… stessi accordi, strumenti e forma ma motivo, basso e batteria nuovi («simile ma diverso»).
    progetto: vuoto = progetto nuovo (con `nome`); un nome o id = aggiunge le tracce a quello, col suo tempo."""
    from plak.music import patterns  # numpy solo quando serve

    wanted = _wanted(elementi)
    studio.demone.ensure()
    chosen: dict[str, str] = {}
    for word, ref in (strumenti or {}).items():
        parts = _wanted([word]) or set()
        part = "drums" if "drums" in parts else min(parts)
        chosen[part] = instruments.resolve(ref)["id"]
        if wanted is not None:
            wanted |= parts
    target = studio.project(progetto) if progetto else None
    if target and target["tracks"]:
        bpm, tonalita = bpm or float(target.get("bpm") or 0), tonalita or target.get("key") or ""
    try:
        beat = patterns.make(genere, bpm=bpm or None, key=tonalita, bars=battute, seed=seme, instruments=chosen, variant=variante)
    except ValueError as error:
        raise ToolError(str(error)) from None

    missing = ""
    if wanted is not None:
        kept = [t for t in beat.tracks if t.part in wanted]
        if not kept:
            raise ToolError("Questo genere non ha gli elementi chiesti. Ha: "
                            + ", ".join(t.name for t in beat.tracks) + ".")
        ids = {t.id for t in kept}  # un duck che ascolta una traccia tolta non ha senso
        for track in kept:
            track.effects = [e for e in track.effects if e["type"] != "duck" or e["params"].get("source") in ids]
        absent = [w for w in elementi or [] if not {t.part for t in kept} & set(PARTS[fold(w)])]
        missing = f"Il genere non ha: {', '.join(fmt.clean(w, 30) for w in absent)}." if absent else ""
        beat = replace(beat, tracks=kept)

    new = target is None
    if new:
        name = fmt.clean(nome, 60, quotes=True) or f"{beat.name} {beat.bpm:g}"
        target = studio.demone.post("/api/projects", {"name": name, "bpm": beat.bpm, "key": beat.key})
    for track in beat.tracks:
        track.name = _unique(target, track.name)
    ops = beat.ops(include_bpm=new or not target["tracks"])
    for key, current in (("chords", target.get("chords")), ("sections", target.get("sections"))):
        if current:  # quelli del progetto comandano
            ops[0]["patch"].pop(key, None)
    if not new and target["tracks"]:
        ops[0]["patch"].pop("key", None)
    if not ops[0]["patch"]:
        ops = ops[1:]
    studio.apply(target["id"], ops, labels.beat(beat.name, beat.key, new))
    if new:
        studio.open(target["id"])

    lines = [f"{'Creato il progetto' if new else 'Aggiunto a'} {fmt.quote(target['name'], 60)} ({target['id']}).",
             beat.summary()]
    if missing:
        lines.append(missing)
    if target.get("downbeats"):
        lines.append("Attenzione: il brano ha una sua griglia analizzata, il beat invece parte da 0 a tempo "
                     "costante. Per seguirlo meglio `add_accompaniment`.")
    said, findings = balance.beat(target["id"], {t.name: t.part for t in beat.tracks}, beat.genre, new)
    if said:
        lines.append(said)
    lines += [f"- {f}" for f in findings[:4]]
    lines.append("Prossimo passo: `listen_back` (immagini e misure); per cambiare una parte `write_part` o `write_drums`.")
    return "\n".join(lines)
