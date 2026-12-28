"""Cosa sta facendo Claude, detto a una persona."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from plak.mcp.fmt import clean

_FIXED = {
    "get_status": "Guardo cosa c'è aperto", "analyze_song": "Analizzo il brano", "read_project": "Leggo il progetto",
    "read_notes": "Leggo le note", "edit_project": "Modifico il progetto", "mix_tracks": "Regolo il mix",
    "set_tempo_and_key": "Cambio tempo e tonalità", "write_drums": "Scrivo la batteria",
    "create_beat": "Creo il beat", "generate_audio": "Genero l'audio", "listen_back": "Ascolto",
    "export_song": "Esporto il brano", "wait_for_job": "Aspetto che finisca", "ask_user": "Chiedo di ascoltare", "read_guide": "Ripasso la guida",
    "find_instruments": "Cerco uno strumento", "import_song": "Importo il brano", "search_youtube": "Cerco su YouTube", "remix_songs": "Preparo il remix", "read_lyrics": "Ascolto le parole", "check_transition": "Riascolto il passaggio", "custom_tools": "Prendo un attrezzo",
    "dissolve_beats": "Sciolgo una base nell'altra", "join_phrases": "Attacco una voce all'altra", "manage_projects": "Guardo i progetti",
}
_VERBS = {
    "manage_saved": {"cerca": "Guardo tra i salvati", "studia": "Studio lo stile", "salva": "Metto il segnalibro",
                "usa": "Riprendo quel suono", "togli": "Tolgo il segnalibro"},
    "custom_tools": {"elenco": "Guardo tra gli attrezzi", "leggi": "Studio un attrezzo", "crea": "Costruisco un attrezzo", "prova": "Provo l'attrezzo",
                 "elimina": "Elimino l'attrezzo", "proponi": "Propongo uno strumento nuovo", "proposte": "Guardo le proposte"},
    "check_request": {"fissa": "Mi segno cosa vuoi", "controlla": "Controllo se è quello che hai chiesto"},
    "manage_forks": {"crea": "Creo un fork", "sposta": "Sposto la modifica in un fork", "albero": "Guardo le varianti"},
    "set_effect": {"imposta": "Regolo", "aggiungi": "Aggiungo", "togli": "Tolgo", "spegni": "Spengo",
                "accendi": "Accendo"},
    "edit_clips": {"dividi": "Taglio", "duplica": "Ripeto un pezzo di", "sposta": "Sposto un pezzo di",
               "silenzia": "Silenzio un pezzo di", "riaccendi": "Riaccendo", "elimina": "Tolgo un pezzo di"},
    "control_playback": {"play": "Faccio partire il brano", "pausa": "Metto in pausa", "vai": "Sposto il cursore",
              "loop": "Metto in loop", "togli_loop": "Tolgo il loop", "seleziona": "Seleziono la traccia",
              "apri": "Apro il progetto"},
}
_EFFECTS = {"eq": "l'equalizzatore", "filter": "il filtro", "compressor": "il compressore",
            "saturation": "il calore", "reverb": "il riverbero", "delay": "l'eco", "chorus": "il chorus",
            "tremolo": "il tremolo", "crush": "il lo-fi", "width": "la larghezza", "duck": "il ducking"}


def _instrument(value: Any) -> str:
    """«organ.church.plenum» → «l'organo»: basta la famiglia."""
    words = {"organ": "l'organo", "piano": "il pianoforte", "epiano": "il piano elettrico",
             "strings": "gli archi", "brass": "gli ottoni", "bass": "il basso", "guitar": "la chitarra",
             "drums": "la batteria", "synth": "il synth", "pad": "un tappeto", "choir": "il coro",
             "flute": "il flauto", "violin": "il violino", "cello": "il violoncello", "sax": "il sax",
             "keys": "le tastiere", "winds": "i fiati", "harpsichord": "il clavicembalo", "lead": "un synth solista",
             "pluck": "un synth pizzicato", "perc": "le percussioni", "world": "uno strumento dal mondo"}
    head = str(value or "").split(".")[0].lower().strip()
    plain = {phrase.removeprefix("l'").split()[-1]: phrase for phrase in words.values()}  # «organo», «archi»
    return words.get(head) or plain.get(head) or (f"«{clean(value, 30)}»" if value else "uno strumento")


def _track(ref: Any, names: dict[str, str]) -> str:
    """Il nome della traccia; mai un id in faccia all'utente."""
    if not isinstance(ref, str):
        return ""
    if ref in names:
        return clean(names[ref], 30)
    return "" if ref.startswith("trk_") else clean(ref, 30)


def _site(url: Any) -> str:
    try:
        return clean((urlsplit(str(url or "")).hostname or "").removeprefix("www."), 60)
    except ValueError:
        return ""


def label(name: str, args: dict[str, Any] | None = None, names: dict[str, str] | None = None) -> str:
    args, names = args or {}, names or {}
    track = _track(args.get("traccia"), names)
    quoted = f"«{track}»" if track else ""
    if name == "search_web":
        what = clean(args.get("query"), 80, quotes=True)
        return f"Cerco «{what}»" if what else "Cerco online"
    if name == "search_youtube":
        what = clean(args.get("cerca"), 80, quotes=True)
        return f"Cerco «{what}» su YouTube" if what else _FIXED[name]
    if name == "read_web_page":
        return f"Leggo {_site(args.get('url')) or 'una pagina'}"
    if name == "write_part":
        return f"Aggiungo {_instrument(args.get('strumento'))}"
    if name == "add_accompaniment":
        return f"Accompagno con {_instrument(args.get('strumento'))}"
    if name == "convert_track":
        if args.get("strumento"):
            return f"Faccio suonare {quoted or 'la traccia'} con {_instrument(args.get('strumento'))}"
        return f"Trascrivo le note di {quoted or 'una traccia'}"
    if name == "separate_tracks":
        return "Separo la batteria in pezzi" if args.get("pezzi") == "batteria" else "Separo le tracce"
    if name == "set_effect":
        verb = _VERBS[name].get(args.get("azione") or "imposta", "Regolo")
        kind = str(args.get("tipo") or "").lower()
        return f"{verb} {_EFFECTS.get(kind, 'un effetto')}" + (f" su {quoted}" if quoted else "")
    if name == "edit_clips":
        verb = _VERBS[name].get(args.get("azione"), "Taglio")
        return f"{verb} {quoted or 'una traccia'}"
    if name == "control_playback":
        return _VERBS[name].get(args.get("azione") or "play", "Comando la riproduzione")
    if name == "manage_saved":
        return _VERBS[name].get(args.get("azione") or "cerca", "Guardo tra i salvati")
    if name == "custom_tools":
        if args.get("azione") == "proponi" and (title := clean(str(args.get("nome") or ""), 80)):
            return f"Propongo uno strumento nuovo: {title}"
        which = clean(str(args.get("nome") or ""), 40)
        return f"Uso {which}" if args.get("azione") == "usa" and which else _VERBS[name].get(args.get("azione") or "elenco", _FIXED[name])
    if name == "run_code":
        return "Uso un programma mio" + (" sul progetto" if args.get("applica") else " per una prova")
    if name == "check_request":
        return _VERBS[name].get(args.get("azione") or "controlla", "Controllo la richiesta")
    if name == "manage_forks":
        return _VERBS[name].get(args.get("azione") or "albero", "Guardo le varianti")
    if name == "get_status" and args.get("spazio"):
        return "Faccio pulizia sul disco" if args["spazio"] == "libera" else "Guardo quanto spazio occupa Plak"
    if name == "undo_changes":
        return "Ripristino la modifica" if args.get("ripeti") else "Annullo"
    if name == "manage_projects":
        verbs = {"crea": "Creo un progetto", "apri": "Apro il progetto", "duplica": "Duplico il progetto",
                 "elimina": "Elimino il progetto"}
        return verbs.get(args.get("azione"), _FIXED["manage_projects"])
    if name == "mix_tracks":
        items = args.get("regolazioni") or []
        found = [n for i in items if isinstance(i, dict) and (n := _track(i.get("traccia"), names))]
        return "Regolo " + ", ".join(f"«{n}»" for n in found[:3]) if found else _FIXED["mix_tracks"]
    if name == "edit_project" and args.get("etichetta"):
        return clean(args["etichetta"], 60)
    return _FIXED.get(name, "Lavoro sul progetto")
