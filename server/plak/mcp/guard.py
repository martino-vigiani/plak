"""Difese della chat nella dashboard, dove un titolo di video ostile potrebbe suggerire azioni.

Il runner passa i messaggi scritti dall'utente in un file: eliminare un progetto e importare da un
indirizzo valgono solo se l'ha chiesto lui. Fuori dalla chat (Claude Code) non si applica: lì ci sono
i permessi dell'utente.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

_YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
# Una richiesta di eliminare vale solo se TUTTO il messaggio è riconosciuto: cortesia, verbo, cosa, ed eventualmente il motivo.
# Una parola in più (una negazione, un'ipotesi, un ripensamento, un'altra richiesta) e Claude deve chiedere.
_BEFORE = re.compile(r"(?:(?:ok|okay|va bene|s[iì]|dai|allora|ehi|ciao|claude|per favore|perfavore|please|senti|ora|adesso|poi|e|puoi|potresti|riesci a|vorrei|voglio|can you|could you)\b[\s,.!]*)*", re.I)
_DO = re.compile(r"(?:(?P<fallo>(?:elimin|cancell|butt)a(?:mi)?|rimuovi(?:mi)?|togli(?:mi)?|delete|remove)|(?:elimin|cancell|butt)are|rimuovere|togliere)\b\s*", re.I)
_AFTER = r"[\s,.!?»\"”')]*(?:(?:per favore|perfavore|grazie|please|subito|adesso|ora|pure|dai{why})\b[\s,.!?)]*)*"
_DONE = re.compile(_AFTER.format(why=""), re.I)
_DONE_WHY = re.compile(_AFTER.format(why=r"|(?:che |perché )?(?:non (?:(?:mi|ci) )?(?:piace|serve|convince)(?: più)?|(?:mi )?fa (?:schifo|cagare|pena)|è brutt[oa])"), re.I)
# Un sì e basta: «sì, metti più riverbero» è un'altra richiesta, non una conferma.
_YES = re.compile(r"[\s.,!]*((s[iìí]+|ok(ay)?|vai|certo|esatto|fallo|procedi|yes|grazie|pure|eliminalo|cancellalo|buttalo|toglilo|buttala|eliminala|cancellala|via)[\s.,!]*)+", re.I)
# Una negazione, un'ipotesi o un ripensamento in qualunque punto del messaggio: non è una richiesta chiara.
# Tra il verbo e ciò che si elimina: «butta via quel progetto», «elimina pure il remix».
_LEAD = re.compile(r"(?:(?:via|pure|anche|subito|the|il|lo|la|quel|quello|quella|questo|questa|this|that)\b\s*|l['’]\s*|[«\"“'])+", re.I)
_THING = re.compile(r"(?:(?P<progetto>progetto|project)|(?P<remix>remix)|(?P<variante>variante|fork)|(?P<copia>copia)|(?:brano|canzone|song))\b\s*", re.I)
_OF = re.compile(r"(?:di|del|della|chiamat[oa]|named)\b\s*", re.I)
# Parole che stanno nei nomi dei progetti ma di solito parlano di una traccia: da sole non indicano un progetto.
_VAGUE = {"voce", "voci", "piano", "basso", "batteria", "chitarra", "synth", "organo", "archi", "tracce", "traccia", "brano", "canzone", "remix", "live",
          "feat", "prod", "official", "video", "audio", "senza", "titolo", "nuovo", "variante", "copia", "progetto"}
# Un salvato si toglie con un comando in testa al messaggio, che ne nomina uno solo e non dice altro.
_UNSAVE = re.compile(r"(?:(?:elimin|cancell|butt|lev)a(?:lo|la|mi)?|rimuovi(?:lo|la)?|togli(?:lo|la|mi)?|togliere|levare|eliminare|rimuovere|unsave|delete|remove)\b", re.I)
_SAVED = re.compile(r"(?:segnalibro|salvat[oa]|preferit[oa]|traccia|bookmark)\b\s*(?:(?:di|del|della|a|al|alla)\b\s*)?[«\"“']?", re.I)
_FROM = re.compile(r"[\s,»\"”']*(?:da(?:i|l|gli)?|from)\s+(?:(?:miei|my|the)\s+)?(?:salvati|segnalibri|preferiti|saved|bookmarks)\b" + _AFTER.format(why=""), re.I)
_TOOL = re.compile(r"(?:attrezzo|tool)\b\s*(?:chiamato\b\s*)?[«\"“']?", re.I)
_NO = re.compile(r"\b(?:no|non|mai|senza|evit\w+|tien\w+|not|never|don)\b", re.I)


def _said() -> dict[str, Any] | None:
    """Ciò che il runner ha scritto all'arrivo del messaggio, o None fuori dalla chat."""
    if os.environ.get("PLAK_CHAT") != "1":
        return None
    try:
        data = json.loads(Path(os.environ.get("PLAK_CHAT_TESTO", "")).read_text())
        return {"messages": [str(m) for m in data["messages"]], "seen": [{"here": s.get("here"), "projects": dict(s.get("projects") or {})} for s in data.get("seen") or []]}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"messages": [], "seen": []}


def _messages() -> list[str] | None:
    """Messaggi dell'utente (l'ultimo in fondo), o None fuori dalla chat."""
    said = _said()
    return None if said is None else said["messages"]


def _named(rest: str, names: dict[str, str], done: re.Pattern[str], *, sure: bool) -> str | None:
    """Il solo progetto che `rest` nomina, per intero o con parole del nome («Tesla»), e niente altro dopo.
    `sure`: prima c'era già «il progetto», quindi anche «Piano» è un nome e non una traccia."""
    whole = [k for k, n in names.items() if n and (sure or n not in _VAGUE) and rest.startswith(n) and done.fullmatch(rest[len(n):])]
    if whole:
        return whole[0] if len(whole) == 1 else None
    part = []
    for key, name in names.items():
        own, at, clear = set(re.findall(r"\w+", name)), 0, False
        while (word := re.compile(r"\s*(\w+)").match(rest, at)) and word[1] in own:
            at, clear = word.end(), clear or (len(word[1]) > 3 and word[1] not in _VAGUE)
        if clear and done.fullmatch(rest[at:]):
            part.append(key)
    return part[0] if len(part) == 1 else None


def _target(text: str, seen: dict[str, Any]) -> str | None:
    """Il solo progetto che il messaggio chiede di eliminare. Nel dubbio nessuno: Claude chiederà quale."""
    text, projects = text.lower().strip(), seen["projects"]
    verb = _DO.match(text, _BEFORE.match(text).end())
    if verb is None:
        return None
    done = _DONE_WHY if verb["fallo"] else _DONE    # «eliminare Marta non serve» dice il contrario di «elimina Marta, non serve»
    fits = names = {k: str(p["name"]).lower().strip() for k, p in projects.items()}
    rest = text[verb.end():]
    rest = rest[lead.end():] if (lead := _LEAD.match(rest)) else rest
    if thing := _THING.match(rest):
        rest, kind = rest[thing.end():], thing.lastgroup
        if kind in ("remix", "copia"):
            fits = {k: n for k, n in names.items() if kind in n}
        elif kind == "variante":
            fits = {k: n for k, n in names.items() if projects[k]["variant"]}
        if done.fullmatch(rest):        # «il remix» e basta: vale se ce n'è uno solo
            here = seen["here"]         # il progetto aperto quando l'ha scritto, non quello di adesso
            if kind == "progetto":
                return here if here in names else None
            return next(iter(fits)) if kind and len(fits) == 1 else None
        rest = rest[of.end():] if (of := _OF.match(rest)) else rest
        rest = rest.lstrip("«\"“' ")
    ids = [k for k in names if rest.startswith(k.lower()) and done.fullmatch(rest[len(k):])]
    return ids[0] if ids else _named(rest, fits, done, sure=thing is not None)


def may_delete(project_id: str, name: str) -> bool:
    said = _said()
    if said is None:
        return True
    messages, seen = said["messages"], said["seen"]
    # «togli il remix» · «lo butto?» · «sì» o «eliminalo»: la richiesta sta nel messaggio prima, coi nomi di allora
    back = 2 if len(messages) > 1 and _YES.fullmatch(messages[-1]) else 1
    if len(messages) < back or len(seen) < back:
        return False
    # Nato o rinominato dopo la richiesta: non è quello di cui parlava l'utente.
    if any((s["projects"].get(project_id) or {}).get("name") != name for s in seen[-back:]):
        return False
    return _target(messages[-back], seen[-back]) == project_id


def may_unsave(saved_id: str, saved: dict[str, str]) -> bool:
    """`saved`: tutti i salvati (id → nome). Vale se l'ultimo messaggio ne nomina uno solo, ed è questo. Due con lo stesso nome: serve l'id."""
    messages = _messages()
    if messages is None:
        return True
    text = messages[-1].lower().strip() if messages else ""
    order = _UNSAVE.match(text, _BEFORE.match(text).end())
    if order is None or _NO.search(text):
        return False
    rest = text[order.end():].lstrip()
    rest = rest[lead.end():] if (lead := _LEAD.match(rest)) else rest
    thing = _SAVED.match(rest)
    rest = rest[thing.end():] if thing else rest
    ids = [k for k in saved if rest.startswith(k.lower()) and any(p.fullmatch(rest[len(k):]) for p in (_DONE, _FROM))]
    if ids:
        return ids == [saved_id]
    names = {k: n.lower().strip() for k, n in saved.items()}
    hits = {k for done in (_FROM, _DONE) if (k := _named(rest, names, done, sure=True))}
    return hits == {saved_id}


def may_discard(name: str) -> bool:
    """Un attrezzo si elimina se l'ultimo messaggio chiede quello, per nome («elimina l'attrezzo taglia-silenzi»), e nient'altro."""
    messages = _messages()
    if messages is None:
        return True
    text = re.sub(r"[-_\s]+", " ", messages[-1].lower()).strip() if messages else ""
    order = _UNSAVE.match(text, _BEFORE.match(text).end())
    if order is None or _NO.search(text):
        return False
    rest, plain = text[order.end():].lstrip(), re.sub(r"[-_]+", " ", name.lower()).strip()
    rest = rest[lead.end():] if (lead := _LEAD.match(rest)) else rest
    rest = rest[thing.end():] if (thing := _TOOL.match(rest)) else rest
    return bool(plain) and rest.startswith(plain) and bool(_DONE.fullmatch(rest[len(plain):]))


def youtube_id(url: str) -> str | None:
    """L'id del video, solo se l'indirizzo è davvero di YouTube."""
    try:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.scheme not in ("http", "https") or "@" in parts.netloc or parts.port not in (None, 80, 443):
            return None
    except ValueError:
        return None
    host, path = (parts.hostname or ""), parts.path.strip("/").split("/")
    if host == "youtu.be":
        found = path[0]
    elif host in _YOUTUBE:
        found = path[1] if len(path) > 1 and path[0] in ("shorts", "live", "embed") else parse_qs(parts.query).get("v", [""])[0]
    else:
        return None
    return found if re.fullmatch(r"[\w-]{11}", found, re.A) else None


def canonical(origin: str) -> str:
    """Un video di YouTube diventa il suo indirizzo pulito: parametri aggiunti da altri non partono."""
    video = youtube_id(origin.strip())
    return f"https://www.youtube.com/watch?v={video}" if video else origin.strip()


def _words(text: str) -> set[str]:
    return {w.strip("<>()[]\"'«»“”,;.!?") for w in text.split()}


def _found_file() -> Path:
    from plak.core import paths

    return paths.home() / "agent" / "trovati.json"


def _found() -> list[str]:
    try:
        return [str(v) for v in json.loads(_found_file().read_text())]
    except (OSError, ValueError, TypeError):
        return []


def remember_found(videos: list[str]) -> None:
    """Ciò che `search_youtube` ha trovato si può importare anche se il link non l'ha scritto l'utente. Un indirizzo letto altrove no."""
    from plak.core.files import write_atomic

    folder = _found_file().parent
    folder.mkdir(parents=True, exist_ok=True)
    write_atomic(_found_file(), json.dumps(list(dict.fromkeys([*videos, *_found()]))[:300]).encode())


def may_import(origin: str) -> bool:
    messages = _messages()
    if messages is None:
        return True
    text, origin = "\n".join(messages), origin.strip()
    words = _words(text)
    if "://" in origin or youtube_id(origin):
        video = youtube_id(origin)
        if video and video in _found():
            return True
        return origin.strip("?!.,;") in words or bool(video and video in {youtube_id(w) for w in words if "." in w})
    name = Path(origin).name
    return origin in text or ("." in name and len(name) > 4 and name in text)
