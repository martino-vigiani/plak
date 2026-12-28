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
# Ogni schema vale in italiano e in inglese: l'utente scrive in una delle due.
_BEFORE = re.compile(r"(?:(?:ok|okay|va bene|s[iì]|dai|allora|ehi|ciao|claude|per favore|perfavore|senti|ora|adesso|poi|e|puoi|potresti|riesci a|vorrei|voglio|"  # it
                     r"please|pls|yes|yeah|yep|sure|alright|all right|so|then|and|now|hey|hi|hello|just|go ahead and|can you|could you|would you|will you|"
                     r"i want to|i['’]?d like to|i would like to|i want you to|i['’]?d like you to)\b[\s,.!]*)*", re.I)
_DO = re.compile(r"(?:(?P<fallo>(?:elimin|cancell|butt)a(?:mi)?|rimuovi(?:mi)?|togli(?:mi)?|delete|remove|erase|trash|discard|get rid of|throw (?:away|out))|"  # it
                 r"(?:elimin|cancell|butt)are|rimuovere|togliere)\b\s*", re.I)  # it
_AFTER = (r"[\s,.!?»\"”')]*(?:(?:per favore|perfavore|grazie|subito|adesso|ora|pure|dai|"  # it
          r"please|pls|plz|thank you|thanks|thx|right now|right away|immediately|now|then|for me|too{why})\b[\s,.!?)]*)*")
_DONE = re.compile(_AFTER.format(why=""), re.I)
_DONE_WHY = re.compile(_AFTER.format(
    why=r"|(?:che |perché )?(?:non (?:(?:mi|ci) )?(?:piace|serve|convince)(?: più)?|(?:mi )?fa (?:schifo|cagare|pena)|è brutt[oa])"  # it
        r"|(?:(?:because|cuz|as|since)\s+)?(?:i (?:don['’]?t|do not|no longer) (?:like|need|want) (?:it|that one)(?: any ?more)?"
        r"|i hate it|it (?:sucks|stinks)|it(?:['’]?s| is) (?:ugly|awful|terrible|bad|useless|rubbish|crap))"), re.I)
# Un sì e basta: «sì, metti più riverbero» è un'altra richiesta, non una conferma.
_YES = re.compile(r"[\s.,!]*((s[iìí]+|ok(ay)?|vai|certo|esatto|fallo|procedi|grazie|pure|eliminalo|cancellalo|buttalo|toglilo|buttala|eliminala|cancellala|via|"  # it
                  r"yes|yeah|yep|yup|sure|go ahead|go for it|do it|please|thank you|thanks|exactly|correct|confirmed|confirm|proceed|"
                  r"delete it|remove it|erase it|trash it|get rid of it)[\s.,!]*)+", re.I)
# Una negazione, un'ipotesi o un ripensamento in qualunque punto del messaggio: non è una richiesta chiara.
# Tra il verbo e ciò che si elimina: «butta via quel progetto», «elimina pure il remix».
_LEAD = re.compile(r"(?:(?:via|pure|anche|subito|il|lo|la|quel|quello|quella|questo|questa|the|this|that|my|also|just)\b\s*|l['’]\s*|[«\"“'])+", re.I)  # it
_THING = re.compile(r"(?:(?P<progetto>progetto|project)|(?P<remix>remix)|(?P<variante>variante|variant|fork)|(?P<copia>copia|copy)|(?:brano|canzone|song))\b\s*", re.I)  # it
# In inglese il genere può venire dopo il nome: «delete the Marta project».
_KIND_AFTER = re.compile(r"(?:[\"”'»]+\s*|\s+)(?:(?P<progetto>project)|(?P<remix>remix)|(?P<variante>variant|fork)|(?P<copia>copy)|song)\b", re.I)  # it
# «the last project», «the other song»: indicano quale, non sono pezzi di un nome.
_WHICH = {"last", "latest", "first", "second", "third", "other", "next", "previous", "current", "recent", "original", "same", "empty", "whole",
          "entire", "only", "oldest", "newest"}
_OF = re.compile(r"(?:di|del|della|chiamat[oa]|named|called|titled|of)\b\s*", re.I)  # it
# Parole che stanno nei nomi dei progetti ma di solito parlano di una traccia: da sole non indicano un progetto.
_VAGUE = {"voce", "voci", "piano", "basso", "batteria", "chitarra", "synth", "organo", "archi", "tracce", "traccia", "brano", "canzone", "remix", "live",  # it
          "feat", "prod", "official", "video", "audio", "senza", "titolo", "nuovo", "variante", "copia", "progetto",  # it
          "voice", "vocal", "vocals", "bass", "drum", "drums", "guitar", "organ", "strings", "keys", "track", "tracks", "song", "new", "without",
          "untitled", "title", "variant", "copy", "project"}
# Un salvato si toglie con un comando in testa al messaggio, che ne nomina uno solo e non dice altro.
_UNSAVE = re.compile(r"(?:(?:elimin|cancell|butt|lev)a(?:lo|la|mi)?|rimuovi(?:lo|la)?|togli(?:lo|la|mi)?|togliere|levare|eliminare|rimuovere|"  # it
                     r"unsave|unbookmark|delete|remove|erase|trash|discard|get rid of)\b", re.I)
_SAVED = re.compile(r"(?:segnalibro|salvat[oa]|preferit[oa]|traccia|bookmark|saved(?: item| sound)?|favorite|track)\b\s*"  # it
                    r"(?:(?:di|del|della|a|al|alla|of|for|to|from)\b\s*)?[«\"“']?", re.I)  # it
_SAVED_AFTER = re.compile(r"(?:[\"”'»]+\s*|\s+)(?:bookmark|saved item|saved sound)\b", re.I)
_FROM = re.compile(r"[\s,»\"”']*(?:da(?:i|l|gli)?|from|out of)\s+(?:(?:miei|my|the)\s+)?"  # it
                   r"(?:salvati|segnalibri|preferiti|saved(?: items| ones| sounds| list)?|bookmarks|favorites)\b" + _AFTER.format(why=""), re.I)  # it
_TOOL = re.compile(r"(?:custom )?(?:attrezzo|tool)\b\s*(?:(?:chiamato|called|named)\b\s*)?[«\"“']?", re.I)  # it
_TOOL_AFTER = re.compile(r"(?:[\"”'»]+\s*|\s+)(?:custom )?tool\b", re.I)
# “Make me a helper that…”: the verb, then the helper, in the same sentence. What comes after is its character, and may well say “never”.
_HELPER = re.compile(r"\b(?:fa(?:mmi|tti|i|cci|re)?|crea\w*|scriv\w+|prepar\w+|costru\w+|salva\w*|aggiung\w+|cambia\w*|modific\w+|corregg\w+|aggiorna\w*|vo(?:glio|rrei)|"  # it
                     r"make|create|write|build|prepare|save|add|change|edit|update|fix|want|need|i['’]?d like)\b[^.!?\n]{0,40}?"
                     r"\b(?:aiutant[ei]|assistent[ei]|sub-?agent[ei]?|agent[ei]|helpers?|assistants?|(?:sub-?)?agents?)\b", re.I)  # it
_NO = re.compile(r"\b(?:no|non|mai|senza|evit\w+|tien\w+|not|never|don|dont|cannot|can['’]t|cant|doesn|doesnt|didn|didnt|won['’]t|wont|shouldn|shouldnt|"  # it
                 r"isn|isnt|without|avoid\w*|keep\w*|unless)\b", re.I)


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


def _named(rest: str, names: dict[str, str], done: re.Pattern[str], *, sure: bool, partial: bool = True) -> str | None:
    """Il solo progetto che `rest` nomina, per intero o con parole del nome («Tesla»), e niente altro dopo.
    `sure`: prima c'era già «il progetto», quindi anche «Piano» è un nome e non una traccia."""
    whole = [k for k, n in names.items() if n and (sure or n not in _VAGUE) and rest.startswith(n) and done.fullmatch(rest[len(n):])]
    if whole:
        return whole[0] if len(whole) == 1 else None
    part = []
    for key, name in names.items() if partial else ():
        own, at, clear = set(re.findall(r"\w+", name)), 0, False
        while (word := re.compile(r"\s*(\w+)").match(rest, at)) and word[1] in own:
            at, clear = word.end(), clear or (len(word[1]) > 3 and word[1] not in _VAGUE)
        if clear and done.fullmatch(rest[at:]):
            part.append(key)
    return part[0] if len(part) == 1 else None


def _fits(kind: str | None, names: dict[str, str], projects: dict[str, Any]) -> dict[str, str]:
    """I progetti che possono essere «il remix», «la copia», «la variante»."""
    if kind == "remix":
        return {k: n for k, n in names.items() if "remix" in n}
    if kind == "copia":
        return {k: n for k, n in names.items() if "copia" in n or "copy" in n}  # it
    if kind == "variante":
        return {k: n for k, n in names.items() if projects[k]["variant"]}
    return names


def _one(rest: str, names: dict[str, str], fits: dict[str, str], done: re.Pattern[str], *, sure: bool, partial: bool = True) -> str | None:
    ids = [k for k in names if rest.startswith(k.lower()) and done.fullmatch(rest[len(k):])]
    return ids[0] if ids else _named(rest, fits, done, sure=sure, partial=partial)


def _target(text: str, seen: dict[str, Any]) -> str | None:
    """Il solo progetto che il messaggio chiede di eliminare. Nel dubbio nessuno: Claude chiederà quale."""
    text, projects = text.lower().strip(), seen["projects"]
    verb = _DO.match(text, _BEFORE.match(text).end())
    if verb is None:
        return None
    done = _DONE_WHY if verb["fallo"] else _DONE    # «eliminare Marta non serve» dice il contrario di «elimina Marta, non serve»
    names = {k: str(p["name"]).lower().strip() for k, p in projects.items()}
    rest = text[verb.end():]
    rest = rest[lead.end():] if (lead := _LEAD.match(rest)) else rest
    if thing := _THING.match(rest):
        rest, kind = rest[thing.end():], thing.lastgroup
        fits = _fits(kind, names, projects)
        if done.fullmatch(rest):        # «il remix» e basta: vale se ce n'è uno solo
            here = seen["here"]         # il progetto aperto quando l'ha scritto, non quello di adesso
            if kind == "progetto":  # it
                return here if here in names else None
            return next(iter(fits)) if kind and len(fits) == 1 else None
        rest = rest[of.end():] if (of := _OF.match(rest)) else rest
        return _one(rest.lstrip("«\"“' "), names, fits, done, sure=True)
    if found := _one(rest, names, names, done, sure=False):
        return found
    for after in _KIND_AFTER.finditer(rest):
        if done.fullmatch(rest[after.end():]):
            head = rest[:after.start()]
            return _one(head, names, _fits(after.lastgroup, names, projects), done, sure=True, partial=not _WHICH & set(head.split()))
    return None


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
    rest = _SAVED_AFTER.sub("", rest, count=1)       # «remove the Chopin bookmark»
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
    if not plain or not rest.startswith(plain):
        return False
    after = rest[len(plain):]
    after = after[tail.end():] if (tail := _TOOL_AFTER.match(after)) else after
    return bool(_DONE.fullmatch(after))


def may_keep_helper() -> bool:
    """A helper stays for every conversation to come: only if the user's last message asks for one, or the one before it that a “yes” confirms."""
    messages = _messages()
    if messages is None:
        return True
    text = messages[-2] if len(messages) > 1 and _YES.fullmatch(messages[-1]) else messages[-1] if messages else ""
    return bool((asked := _HELPER.search(text)) and not _NO.search(text[:asked.end()]))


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
