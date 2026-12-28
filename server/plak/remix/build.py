"""Le ricette del remix: dalle due canzoni sulla stessa griglia alle tracce del progetto nuovo. Tutto in battute, niente audio."""
from __future__ import annotations

import math
from typing import Any

from plak.core import lang
from plak.core.models import new_id
from plak.core.names import section_kind
from plak.core.ops import DRUM_ROLES

from .align import RemixError, Song, short, slide, window

STYLES = ("morbido", "filtro", "eco", "ponte", "taglio")
LOW = DRUM_ROLES | {"bass"}
BEAT = 0.25         # di battuta
SLIP = 0.07         # di battuta: quanto le due voci si possono toccare senza che si senta


def heard(song: Song) -> list[dict[str, Any]]:
    """Le tracce che contano: quelle che si sentono, senza il brano intero se è già separato."""
    split = [t for t in song.tracks if t["role"] != "mix" and t["clips"]]
    return [t for t in split if not t["mute"]] or song.tracks


def chosen(role: str, track_id: str, wanted: set[str]) -> bool:
    """`wanted`: ruoli («vocals») o id di tracce."""
    return track_id in wanted or role in wanted or ("drums" in wanted and role in DRUM_ROLES)


def named(track: dict[str, Any], song: Song) -> dict[str, Any]:
    return {**track, "name": f"{track['name']} · {short(song.name)}"[:120], "guest": song.guest}


def mashup(base: Song, guest: Song, roles: set[str], move: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """La base di uno con le parti `roles` dell'altro. Le parti che non servono arrivano mute, pronte da riaccendere."""
    lead = max(0, -base.first)
    parts = [t for t in guest.tracks if chosen(t["role"], t["src"], roles) and t["clips"] and t["role"] != "mix"]
    taken = {t["id"] for t in parts if not t["mute"]} or {t["id"] for t in parts}
    if not taken:
        raise RemixError(lang.t("No part to take in “{name}”: separate it into tracks first", name=short(guest.name)))
    if all(t["role"] == "mix" for t in heard(base)):
        raise RemixError(lang.t("“{name}” has to be separated into tracks first", name=short(base.name)))
    out = []
    for t in heard(base):
        part = window(base, named(t, base), base.first, base.last, lead + base.first)
        out.append({**part, "mute": t["mute"] or chosen(t["role"], "", roles)})
    a, b = max(guest.first, -move - lead), min(guest.last, base.last - move)
    audible = {t["id"] for t in heard(guest)}
    for t in guest.tracks:
        if t["id"] in taken or (t["id"] in audible and t["role"] != "mix"):
            part = window(guest, named(t, guest), a, b, lead + a + move)
            out.append({**part, "mute": t["id"] not in taken})
    out.sort(key=lambda t: t["mute"])
    return out, {"chords": slide(base.chords, base.bar, base.first, base.last, lead + base.first),
                 "sections": slide(base.sections, base.bar, base.first, base.last, lead + base.first), "meet": lead + a + move}


def _sweep(track: dict[str, Any], mode: str, bar: float, points: list[tuple[float, float]]) -> None:
    """Un filtro che si muove: (battuta, Hz)."""
    fx = new_id("fx")
    track["effects"] = [*track["effects"], {"id": fx, "type": "filter", "enabled": True, "params": {"mode": mode, "freq": points[0][1], "q": 0.9}}]
    steps = []
    for (a, f0), (b, f1) in zip(points, points[1:]):    # le frequenze si percepiscono in ottave: si sale a passi uguali
        steps += [(a + (b - a) * i / 16, f0 * (f1 / f0) ** (i / 16)) for i in range(16)]
    steps.append(points[-1])
    track["automation"][f"{fx}.freq"] = [{"time": round(at * bar, 6), "value": round(hz, 2)} for at, hz in steps]


def _echo(track: dict[str, Any], bar: float, beats: int, at: float) -> None:
    """L'ultima battuta prima di `at` finisce nell'eco, che si spegne sopra il brano nuovo."""
    fx = new_id("fx")
    track["effects"] = [*track["effects"], {"id": fx, "type": "delay", "enabled": True,
                        "params": {"timeMs": round(min(4000, bar / beats * 0.75 * 1000), 2), "feedback": 0.6, "mix": 0.0, "pingpong": 1}}]
    track["automation"][f"{fx}.mix"] = [{"time": round(max(0, at + d) * bar, 6), "value": v} for d, v in ((-1.0, 0.0), (-0.5, 0.35), (0, 0.6))]


def passage(a: Song, b: Song, leave: int, enter: int, bars: int, style: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Da un brano all'altro. `leave`: battuta del primo in cui comincia il passaggio; `enter`: da dove entra il secondo."""
    lead = max(0, -a.first)
    x, bar = lead + leave, a.bar
    n = 0 if style in ("eco", "taglio") else bars
    half = max(1, math.ceil(n / 2)) if n else 0
    out = []
    for t in heard(a):
        t = named(t, a)
        low, drums, voice = t["role"] in LOW, t["role"] in DRUM_ROLES, t["role"] == "vocals"
        end, fade = leave + n, float(n)
        if style == "taglio":
            end, fade = leave - BEAT, 0.0
        elif style == "eco":
            end, fade = leave - (2 * BEAT if low else 0), 0.0
        elif style == "ponte":
            end, fade = (leave + n, 0.0) if drums else (leave + (0 if voice else BEAT), BEAT)
        elif voice:
            end, fade = leave + BEAT, BEAT      # due voci insieme si pestano i piedi
        elif low and style == "morbido":
            end, fade = leave + half, 0.0       # un solo basso e una sola cassa alla volta: ci si dà il cambio sul battere
        elif style == "morbido":
            fade = float(n - half) if n > half else 1.0
        part = window(a, t, a.first, end, lead + a.first, fade_out=fade)
        if style == "filtro" and not voice:
            _sweep(part, "hp", bar, [(max(0, x - 0.01), 20.0), (x + n, 1800.0 if not low else 900.0)])
        if style == "eco" and not low:
            _echo(part, bar, a.beats, x)
        out.append(part)
    for t in heard(b):
        t = named(t, b)
        low, drums, voice = t["role"] in LOW, t["role"] in DRUM_ROLES, t["role"] == "vocals"
        late, fade = 0, 0.0
        if n:
            late = n if drums and style == "ponte" else half if low else 0
            fade = 0.0 if low or voice else float(half)
        part = window(b, t, enter + late, b.last, x + late, fade_in=fade)
        if style == "filtro" and not voice and not low:
            _sweep(part, "lp", bar, [(x, 350.0), (x + n, 21000.0)])
        out.append(part)
    marks = {k: slide(getattr(a, k), bar, a.first, leave, lead + a.first) + slide(getattr(b, k), bar, enter, b.last, x) for k in ("chords", "sections")}
    return out, {**marks, "meet": x}


def handoff(a: Song, b: Song, out: float, into: float, bars: int, *, nudge: int = 0, halves: bool = True, rest: tuple[float, float] = (0.03, 0.03)) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """La voce del primo finisce su una parola, quella del secondo riparte da un'altra, e intanto una base si scioglie nell'altra.

    `out`, `into`: battute (con la virgola) della fine e dell'inizio delle due parole. Il verso nuovo cade sul suo movimento, alla prima
    battuta in cui il primo ha finito di parlare; se il silenzio sarebbe lungo si entra a metà battuta (`halves`: il ritmo lo regge).
    `nudge`: movimenti prima (negativo) o dopo di così. `rest`: quanto si può sforare dopo l'una e prima dell'altra senza toccare le parole vicine."""
    lead = max(0, -a.first)
    down = round(into)
    late = into - down
    free = out - late - SLIP
    meet = float(math.ceil(free))
    if halves and a.beats == 4 and (meet + late - out) * a.bar > 1.0:
        meet = math.ceil(free * 2) / 2
    if nudge:
        meet += nudge / a.beats
        if meet < free - 1e-6:
            raise RemixError(lang.t("Any earlier and the two voices overlap: pick a word that ends earlier, or one in the second song that starts later"))
    half = max(1, math.floor(min(bars // 2 or 1, meet - max(0, a.first), a.last - meet if a.last > meet else bars)))
    before = min(half, down - b.first)
    x = lead + meet
    if meet < 1:
        raise RemixError(lang.t("The word in the first song comes too early: there is nothing before it"))
    if b.last - down < 2:
        raise RemixError(lang.t("Almost nothing is left after the word in the second song"))
    out_, bar = [], a.bar
    for t in heard(a):
        t = named(t, a)
        low, voice = t["role"] in LOW, t["role"] == "vocals"
        end = out + rest[0] if voice else meet if low else min(a.last, meet + half)
        part = window(a, t, a.first, end, lead + a.first, fade_out=0.05 if voice else 0.0 if low else float(end - meet + half))
        if voice:
            _echo(part, bar, a.beats, lead + out)
        elif not low:
            _sweep(part, "hp", bar, [(max(0, x - half), 20.0), (x, 160.0), (x + half, 1200.0)])
        out_.append(part)
    for t in heard(b):
        t = named(t, b)
        low, voice = t["role"] in LOW, t["role"] == "vocals"
        start = into - rest[1] if voice else down if low else down - before
        part = window(b, t, start, b.last, x + start - down, fade_in=0.0 if voice or low else float(before))
        if not voice and not low and before:
            _sweep(part, "lp", bar, [(x - before, 450.0), (x, 16000.0), (x + 0.5, 21000.0)])
        out_.append(part)
    marks = {k: slide(getattr(a, k), bar, a.first, meet, lead + a.first) + slide(getattr(b, k), bar, down, b.last, x) for k in ("chords", "sections")}
    return out_, {**marks, "meet": x + late, "turn": x, "gap": (meet + late - out) * bar, "downbeats": counted([(0.0, x), (x, x + b.last - down)])}


def counted(spans: list[tuple[float, float]]) -> list[float] | None:
    """L'inizio di ogni battuta, se da qualche parte ce n'è una corta (un brano entra a metà); se no None: basta il tempo."""
    if all(abs(p - round(p)) < 1e-6 for span in spans for p in span):
        return None
    out: list[float] = []
    for start, end in spans:
        k = start
        while k < end - 0.01:
            out.append(round(k, 6))
            k += 1
    return out


REST = {"filter.hp": 20.0, "filter.lp": 21000.0, "delay": 0.0}


def versions(a: Song, b: Song, tries: list[dict[str, Any]], around: int = 6, *, halves: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Più passaggi brevi uno dopo l'altro, da confrontare: di ognuno le battute attorno all'incontro. `tries`: [{out, into, bars, name, nudge, rest}]."""
    made: dict[tuple[bool, str], dict[str, Any]] = {}
    chords, sections, spans, meets, at = [], [], [], [], 0.0
    bar = a.bar
    for v in tries:
        tracks, info = handoff(a, b, v["out"], v["into"], v["bars"], nudge=v.get("nudge", 0), halves=halves, rest=v.get("rest", (0.03, 0.03)))
        x = info["turn"]
        start = max(0, math.floor(x) - around)
        size = x + around - start
        for t in tracks:
            part = window(a, t, start, start + size, at, fade_in=0.25, fade_out=1.0)
            own = made.setdefault((t["guest"], t["src"]), {**part, "clips": [], "automation": {}, "effects": []})
            known = {e["id"] for e in own["effects"]}
            own["effects"] += [e for e in part["effects"] if e["id"] not in known]
            own["clips"] += part["clips"]
            kinds = {e["id"]: e for e in part["effects"]}
            for key, points in part["automation"].items():
                e = kinds.get(key.split(".")[0])
                rest = REST.get(f"filter.{e['params']['mode']}" if e and e["type"] == "filter" else e["type"] if e else "")
                if rest is not None and e:   # finita la sua versione, il filtro si riapre
                    points = [*([{"time": 0.0, "value": rest}, {"time": at * bar - 0.002, "value": rest}] if at else []), *points, {"time": (at + size) * bar + 0.002, "value": rest}]
                own["automation"].setdefault(key, []).extend(points)
        chords += slide([{**c} for c in info["chords"]], bar, start, start + size, at)
        sections.append({"start": round(at * bar, 6), "end": round((at + size) * bar, 6), "label": v["name"][:40]})
        meets.append({"name": v["name"][:40], "start": at, "meet": at + info["meet"] - start, "gap": info["gap"]})
        spans += [(at, at + x - start), (at + x - start, at + size + 1)]
        at += size + 1
    return [t for t in made.values() if t["clips"]], {"chords": chords, "sections": sections, "meet": meets[0]["meet"], "tries": meets, "downbeats": counted(spans)}


def alternate(a: Song, b: Song, bars: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Un pezzo dell'uno e un pezzo dell'altro, sempre sul battere."""
    lead = max(0, -a.first)
    points = {id(a): 0, id(b): _entry(b)}
    out = {id(s): [(t, []) for t in heard(s)] for s in (a, b)}
    chords, sections, at, meet = [], [], lead, 0
    turn = 0
    while True:
        s = (a, b)[turn % 2]
        start = points[id(s)]
        size = min(bars, s.last - start)
        if size < min(4, bars):
            break
        first = a.first if turn == 0 else start
        for t, parts in out[id(s)]:
            early = BEAT if t["role"] == "vocals" else 0.0      # le frasi cantate partono un soffio prima del battere
            parts.append(window(s, t, first - (early if turn else 0), start + size - early, at + first - start - (early if turn else 0), fade_in=0.03 if turn else 0, fade_out=0.06))
        chords += slide(s.chords, s.bar, start, start + size, at)
        sections.append({"start": round(at * s.bar, 6), "end": round((at + size) * s.bar, 6), "label": short(s.name)})
        if turn == 1:
            meet = at
        points[id(s)] += size
        at += size
        turn += 1
    if turn < 2:
        raise RemixError(lang.t("The songs are too short to alternate"))
    tracks = []
    for s in (a, b):
        for t, parts in out[id(s)]:
            whole = {**named(t, s), "clips": [c for p in parts for c in p["clips"]], "automation": {}}
            for key in t["automation"]:
                whole["automation"][key] = [pt for p in parts for pt in p["automation"].get(key, [])]
            tracks.append(whole)
    return tracks, {"chords": chords, "sections": sections, "meet": meet}


def _entry(s: Song) -> int:
    """Dove comincia la sostanza: dopo l'intro."""
    for item in s.sections:
        if section_kind(item["label"].split(" ")[0]) != "intro" and item["start"] > -0.5:
            return max(0, round(item["start"] / s.bar))
    return 0
