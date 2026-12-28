"""Il lavoro `remix`: due progetti in, uno nuovo in uscita. Gli originali non si toccano."""
from __future__ import annotations

from typing import Any

import numpy as np

from plak.core.jobs import JobContext, JobError, job
from plak.core.models import SAMPLE_RATE, Clip, Project, new_id

from . import moves  # noqa: F401  (registra i suoi lavori)

MODES = ("sovrapponi", "passaggio", "alterna", "intreccio", "idee", "prove")


@job("remix", heavy=True)
def remix_job(ctx: JobContext, first: str, second: str, mode: str = "sovrapponi", take: list[str] | None = None, style: str = "morbido",
              bars: int = 0, outAt: float | None = None, inAt: float | None = None, bpm: float | None = None,
              semitones: int | None = None, name: str | None = None, voiceOut: float | None = None, voiceIn: float | None = None,
              scenes: list[dict[str, Any]] | None = None, versions: list[dict[str, Any]] | None = None, nudge: int = 0) -> dict[str, Any]:
    """`first` dà il tempo e la tonalità. `take`: ruoli o id delle tracce prese dal secondo (sovrapponi). `outAt`/`inAt`: secondi, nel primo e nel secondo brano.
    `voiceOut`/`voiceIn` (passaggio): fine di una parola del primo e inizio di una del secondo, in secondi: ci si passa la voce lì.
    `nudge`: il secondo entra tanti movimenti prima (negativo) o dopo.
    `versions` (prove): [{voiceOut, voiceIn, bars, name, nudge}], più passaggi brevi uno dopo l'altro da confrontare.
    `scenes` (intreccio): la scaletta, vedi `weave.Scene`. «idee» confronta e basta, senza creare niente."""
    from plak.core.handlers import settle

    from . import build, match
    from .align import STEADY, align, pulse, short, tempo_ratio

    if mode not in MODES:
        raise JobError(f"Tipo di remix sconosciuto «{mode}»: {', '.join(MODES)}")
    if style not in build.STYLES:
        raise JobError(f"Stile sconosciuto «{style}»: {', '.join(build.STYLES)}")
    if first == second:
        raise JobError("Servono due brani diversi")
    roles = set(take or ["vocals"])
    if bars and not 1 <= bars <= 64:
        raise JobError("«bars» va da 1 a 64")
    if semitones is not None and abs(semitones) > 12:
        raise JobError("«semitones» va da -12 a 12")
    if bpm is not None and not 40 <= bpm <= 240:
        raise JobError("«bpm» va da 40 a 240")

    store = ctx.store
    ctx.progress(0.02, "Lettura dei due brani")
    sources = [store.get(first), store.get(second)]
    for p in sources:
        settle(store, p.id, ctx.cancelled)
    sources = [store.get(p.id) for p in sources]
    if (voiceOut is None) != (voiceIn is None):
        raise JobError("Per passare la voce servono tutte e due le parole")
    if abs(nudge) > 16:
        raise JobError("«nudge» va da -16 a 16 movimenti")
    if mode == "prove" and not 1 <= len(versions or []) <= 5:
        raise JobError("Servono da 1 a 5 versioni da confrontare")
    if mode in ("intreccio", "idee"):
        return _weave(ctx, sources, mode, scenes, bpm, semitones, name)
    beats = [pulse(p) for p in sources]
    per = beats[0].beats
    bar = 60 * per / bpm if bpm else beats[0].bar
    goal = 60 * per / bar
    durations = _durations(store, sources)

    ctx.progress(0.08, "Confronto di tempo e tonalità")
    plain = [align(p, bar, 0, durations.get, b, guest=i > 0, beats=per) for i, (p, b) in enumerate(zip(sources, beats))]
    base, guest = plain
    levels, sung = _levels(ctx, sources, beats, plain, mode, roles)
    move = 0
    if mode == "sovrapponi":
        shift, move = _meet(base, guest, sung, semitones, _bar_at(inAt, beats[1], guest), _bar_at(outAt, beats[0], base), match)
    else:
        shift = semitones if semitones is not None else (match.mild(base.key, guest.key) if mode in ("passaggio", "prove") else
                                                         min(match.shifts(base.key, guest.key), key=lambda f: f[1] * 2.5 + abs(f[0]))[0])

    title = name or f"{short(base.name, 40)} {'→' if mode == 'passaggio' else '×'} {short(guest.name, 40)}"
    made = store.create(title, bpm=goal, time_signature=sources[0].time_signature, source={"title": title, "artist": " × ".join(dict.fromkeys(a for p in sources if (a := p.source.artist)))[:120]})
    try:
        for p in sources:
            _share(store, p, made.id)
        songs = []
        for i, (p, b) in enumerate(zip(sources, beats)):
            flat = None
            if b.drift > STEADY:
                ctx.progress(0.3 + 0.3 * i, f"Raddrizzo il tempo di «{short(p.name)}»")
                flat = _straighten(ctx, p, b, b.bar * tempo_ratio(b.bpm, goal), made.id, durations, 0.3 + 0.3 * i)
            songs.append(align(p, bar, shift if i else 0, durations.get, b, flat, guest=i > 0, beats=per))
        ctx.check()
        ctx.progress(0.92, "Montaggio")
        a, b = songs
        if a.first < 0 and _silent(sources[0], beats[0].first):
            a.first = 0         # niente battuta vuota in testa al remix
        if mode == "sovrapponi":
            tracks, info = build.mashup(a, b, roles, move)
            info["meet"] = max(0, max(0, -a.first) + _voiced(b, sung) + move)
        elif mode == "alterna":
            tracks, info = build.alternate(a, b, bars or 16)
        elif mode == "prove" or (voiceOut is not None and voiceIn is not None):
            def bars_at(out: float, into: float) -> tuple[float, ...]:
                return tuple(k.bars(float(t)) * k.bar * s.ratio / s.bar for t, k, s in ((out, beats[0], a), (into, beats[1], b)))
            halves = per == 4 and all(_halves(p, k) for p, k in zip(sources, beats))
            if mode == "prove":
                tries = []
                for i, v in enumerate(versions or []):
                    out, into = bars_at(v["voiceOut"], v["voiceIn"])
                    tries.append({"out": out, "into": into, "bars": int(v.get("bars") or 8), "name": str(v.get("name") or f"Versione {i + 1}"), "nudge": int(v.get("nudge") or 0),
                                  "rest": _rest(sources, float(v["voiceOut"]), float(v["voiceIn"]), bar)})
                tracks, info = build.versions(a, b, tries, halves=halves)
            else:
                tracks, info = build.handoff(a, b, *bars_at(voiceOut, voiceIn), bars or 8, nudge=nudge, halves=halves, rest=_rest(sources, float(voiceOut), float(voiceIn), bar))
        else:
            tracks, info = _pass(a, b, _bar_at(outAt, beats[0], base), _bar_at(inAt, beats[1], guest), bars or 8, style, build)
        _write(store, made.id, tracks, info, levels, sources[0], base.key, mode == "sovrapponi")
    except BaseException:
        store.delete(made.id)
        raise
    notes = [n for s in songs for n in s.notes]
    return {"projectId": made.id, "mode": mode, "semitones": shift, "bpm": round(goal, 3), "tempo": round((1 / songs[1].ratio - 1) * 100, 1),
            "meet": round(info["meet"] * bar, 3), "notes": notes, "distance": match.fifths(base.key, guest.key, shift),
            **({"gap": round(info["gap"], 2)} if "gap" in info else {}),
            **({"versions": [{"name": t["name"], "start": round(t["start"] * bar, 2), "meet": round(t["meet"] * bar, 2), "gap": round(t["gap"], 2)} for t in info["tries"]]} if "tries" in info else {})}


def _weave(ctx: JobContext, sources: list[Project], mode: str, scenes: list[dict[str, Any]] | None, bpm: float | None, semitones: int | None,
           name: str | None) -> dict[str, Any]:
    """Il remix a scene (`weave`), o solo il confronto fra i due brani («idee»)."""
    from plak.music import lyrics

    from . import match, phrases, weave
    from .align import STEADY, align, pulse, short, tempo_ratio

    store = ctx.store
    originals = sources
    sources = [phrases.stems(p) for p in sources]
    beats = [pulse(p) for p in sources]
    per = beats[0].beats
    if bpm is None:         # a metà strada fra i due tempi: ognuno si stira la metà
        bpm = beats[0].bpm / tempo_ratio(beats[1].bpm, beats[0].bpm) ** 0.5
        bpm = round(bpm) if beats[0].drift > STEADY or abs(bpm - beats[0].bpm) > 0.05 else beats[0].bpm
    bar = 60 * per / bpm
    durations = _durations(store, sources)
    maps = []
    for i, (p, b) in enumerate(zip(sources, beats)):
        ctx.progress(0.05 + 0.2 * i, f"Ascolto «{short(p.name)}» frase per frase")
        m = phrases.listen(p, b, align(p, bar, 0, durations.get, b, guest=i > 0, beats=per), ctx.check)
        scale = b.bar * m.song.ratio / bar
        verses = lyrics.sheet(p)
        m.words = [(b.bars(w["start"]) * scale, b.bars(w["end"]) * scale) for v in verses for w in v["words"]]
        m.lines = [(b.bars(v["start"]) * scale, b.bars(v["end"]) * scale) for v in verses]
        maps.append(m)
    weave.check(maps)
    keys = [m.song.key for m in maps]
    if semitones is None:   # prima la teoria (stesse note, poco spostamento), poi l'orecchio fra quelle che restano alla pari
        near = match.shifts(*keys)
        def heard(f: tuple[int, int]) -> float:
            top = weave.twins(maps[0], maps[1], f[0])[:12]
            return (sum(t[0] for t in top) / len(top) if top else 0.0) - 0.02 * abs(f[0]) - 0.1 * f[1]
        semitones = max(near, key=heard)[0]
    share = -int(semitones / 2)     # anche lo spostamento si divide: le voci restano naturali
    if abs(semitones) < 3:
        share = 0
    for m, s in zip(maps, (share, semitones + share)):
        m.song.semitones = s
    if mode == "idee":
        found = weave.ideas(maps)
        def spot(i: int, k: int) -> dict[str, Any]:
            return {"at": round(max(0.0, beats[i].seconds(k * bar / maps[i].song.ratio / beats[i].bar)), 2), "section": maps[i].label(k)}
        return {"mode": mode, "bpm": round(bpm, 2), "semitones": semitones, "distance": match.fifths(*keys, semitones),
                "pairs": [{"like": x["like"], "first": spot(0, x["first"]), "second": spot(1, x["second"])} for x in found["pairs"]],
                "voices": [[{**spot(i, x["bar"]), "sung": x["sung"], "clean": x["clean"]} for x in own] for i, own in enumerate(found["voices"])]}

    plan = weave.read(scenes, maps, lambda i, t: _bar_at(t, beats[i], maps[i].song)) if scenes else weave.plan(maps)
    title = name or f"{short(sources[0].name, 40)} × {short(sources[1].name, 40)}"
    made = store.create(title, bpm=bpm, time_signature=sources[0].time_signature,
                        source={"title": title, "artist": " × ".join(dict.fromkeys(a for p in sources if (a := p.source.artist)))[:120]})
    try:
        for p in sources:
            _share(store, p, made.id)
        for i, (p, b, m) in enumerate(zip(sources, beats, maps)):
            flat = None
            if b.drift > STEADY:
                ctx.progress(0.45 + 0.2 * i, f"Raddrizzo il tempo di «{short(p.name)}»")
                flat = _straighten(ctx, p, b, b.bar * tempo_ratio(b.bpm, bpm), made.id, durations, 0.45 + 0.2 * i, 0.2)
            song = align(p, bar, m.song.semitones, durations.get, b, flat, guest=i > 0, beats=per)
            song.first, song.last = m.song.first, m.song.last       # gli indici dell'ascolto restano questi
            m.song = song
        ctx.check()
        ctx.progress(0.9, "Monto le scene")
        w = weave.Weaver(maps, plan)
        w.run()
        tracks = weave.tracks(w)
        for t in tracks:
            by = weave.level(maps, phrases.group(t["role"]), int(t["guest"]))
            t["gainDb"] = max(-60.0, t["gainDb"] + by)
            for pt in t["automation"].get("gainDb", []):
                pt["value"] = max(-100.0, pt["value"] + by)
        noise = weave.sweeps(w)
        if noise is not None:
            asset = store.add_asset(made.id, noise)
            tracks.append({"id": new_id("trk"), "src": "", "guest": True, "name": "Salite e colpi", "kind": "audio", "role": "fx", "gainDb": 0.0, "pan": 0.0,
                           "mute": False, "effects": [], "automation": {}, "clips": [{"start": 0.0, "duration": asset.duration, "assetId": asset.id, "name": "Salite e colpi"}]})
        info = {"chords": [{**c, "start": round(c["start"] * bar, 6), "end": round(c["end"] * bar, 6)} for c in w.chords],
                "sections": [{**s, "start": round(s["start"] * bar, 6), "end": round(s["end"] * bar, 6)} for s in w.sections]}
        _write(store, made.id, tracks, info, [0.0, 0.0], originals[0], maps[0].song.key, False)
    except BaseException:
        store.delete(made.id)
        raise
    def told(x: tuple[int, int] | None) -> dict[str, Any] | None:
        return None if x is None else {"song": x[0] + 1, "at": round(beats[x[0]].seconds(x[1] * bar / maps[x[0]].song.ratio / beats[x[0]].bar), 1), "section": maps[x[0]].label(x[1])}
    acts = [{"name": s["name"], "start": round(s["bar"] * bar, 2), "bars": s["bars"], "base": told(s["base"]), "voices": [told(v) for v in s["voices"]],
             **({"hook": {"like": h["like"], "from": told(h["from"]), "start": round(h["bar"] * bar, 2)}} if (h := s.get("hook")) else {})} for s in w.told]
    return {"projectId": made.id, "mode": mode, "semitones": semitones, "shifts": [m.song.semitones for m in maps], "bpm": round(bpm, 3),
            "tempo": round((1 / maps[1].song.ratio - 1) * 100, 1), "tempos": [round((1 / m.song.ratio - 1) * 100, 1) for m in maps],
            "meet": next((s["start"] for s in acts if len(s["voices"]) > 1), 0.0), "notes": [n for m in maps for n in m.song.notes],
            "distance": match.fifths(*keys, semitones), "scenes": acts}


def _durations(store, sources: list[Project]) -> dict[str, float]:
    ids = {(p.id, i) for p in sources for t in p.tracks for c in t.clips for i in (c.asset_id, c.render_asset_id) if i}
    return {i: store.asset_info(pid, i).duration for pid, i in ids}


def _share(store, p: Project, target: str) -> None:
    """Gli audio si condividono fra progetti senza copiarli."""
    from plak.core import assets

    folder = store.asset_folder(target)
    for i in {i for t in p.tracks for c in t.clips for i in (c.asset_id, c.render_asset_id) if i}:
        if not assets.exists(folder, i):
            assets.link(store.asset_path(p.id, i).parent, folder, i)


def _silent(p: Project, end: float) -> bool:
    from plak.core import mixdown

    if end < 0.05:
        return True
    head = mixdown.render(p, 0, end - 0.03, apply_master=False)
    return not len(head) or float(np.abs(head).max()) < 0.01


def _rest(sources: list[Project], out: float, into: float, bar: float) -> tuple[float, float]:
    """In battute: metà del silenzio fra la parola e quella accanto, al massimo 0,03. Così non si sente l'inizio o la coda di un'altra parola."""
    from plak.music import lyrics

    one, two = ([(w["start"], w["end"]) for v in lyrics.sheet(p) for w in v["words"]] for p in sources)
    after = min((a - out for a, _ in one if a > out - 0.02), default=1.0)
    before = min((into - b for _, b in two if b < into + 0.02), default=1.0)
    return tuple(min(0.03, max(0.006, gap / 2) / bar) for gap in (after, before))


def _halves(p: Project, beat) -> bool:
    """Se la batteria dice la stessa cosa a inizio e a metà battuta: allora un brano può entrare anche a metà, e il rullante resta dov'era."""
    from scipy.signal import butter, sosfilt

    from plak.core import mixdown
    from plak.core.ops import DRUM_ROLES

    ids = [t.id for t in p.tracks if t.role in DRUM_ROLES and t.clips and not t.mute]
    if not ids:
        return True
    end = min(p.duration, beat.seconds(48))
    audio = sosfilt(butter(2, (180, 5000), "band", fs=SAMPLE_RATE, output="sos"), mixdown.render(p, 0, end, track_ids=ids, apply_master=False).mean(1))
    total = np.r_[0.0, np.cumsum(audio ** 2)]
    rows = []
    for k in range(int(beat.bars(end))):
        at = np.array([beat.seconds(k + q / 4) for q in range(4)])
        i, j = (np.clip(((at + d) * SAMPLE_RATE).astype(int), 0, len(audio)) for d in (-0.01, 0.12))
        rows.append(np.sqrt((total[j] - total[i]) / np.maximum(1, j - i)))
    if len(rows) < 4:
        return True
    hit = np.median(np.array(rows), 0)
    return float(np.abs(hit - np.roll(hit, 2)).sum()) < 0.7 * float(hit.sum()) if hit.sum() > 1e-4 else True


def _bar_at(seconds: float | None, beat, song) -> int | None:
    return None if seconds is None else round((seconds - beat.first) * song.ratio / song.bar)


def _levels(ctx: JobContext, sources, beats, songs, mode: str, roles: set[str]) -> tuple[list[float], np.ndarray]:
    """Di quanto abbassare ciascun brano perché stiano allo stesso livello, e dove suona la parte presa dal secondo."""
    from plak.core import mixdown
    from plak.core.assets import loudness

    from .build import chosen
    from .match import SLOTS

    def level(p: Project, wanted: set[str] | None = None, others: bool = False) -> tuple[float | None, np.ndarray | None]:
        found = [t for t in p.tracks if t.clips and (wanted is None or (t.role != "mix" and chosen(t.role, t.id, wanted) != others))]
        ids = {t.id for t in found if not t.mute} or ({t.id for t in found} if wanted and not others else set())
        if not ids:
            return None, None
        ctx.check()
        p = p.model_copy(update={"tracks": [t.model_copy(update={"mute": False, "solo": False}) for t in p.tracks if t.id in ids]})
        audio = mixdown.render(p, track_ids=list(ids), apply_master=False)
        return loudness(audio), audio

    if mode != "sovrapponi":
        one, two = level(sources[0])[0], level(sources[1])[0]
        gap = (two - one) if one is not None and two is not None else 0.0
        return [min(0.0, gap), min(0.0, -gap)], np.zeros(0)
    part, audio = level(sources[1], roles)
    if part is None or audio is None:
        raise JobError(f"In «{sources[1].name}» non trovo la parte da prendere: va prima separato in tracce")
    goal = level(sources[0], roles)[0]
    if goal is None:
        rest = level(sources[0], roles, others=True)[0]
        goal = None if rest is None else rest - (2 if "vocals" in roles else 4)
    song, beat = songs[1], beats[1]
    power = np.zeros((song.last - song.first) * SLOTS)
    for i in range(len(power)):
        t0, t1 = (((song.first + k / SLOTS) * song.bar / song.ratio + beat.first) for k in (i, i + 1))
        piece = audio[max(0, int(t0 * SAMPLE_RATE)):max(0, int(t1 * SAMPLE_RATE))]
        power[i] = float(np.mean(piece[::8] ** 2)) if len(piece) else 0.0
    gap = 0.0 if goal is None else goal - part
    return [min(0.0, -gap), min(0.0, gap)], (power > max(power.max() * 0.01, 1e-7)).astype(np.float32)


def _meet(base, guest, sung: np.ndarray, semitones: int | None, enter: int | None, at: int | None, match) -> tuple[int, int]:
    """Semitoni e spostamento in battute che fanno andare più d'accordo le due parti."""
    x, y = match.grid(base.chords, base.bar, base.first, base.last), match.grid(guest.chords, guest.bar, guest.first, guest.last)
    start = _voiced(guest, sung)
    starts = [round(s["start"] / base.bar) for s in base.sections]
    if at is not None or enter is not None:
        moves = {(at if at is not None else next((s for s in starts if s >= 4), 0)) - (enter if enter is not None else start)}
    else:
        moves = {m for m in range(-guest.last + 4, base.last - 3) if m % 4 == 0}
        moves |= {s - round(g["start"] / guest.bar) for s in starts for g in guest.sections}
    tries = [(semitones, 0)] if semitones is not None else match.shifts(base.key, guest.key)
    best, found = -1e9, (tries[0][0], 0)
    for shift, far in tries:
        for m in sorted(moves):
            same, inside = match.fit(x, y, sung, shift, (guest.first + m - base.first) * match.SLOTS)
            score = 1.6 * same + 1.2 * inside + 0.35 * _choruses(base, guest, m) + 0.1 * (start + m in starts) - 0.15 * (start + m < 4) - 0.035 * abs(shift) - 0.12 * far
            if score > best + 1e-9:
                best, found = score, (shift, m)
    return found


def _voiced(song, sung: np.ndarray) -> int:
    """La battuta in cui la parte presa comincia davvero a suonare."""
    from .match import SLOTS

    return song.first + (int(np.argmax(sung)) // SLOTS if sung.any() else 0)


def _choruses(base, guest, move: int) -> float:
    """Quanta parte dei ritornelli del secondo cade sui ritornelli del primo."""
    def spans(s):
        return [(i["start"] / s.bar, i["end"] / s.bar) for i in s.sections if i["label"].lower().startswith(("ritornello", "chorus", "drop"))]
    mine, theirs = spans(base), [(a + move, b + move) for a, b in spans(guest)]
    total = sum(b - a for a, b in theirs)
    return sum(max(0.0, min(b, d) - max(a, c)) for a, b in theirs for c, d in mine) / total if total else 0.0


def _pass(a, b, leave: int | None, enter: int | None, bars: int, style: str, build):
    if leave is None:
        end = next((s for s in reversed(a.sections) if s["label"].lower().split(" ")[0] in ("finale", "outro", "coda")), None)
        leave = round(end["start"] / a.bar) if end and end["start"] > 8 * a.bar else (a.last - bars) // 4 * 4
    bars = min(bars, max(1, a.last - leave))
    if leave < 1:
        raise JobError("Il passaggio comincia troppo presto nel primo brano")
    enter = max(0, enter or 0)
    if b.last - enter < bars + 1:
        raise JobError("Dopo il punto d'ingresso il secondo brano è troppo corto per il passaggio")
    return build.passage(a, b, leave, enter, bars, style)


def _straighten(ctx: JobContext, p: Project, beat, length: float, target: str, durations: dict[str, float], start: float, size: float = 0.28) -> Project:
    """Un progetto suonato a mano diventa a tempo costante, con battute lunghe `length`."""
    return relocate(p, lambda t: beat.bars(t) * length, [t for t, _ in beat.marks], ctx.store.asset_folder(target), durations,
                    cancelled=ctx.cancelled, step=lambda part: ctx.progress(start + size * part))


def relocate(p: Project, place, knots: list[float], folder, durations: dict[str, float], cancelled=None, step=lambda _: None) -> Project:
    """Il progetto con ogni istante `t` spostato in `place(t)`, che fra un nodo di `knots` e l'altro è una retta.

    L'audio si stira pezzo per pezzo in un file nuovo dentro `folder`, le note si spostano e basta."""
    from concurrent.futures import ThreadPoolExecutor

    from plak.core import paths
    from plak.core.workers import workers

    q = p.model_copy(deep=True)
    zero = place(0.0)
    todo = [t for t in q.tracks if t.clips and (not t.mute) and t.role != "mix"] or [t for t in q.tracks if t.clips]
    calls = []
    for t in todo:
        t.automation = {k: [pt.model_copy(update={"time": place(pt.time)}) for pt in v] for k, v in t.automation.items()}
        if t.kind == "midi":
            for c in t.clips:
                begin = place(c.start)
                for n in c.notes or []:
                    a, b = place(c.start + n.start - c.offset), place(c.start + n.start - c.offset + n.duration)
                    n.start, n.duration = a - begin, max(0.01, b - a)
                c.start, c.duration, c.offset, c.render_asset_id = begin, place(c.start + c.duration) - begin, 0.0, None
            continue
        bare = t.model_copy(update={"effects": [], "automation": {}, "gain_db": 0.0, "pan": 0.0, "mute": False, "solo": False})
        end = max(c.start + c.duration for c in t.clips)
        calls.append((t, {"project": p.model_copy(update={"tracks": [bare]}).json_dict(), "end": end, "folder": str(folder),
                          "marks": [(float(k), float(place(k) - zero)) for k in knots], "length": place(end) - zero}))
    with ThreadPoolExecutor(max(1, min(3, paths.threads() - 1))) as pool:
        made = pool.map(lambda c: workers.call("plak.remix.handlers:flatten", c[1], cancelled=cancelled), calls)
        for i, ((t, _), asset) in enumerate(zip(calls, made)):
            step((i + 1) / len(calls))
            durations[asset["id"]] = asset["duration"]
            _carry(p, t.id, asset["id"], lambda x: place(x) - zero)
            t.clips = [Clip(name=t.name, start=zero, duration=asset["duration"], asset_id=asset["id"])]
    q.tracks = todo
    q.chords = [c.model_copy(update={"start": place(c.start), "end": place(c.end)}) for c in q.chords]
    q.sections = [s.model_copy(update={"start": place(s.start), "end": place(s.end)}) for s in q.sections]
    return q


def _carry(p: Project, track_id: str, asset_id: str, place) -> None:
    """Le parole già ascoltate valgono anche per l'audio raddrizzato."""
    from plak.music import lyrics

    track = next(t for t in p.tracks if t.id == track_id)
    known = next((d for c in track.clips if c.asset_id and (d := lyrics.known(c.asset_id))), None)
    if known is None:
        return
    words, lines = [], []
    for v in lyrics.sheet(p, track_id):
        lines.append([len(words), len(words) + len(v["words"]) - 1])
        words += [{"row": 0, **w, "start": round(place(w["start"]), 3), "end": round(place(w["end"]), 3)} for w in v["words"]]
    lyrics.remember(asset_id, {**known, "words": words, "lines": lines})


def flatten(project: dict[str, Any], end: float, marks: list[tuple[float, float]], length: float, folder: str) -> dict[str, Any]:
    """Gira in un processo di lavoro: la traccia a secco, col tempo raddrizzato, diventa un audio del remix."""
    from pathlib import Path

    from plak.core import assets, mixdown
    from plak.core.models import new_id
    from plak.instruments import stretch

    p = Project.model_validate(project)
    audio = mixdown.render(p, 0, end, track_ids=[p.tracks[0].id], apply_master=False)
    asset = assets.write_asset(Path(folder), new_id("ast"), stretch.warp(audio, marks, length))
    return {"id": asset.id, "duration": asset.duration}


def _write(store, pid: str, tracks: list[dict[str, Any]], info: dict[str, Any], levels: list[float], base: Project, key: str, keep_master: bool) -> None:
    ops: list[dict[str, Any]] = []
    later: list[dict[str, Any]] = []
    ids = {t["id"] for t in tracks}
    # prima le tracce del primo brano, che tengono il loro colore; poi quelle del secondo, ognuna al suo posto
    for index, t in sorted(enumerate(tracks), key=lambda item: item[1]["guest"]):
        guest = t.pop("guest")
        t.pop("src")
        t["gainDb"] = round(min(6.0, max(-60.0, t["gainDb"] + levels[guest])), 2)
        for pt in t["automation"].get("gainDb", []):
            pt["value"] = round(max(-100.0, pt["value"] + levels[guest]), 2)
        t["solo"], t["origin"] = False, "remix"
        if guest:
            t.pop("color", None)        # il core ne sceglie uno ancora libero: i due brani si distinguono
        # il ducking cita un'altra traccia: si aggiunge quando ci sono tutte
        ducks = [(i, e) for i, e in enumerate(t["effects"]) if e["type"] == "duck"]
        t["effects"] = [e for e in t["effects"] if e["type"] != "duck"]
        for i, e in ducks:
            points = {k: t["automation"].pop(k) for k in list(t["automation"]) if k.split(".")[0] == e["id"]}
            if e["params"].get("source") in ids:
                later.append({"op": "effect.add", "target": t["id"], "index": i, "effect": e})
                later += [{"op": "automation.set", "trackId": t["id"], "param": k, "points": v} for k, v in points.items()]
        ops.append({"op": "track.add", "track": t, "index": index})
    if keep_master:
        later += [{"op": "effect.add", "target": "master", "effect": e.json_dict()} for e in base.master.effects]
    # per pareggiarli si è abbassato il più forte: uno dopo l'altro il volume si può ridare a tutti e due (il limiter tiene i picchi)
    lift = 0.0 if keep_master else min(6.0, -min(levels))
    marks = [{"start": s["start"], "end": s["end"], "label": s["label"]} for s in info["sections"]]
    grid = {}
    if downs := info.get("downbeats"):      # una battuta corta: la griglia si scrive per esteso
        bar, per = 60 * store.get(pid).time_signature[0] / store.get(pid).bpm, store.get(pid).time_signature[0]
        beats = [a + i / per for a, b in zip(downs, [*downs[1:], downs[-1] + 1]) for i in range(max(1, round((b - a) * per)))]
        grid = {"downbeats": [round(k * bar, 6) for k in downs], "beats": [round(k * bar, 6) for k in beats]}
    store.apply(pid, [*ops, *later, {"op": "master.update", "patch": {"gainDb": round(min(0.0, base.master.gain_db) + lift, 2), "limiter": True, "ceilingDb": base.master.ceiling_db}},
                      {"op": "project.update", "patch": {"key": key, "chords": info["chords"], "sections": marks, **grid}}],
                label="Remix", author="sistema", record=False)
