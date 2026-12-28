"""Remix di due brani."""
from __future__ import annotations

import re
from typing import Any, Literal

import anyio.to_thread

from . import fmt, tracks
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio
from .t_parole import heard, listened, stamp
from .timeline import fold

EXACT = re.compile(r"\s*(?:\d+:\d{1,2}[.,]\d+|\d+[.,]\d+\s*(?:s|sec|secondi)?)\s*")     # al centesimo: non si arrotonda alla battuta
SCENE = {"nome": "name", "battute": "bars", "base": "base", "batteria": "drums", "voce": "voice", "gancio": "hook", "effetto": "effect", "turno": "turn"}


def _parts(names: list[str], project: dict[str, Any]) -> list[str]:
    """«voce» → vocals; il nome di una traccia sua → id."""
    out = []
    for name in names:
        named = next((t["id"] for t in project["tracks"] if fold(t["name"]) == fold(name) or t["id"] == name), None)
        role = next((r for r, words in tracks.ROLE_WORDS.items() if fold(name) in words), None)
        out.append(role or named or tracks.find(project, name)["id"])
    return out


def _where(project: dict[str, Any], text: str, *, end: bool) -> tuple[float, bool]:
    """(secondi, preciso?). Parole cantate («taglia un dito», anche senza virgolette) → la fine o l'inizio della frase."""
    plain = str(text).strip()
    quoted = plain[:1] in "«\"“'" and plain[-1:] in "»\"”'"
    if not quoted:
        try:
            return studio.grid(project).time(plain), bool(EXACT.fullmatch(plain))
        except ToolError:
            if not re.search(r"[a-zà-ù]{2}", plain.lower()):
                raise
    words = plain.strip("«»\"“”' ")
    got = heard(project["id"], find=words)
    hits = got.get("found") or []
    name = fmt.quote(project["name"], 40)
    if not hits or hits[0]["like"] < 0.6:
        near = "; ".join(f"{stamp(h['start'])}-{stamp(h['end'])} {fmt.clean(h['text'], 80, quotes=True)}" for h in hits[:4])
        raise ToolError(f"In {name} non sento {fmt.quote(words, 80)}" + (f". Di simile: {near}" if near else "") + ". Leggi il testo con `read_lyrics` e usa le sue parole, o i suoi tempi.")
    return hits[0]["end" if end else "start"], True


def _words_in(*points: str) -> bool:
    """Se fra i punti c'è qualcosa che non è un tempo, serve il testo."""
    return any(p and not re.fullmatch(r"\s*(?:[\d:.,\s]+(?:s|sec|secondi)?|(?:battuta|batt\.?|bar|b)\s*[\d.:]+|inizio|fine|qui|cursore|start|end)\s*", str(p), re.I) for p in points)


def _versions(a: dict[str, Any], b: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, r in enumerate(rows):
        after, then = str(r.get("dopo") or ""), str(r.get("attacca") or "")
        if not after or not then:
            raise ToolError(f"Versione {i + 1}: servono `dopo` (fine nel primo) e `attacca` (inizio nel secondo).")
        out.append({"voiceOut": _where(a, after, end=True)[0], "voiceIn": _where(b, then, end=False)[0], "bars": int(r.get("battute") or 8),
                    "nudge": int(r.get("sposta") or 0), "name": str(r.get("nome") or f"{i + 1}. {fmt.clean(after, 14)} / {fmt.clean(then, 14)}")})
    return out


def _by_rhyme(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    """Senza indicazioni: le rime migliori, in punti lontani fra loro, con abbastanza musica prima e dopo."""
    from plak.music import lyrics

    found, out = lyrics.rhymes(heard(a["id"])["lines"], heard(b["id"])["lines"], limit=60), []
    room = 8 * studio.grid(b).bar_length
    for r in found:
        end, start = r["first"]["end"], r["second"]["start"]
        if end < room or start > b["duration"] - room or any(abs(end - v["voiceOut"]) < 10 or abs(start - v["voiceIn"]) < 5 for v in out):
            continue
        out.append({"voiceOut": end, "voiceIn": start, "bars": 8, "name": f"{len(out) + 1}. rima in -{r['sound']}"})
        if len(out) == 3:
            return out
    if not out:
        raise ToolError("Non trovo rime abbastanza chiare da provare da solo: leggi i due testi con `read_lyrics` e indica `versioni`.")
    return out


def _scenes(a: dict[str, Any], b: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, r in enumerate(rows):
        wrong = set(r) - {*SCENE, "base_da", "voce1_da", "voce2_da"}
        if wrong:
            raise ToolError(f"Scena {i + 1}: non conosco {', '.join(sorted(wrong))}. Vedi `read_guide(\"uso\", parte=\"remix\")`.")
        row = {SCENE[k]: v for k, v in r.items() if k in SCENE}
        if r.get("base_da"):
            row["baseAt"] = _where(b if str(r.get("base")) == "2" else a, r["base_da"], end=False)[0]
        voices = {n: _where(p, r[f"voce{n}_da"], end=False)[0] for n, p in (("1", a), ("2", b)) if r.get(f"voce{n}_da")}
        out.append({**row, **({"voiceAt": voices} if voices else {})})
    return out


@tool("remix_songs")
async def remix(ctx: Context, secondo: str, primo: str = "", tipo: Literal["sovrapponi", "passaggio", "alterna", "intreccio", "idee", "prove"] = "sovrapponi",
                dal_secondo: list[str] | None = None, stile: Literal["morbido", "filtro", "eco", "ponte", "taglio"] = "morbido",
                battute: int = 0, punto_primo: str = "", punto_secondo: str = "", sposta: int = 0, versioni: list[dict[str, Any]] | None = None,
                scene: list[dict[str, Any]] | None = None, bpm: float = 0, semitoni: int | None = None, nome: str = "") -> str:
    """Unisce due brani già importati e separati in un progetto NUOVO (gli originali restano): allinea tempo, battute, tonalità e volume. `primo` vuoto = quello aperto. Per ritoccare un remix già fatto: `join_phrases` (le voci), `dissolve_beats` (le basi).

    tipo:
    - sovrapponi: base del primo + `dal_secondo` («voce», o nomi di tracce).
    - passaggio: dal primo si arriva al secondo. Con parole cantate nei punti («taglia un dito» → «esco») la voce del primo finisce lì, quella del secondo attacca subito dopo, le basi si sciolgono. Senza parole: `stile` (ponte = sola batteria).
    - prove: 1-5 passaggi brevi uno dopo l'altro, per far scegliere l'utente a orecchio. versioni: [{dopo, attacca, battute?, sposta?, nome?}]; vuoto = le rime migliori.
    - intreccio: remix creativo a scene, melodie simili che si agganciano, strofe a turno, salite e respiri. Da solo fa la scaletta; `scene` per deciderla (campi in read_guide("uso", parte="remix")).
    - alterna: un pezzo a testa, `battute` ciascuno.
    - idee: non crea niente: melodie simili, strofe pulite, rime.
    punto_primo / punto_secondo: un tempo, una sezione o parole cantate. Vuoti = decide dagli accordi. sposta: il secondo entra tanti movimenti prima (-) o dopo (+): per «un po' prima», «un po' dopo».
    battute: lunghezza del passaggio, 8 se vuoto. semitoni: del secondo, vuoto = automatico."""
    def prepare() -> tuple[dict[str, Any], dict[str, Any]]:
        studio.demone.ensure()
        a, b = studio.project(primo), studio.project(secondo)
        if a["id"] == b["id"]:
            raise ToolError("Servono due brani diversi: indica anche `primo`, o importa il secondo con `import_song`.")
        return a, b

    a, b = await anyio.to_thread.run_sync(prepare)
    asked = [punto_primo, punto_secondo, *(str(v.get(k) or "") for v in versioni or [] for k in ("dopo", "attacca")),
             *(str(s.get(k) or "") for s in scene or [] for k in ("base_da", "voce1_da", "voce2_da"))]
    if tipo in ("idee", "prove", "intreccio") or _sung([a, b], asked):
        strict = tipo == "prove" or _sung([a, b], asked)
        if waiting := await listened(ctx, [a["id"], b["id"]], strict=strict):
            return waiting

    def build() -> dict[str, Any]:
        params: dict[str, Any] = {"first": a["id"], "second": b["id"], "mode": tipo, "style": stile}
        if dal_secondo:
            params["take"] = _parts(dal_secondo, b)
        if tipo == "prove":
            params["versions"] = _versions(a, b, versioni) if versioni else _by_rhyme(a, b)
        elif tipo == "intreccio" and scene:
            params["scenes"] = _scenes(a, b, scene)
        elif punto_primo or punto_secondo:
            points = [_where(p, where, end=end) if where else None for p, where, end in ((a, punto_primo, True), (b, punto_secondo, False))]
            if tipo == "passaggio" and any(x and x[1] for x in points):
                if None in points:
                    raise ToolError("Per passare sulla parola servono tutti e due i punti: dove finisce il primo e da dove attacca il secondo.")
                params["voiceOut"], params["voiceIn"], params["nudge"] = points[0][0], points[1][0], sposta
            else:
                params.update({k: x[0] for k, x in zip(("outAt", "inAt"), points) if x})
        for key, value in (("bars", battute), ("bpm", bpm), ("name", nome)):
            if value:
                params[key] = value
        if semitoni is not None:
            params["semitones"] = semitoni
        return params

    params = await anyio.to_thread.run_sync(build)
    job = await anyio.to_thread.run_sync(studio.start_job, "remix", params, None)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    if tipo == "idee":
        return await anyio.to_thread.run_sync(_ideas, a, b, job["result"])
    return await anyio.to_thread.run_sync(_made, job["result"])


def _sung(projects: list[dict[str, Any]], points: list[str]) -> bool:
    """Se qualche punto è una frase cantata: non un tempo e non una sezione di nessuno dei due."""
    return any(p and _words_in(p) and not any(studio.grid(x).sections(p) for x in projects) for p in points)


def _ideas(a: dict[str, Any], b: dict[str, Any], r: dict[str, Any]) -> str:
    from plak.music import lyrics

    one, two = fmt.quote(a["name"], 40), fmt.quote(b["name"], 40)
    spot = lambda x: f"{stamp(x['at'])}{' ' + fmt.clean(x['section'], 20) if x['section'] else ''}"  # noqa: E731
    lines = [f"{one} (1) e {two} (2) a {fmt.num(r['bpm'])} bpm, il secondo a {r['semitones']:+d} semitoni" + (" (stesse note)." if r["distance"] == 0 else " (tonalità vicine)." if r["distance"] == 1 else ".")]
    lines.append("Melodie che si somigliano, per agganciare una base all'altra (sopra 30% si sente bene):")
    lines += [f"- {round(p['like'] * 100)}%: 1 a {spot(p['first'])} ↔ 2 a {spot(p['second'])}" for p in r["pairs"]] or ["- nessuna"]
    for n, own in enumerate(r["voices"], 1):
        clean = [v for v in own if v["clean"] and v["sung"] > 0.6]
        lines.append(f"Strofe del {n} che cominciano e finiscono pulite: " + (", ".join(spot(v) for v in clean[:10]) or "nessuna sicura"))
    rhymes = lyrics.rhymes(heard(a["id"])["lines"], heard(b["id"])["lines"], 6)
    if rhymes:
        lines.append("Rime da un testo all'altro:")
        lines += [f"- «-{x['sound']}»: 1 {stamp(x['first']['end'])} {fmt.clean(x['first']['text'], 70, quotes=True)} ↔ 2 {stamp(x['second']['start'])} {fmt.clean(x['second']['text'], 70, quotes=True)}" for x in rhymes]
    return "\n".join(lines) + "\nPoi: `remix_songs` tipo «intreccio» (anche con `scene` tue), o «prove» per far sentire più passaggi."


def _made(result: dict[str, Any]) -> str:
    pid = result["projectId"]
    studio.open(pid)
    project = studio.project(pid)
    grid = studio.grid(project)
    shift, tempo = result["semitones"], result["tempo"]
    said = [f"{fmt.num(result['bpm'])} bpm", f"il secondo {'più veloce' if tempo > 0 else 'più lento'} del {fmt.num(abs(tempo))}%" if abs(tempo) >= 0.1 else "stesso tempo",
            f"il secondo spostato di {shift:+d} semitoni" if shift else "tonalità già compatibili" if result.get("distance") in (0, 1) else "tonalità non toccate"]
    rows = "\n".join(f"- {fmt.quote(t['name'], 50)} {t['id']}{' (muta)' if t['mute'] else ''}" for t in project["tracks"])
    notes = "".join(f"\nAttenzione: {fmt.clean(n, 160, quotes=True)}." for n in result.get("notes") or [])
    if (result.get("distance") or 0) > 1:
        notes += "\nAttenzione: le tonalità restano lontane, ascolta se stona."
    head = f"Creato {fmt.quote(project['name'], 60)} {pid}: {', '.join(said)}."
    if result.get("versions"):
        tries = "\n".join(f"- {fmt.clean(v['name'], 40)}: da {stamp(v['start'])}, si incontrano a {stamp(v['meet'])}, {_gap(v['gap'])}" for v in result["versions"])
        return (f"{head} Versioni da confrontare, una dopo l'altra:\n{tries}{notes}\n"
                "Falle sentire all'utente e chiedi quale tenere; poi `remix_songs` tipo «passaggio» con quei punti fa il brano intero.")
    if acts := result.get("scenes"):
        song = lambda x: "" if not x else f"{x['song']} da {stamp(max(0, x['at']))}"  # noqa: E731
        shown = "\n".join(f"- {stamp(s['start'])} {fmt.clean(s['name'], 30)}, {s['bars']} battute: base {song(s['base']) or 'nessuna'}"
                          + (f"; canta {' e '.join(song(v) for v in s['voices'])}" if s["voices"] else "; senza voce")
                          + (f"; a {stamp(s['hook']['start'])} la melodia dell'altro ({round(s['hook']['like'] * 100)}% simile)" if s.get("hook") else "") for s in acts)
        return (f"{head} Scaletta (1 e 2 = i due brani):\n{shown}{notes}\nPer cambiarla rifai con `scene`. Prossimo passo: `listen_back` i cambi di scena, poi racconta le due idee più belle.")
    bar = grid.label(result["meet"])
    if "gap" in result:
        return (f"{head} La voce passa a {stamp(result['meet'])} (battuta {bar}), {_gap(result['gap'])}.{notes}\n{rows}\n"
                "Prossimo passo: `listen_back` attorno al punto. «Prima» o «dopo»: rifai con `sposta` (-2 / +2 movimenti).")
    return (f"{head} I due brani si incontrano alla battuta {bar}.{notes}\n{rows}\n"
            f"Le parti mute sono pronte da riaccendere. Prossimo passo: `listen_back` attorno alla battuta {bar}; se il punto non convince rifai con `punto_primo`/`punto_secondo`, poi `mix_tracks`.")


def _gap(seconds: float) -> str:
    return "una voce attaccata all'altra" if seconds < 0.15 else f"{fmt.num(seconds, 1)} s di respiro fra le due voci"
