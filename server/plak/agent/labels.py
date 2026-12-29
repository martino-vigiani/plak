"""Cosa sta facendo Claude, detto a una persona."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from plak.core.lang import mark, t
from plak.core.names import fold
from plak.mcp.fmt import clean

_FIXED = {
    "get_status": mark("Checking what’s open"), "analyze_song": mark("Analyzing the song"), "read_project": mark("Reading the project"),
    "read_notes": mark("Reading the notes"), "edit_project": mark("Editing the project"), "mix_tracks": mark("Adjusting the mix"),
    "set_tempo_and_key": mark("Changing tempo and key"), "write_drums": mark("Writing the drums"),
    "create_beat": mark("Making the beat"), "generate_audio": mark("Generating audio"), "listen_back": mark("Listening"),
    "export_song": mark("Exporting the song"), "wait_for_job": mark("Waiting for it to finish"), "ask_user": mark("Asking you to listen"),
    "read_guide": mark("Checking the guide"), "find_instruments": mark("Looking for an instrument"), "import_song": mark("Importing the song"),
    "search_youtube": mark("Searching YouTube"), "find_songs": mark("Looking for songs that fit"),
    "remix_songs": mark("Preparing the remix"), "read_lyrics": mark("Listening to the lyrics"),
    "check_transition": mark("Listening to the transition again"), "custom_tools": mark("Picking up a tool"),
    "dissolve_beats": mark("Blending one beat into the other"), "join_phrases": mark("Joining one voice to the other"),
    "manage_projects": mark("Looking at the projects"), "manage_helpers": mark("Looking at the helpers"),
    "use_screen": mark("Showing you on the page"),
}
# Le azioni com'erano in italiano: stanno ancora nelle conversazioni già salvate.
_OLD = {
    "manage_saved": {"cerca": "search", "studia": "study", "salva": "save", "usa": "use", "togli": "remove"},  # it
    "custom_tools": {"elenco": "list", "leggi": "read", "crea": "create", "prova": "test", "usa": "run", "elimina": "delete",  # it
                     "proponi": "suggest", "proposte": "suggestions"},  # it
    "check_request": {"fissa": "set", "controlla": "check"},  # it
    "manage_forks": {"crea": "create", "sposta": "move", "albero": "tree"},  # it
    "set_effect": {"imposta": "set", "aggiungi": "add", "togli": "remove", "spegni": "off", "accendi": "on"},  # it
    "edit_clips": {"dividi": "split", "duplica": "duplicate", "sposta": "move", "silenzia": "mute", "riaccendi": "unmute",  # it
                   "elimina": "delete", "accorcia": "shorten"},  # it
    "control_playback": {"pausa": "pause", "vai": "seek", "togli_loop": "unloop", "seleziona": "select", "apri": "open",  # it
                         "spartito": "sheet"},  # it
    "manage_projects": {"lista": "list", "crea": "create", "apri": "open", "duplica": "duplicate", "elimina": "delete"},  # it
}
_VERBS = {
    "manage_saved": {"search": mark("Looking through saved items"), "study": mark("Studying the style"), "save": mark("Bookmarking it"),
                     "use": mark("Bringing that sound back"), "remove": mark("Removing the bookmark")},
    "custom_tools": {"list": mark("Looking through the tools"), "read": mark("Studying a tool"), "create": mark("Building a tool"), "edit": mark("Fixing a tool"),
                     "test": mark("Testing the tool"), "delete": mark("Deleting the tool"), "suggest": mark("Suggesting a new tool"),
                     "suggestions": mark("Looking at the suggestions")},
    "check_request": {"set": mark("Noting what you want"), "check": mark("Checking it’s what you asked for")},
    "manage_helpers": {"list": mark("Looking at the helpers"), "save": mark("Preparing a helper")},
    "manage_forks": {"create": mark("Creating a fork"), "move": mark("Moving the change to a fork"), "tree": mark("Looking at the variants")},
    "control_playback": {"play": mark("Playing the song"), "pause": mark("Pausing"), "seek": mark("Moving the cursor"),
                         "loop": mark("Looping it"), "unloop": mark("Turning off the loop"), "select": mark("Selecting the track"),
                         "open": mark("Opening the project")},
    "manage_projects": {"create": mark("Creating a project"), "open": mark("Opening the project"),
                        "duplicate": mark("Duplicating the project"), "delete": mark("Deleting the project")},
}
# (con la traccia, senza)
_EFFECT_VERBS = {
    "set": (mark("Adjusting {what} on “{track}”"), mark("Adjusting {what}")),
    "add": (mark("Adding {what} on “{track}”"), mark("Adding {what}")),
    "remove": (mark("Removing {what} on “{track}”"), mark("Removing {what}")),
    "off": (mark("Turning off {what} on “{track}”"), mark("Turning off {what}")),
    "on": (mark("Turning on {what} on “{track}”"), mark("Turning on {what}")),
}
_CUTS = {
    "split": (mark("Cutting “{track}”"), mark("Cutting a track")),
    "duplicate": (mark("Repeating part of “{track}”"), mark("Repeating part of a track")),
    "move": (mark("Moving part of “{track}”"), mark("Moving part of a track")),
    "mute": (mark("Muting part of “{track}”"), mark("Muting part of a track")),
    "unmute": (mark("Unmuting “{track}”"), mark("Unmuting a track")),
    "delete": (mark("Removing part of “{track}”"), mark("Removing part of a track")),
}
_EFFECTS = {"eq": mark("the EQ"), "filter": mark("the filter"), "compressor": mark("the compressor"),
            "saturation": mark("the warmth"), "reverb": mark("the reverb"), "delay": mark("the echo"), "chorus": mark("the chorus##effect"),
            "tremolo": mark("the tremolo"), "crush": mark("the lo-fi"), "width": mark("the width"), "duck": mark("the ducking")}
_INSTRUMENTS = {
    "organ": mark("the organ"), "piano": mark("the piano##step"), "epiano": mark("the electric piano"), "strings": mark("the strings"),
    "brass": mark("the brass"), "bass": mark("the bass##step"), "guitar": mark("the guitar"), "drums": mark("the drums##step"),
    "synth": mark("the synth"), "pad": mark("a pad"), "choir": mark("the choir"), "flute": mark("the flute"), "violin": mark("the violin"),
    "cello": mark("the cello"), "sax": mark("the sax"), "keys": mark("the keys"), "winds": mark("the winds"),
    "harpsichord": mark("the harpsichord"), "lead": mark("a lead synth"), "pluck": mark("a plucked synth"),
    "perc": mark("the percussion"), "world": mark("a world instrument"),
}
# Il nome detto per intero, in una delle due lingue, al posto del nome di famiglia.
_CALLED = {
    "organo": "organ", "pianoforte": "piano", "elettrico": "epiano", "piano elettrico": "epiano", "archi": "strings", "ottoni": "brass",  # it
    "basso": "bass", "chitarra": "guitar", "batteria": "drums", "tappeto": "pad", "coro": "choir", "flauto": "flute",  # it
    "violino": "violin", "violoncello": "cello", "tastiere": "keys", "fiati": "winds", "clavicembalo": "harpsichord",  # it
    "solista": "lead", "pizzicato": "pluck", "percussioni": "perc", "mondo": "world",  # it
    "electric piano": "epiano", "keyboards": "keys", "woodwinds": "winds", "percussion": "perc",
}


def action(name: str, args: dict[str, Any]) -> str:
    """L'azione chiesta allo strumento, col nome di adesso; vuota se non c'è."""
    value = str(args.get("action") or args.get("azione") or "")  # it
    return _OLD.get(name, {}).get(value, value)


def arg(args: dict[str, Any], name: str, old: str) -> Any:
    """Un argomento, col nome di adesso o con quello di prima."""
    return args.get(name) or args.get(old)


def _instrument(value: Any) -> str:
    """«organ.church.plenum» → «l'organo»: basta la famiglia."""
    head = fold(str(value or "").split(".")[0])
    if found := _INSTRUMENTS.get(_CALLED.get(head, head)):
        return t(found)
    return t("“{name}”", name=clean(value, 30)) if value else t("an instrument")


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
    track = _track(arg(args, "track", "traccia"), names)  # it
    done = action(name, args)
    instrument = arg(args, "instrument", "strumento")  # it
    title = arg(args, "name", "nome")  # it
    if name == "search_web":
        what = clean(args.get("query"), 80, quotes=True)
        return t("Searching for “{query}”", query=what) if what else t("Searching online")
    if name == "search_youtube":
        what = clean(arg(args, "query", "cerca"), 80, quotes=True)  # it
        return t("Searching YouTube for “{query}”", query=what) if what else t(_FIXED[name])
    if name == "find_songs":
        song, words, who = (clean(args.get(k), 60, quotes=True) for k in ("song", "words", "artists"))
        return (t("Reading the lines of “{song}”", song=song) if song else t("Looking for songs that say “{words}”", words=words) if words
                else t("Looking for songs by {artists} that fit", artists=who) if who else t(_FIXED[name]))
    if name == "read_web_page":
        site = _site(args.get("url"))
        return t("Reading {site}", site=site) if site else t("Reading a page")
    if name == "write_part":
        return t("Adding {instrument}", instrument=_instrument(instrument))
    if name == "add_accompaniment":
        return t("Accompanying with {instrument}", instrument=_instrument(instrument))
    if name == "convert_track":
        if instrument:
            if track:
                return t("Playing “{track}” with {instrument}", track=track, instrument=_instrument(instrument))
            return t("Playing the track with {instrument}", instrument=_instrument(instrument))
        return t("Transcribing the notes of “{track}”", track=track) if track else t("Transcribing the notes of a track")
    if name == "separate_tracks":
        drums = arg(args, "parts", "pezzi") in ("drums", "batteria")  # it
        return t("Splitting the drums into pieces") if drums else t("Separating the tracks")
    if name == "set_effect":
        with_track, alone = _EFFECT_VERBS.get(done or "set", _EFFECT_VERBS["set"])
        kind = str(arg(args, "type", "tipo") or "").lower()  # it
        what = t(_EFFECTS[kind]) if kind in _EFFECTS else t("an effect")
        return t(with_track, what=what, track=track) if track else t(alone, what=what)
    if name == "edit_clips":
        with_track, alone = _CUTS.get(done, _CUTS["split"])
        return t(with_track, track=track) if track else t(alone)
    if name == "control_playback":
        return t(_VERBS[name].get(done or "play", mark("Controlling playback")))
    if name == "manage_saved":
        return t(_VERBS[name].get(done or "search", mark("Looking through saved items")))
    if name == "custom_tools":
        if done == "suggest" and (what := clean(str(title or ""), 80)):
            return t("Suggesting a new tool: {title}", title=what)
        which = clean(str(title or ""), 40)
        if done == "run" and which:
            return t("Running {name}", name=which)
        if done == "try" and which:
            return t("Trying {name} on a copy", name=which)
        return t(_VERBS[name].get(done or "list", _FIXED[name]))
    if name == "run_code":
        return t("Running my own code on the project") if arg(args, "apply", "applica") else t("Running my own code as a test")  # it
    if name == "use_screen":
        steps = [s for s in args.get("steps") or [] if isinstance(s, dict)]
        if steps and any(s.get("do") in ("click", "type", "set") for s in steps):
            return t("Pressing it on the page")
        return t(_FIXED[name]) if steps else t("Looking at the page")
    if name == "manage_helpers":
        return t(_VERBS[name].get(done or "list", _FIXED[name]))
    if name == "check_request":
        return t(_VERBS[name].get(done or "check", mark("Checking the request")))
    if name == "manage_forks":
        return t(_VERBS[name].get(done or "tree", mark("Looking at the variants")))
    if name == "get_status" and (disk := arg(args, "disk", "spazio")):  # it
        return t("Cleaning up the disk") if disk in ("clean", "libera") else t("Checking how much space Plak takes")  # it
    if name == "undo_changes":
        return t("Restoring the change") if arg(args, "redo", "ripeti") else t("Undoing")  # it
    if name == "manage_projects":
        return t(_VERBS[name].get(done, _FIXED[name]))
    if name == "mix_tracks":
        items = arg(args, "changes", "regolazioni") or []  # it
        found = [n for i in items if isinstance(i, dict) and (n := _track(arg(i, "track", "traccia"), names))]  # it
        if not found:
            return t(_FIXED["mix_tracks"])
        return t("Adjusting {tracks}", tracks=", ".join(t("“{name}”", name=n) for n in found[:3]))
    if name == "edit_project" and (said := arg(args, "label", "etichetta")):  # it
        return clean(said, 60)
    return t(_FIXED.get(name, mark("Working on the project")))
