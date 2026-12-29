"""L'intreccio: un remix a scene, dove i due brani si passano melodie e voci.

Ogni scena dice chi suona la base, chi la batteria, chi canta. Il resto lo decide l'ascolto (`phrases`): quale frase del
gancio dell'altro brano somiglia a questa base, dove la voce respira per passare la parola, quale strofa regge su quali accordi.
Tutto in battute; l'unico audio nuovo sono salite e colpi, fatti qui.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from plak.core import lang
from plak.core.models import SAMPLE_RATE, new_id
from plak.core.names import fold

from .align import RemixError, is_chorus, short, slide, window
from .phrases import GROUPS, PHRASE, SLOTS, Map, alike, group, sits, twins

BEAT = 0.25
CLOSE = 0.2             # somiglianza da cui due melodie si possono sovrapporre
LEVELS = {"hook": -3.0, "second": -2.0}
OPEN_LP, OPEN_HP = 21000.0, 20.0


@dataclass(slots=True)
class Scene:
    """`base`, `drums`: 0 (primo brano), 1 (secondo) o None. `voice`: 0, 1, «alterna», «insieme» o None."""
    name: str
    bars: int = 16
    base: int | None = 0
    drums: int | None = 0
    voice: int | str | None = None
    hook: bool = False                  # il gancio dell'altro brano sopra la base
    effect: str = ""                    # apre · respiro · salita · chiude
    turn: int = 4                       # battute a testa quando le voci si alternano
    base_at: int | None = None          # da che battuta del suo brano, se l'ha scelta qualcuno
    voice_at: dict[int, int] = field(default_factory=dict)


EFFECTS = ("", "apre", "respiro", "salita", "chiude")
VOICES = (None, 0, 1, "alterna", "insieme")
# come si scrivono in inglese: la scaletta li accetta nelle due lingue
EFFECT_NAMES = {"apre": lang.mark("open##effect"), "respiro": lang.mark("breath##effect"), "salita": lang.mark("rise##effect"), "chiude": lang.mark("close##effect")}
ENGLISH_EFFECTS = {"open": "apre", "breath": "respiro", "breathe": "respiro", "rise": "salita", "build": "salita", "close": "chiude"}
ENGLISH_VOICES = {"alternate": "alterna", "together": "insieme", "both": "insieme"}


def read(rows: list[dict[str, Any]], maps: list[Map], bar_of) -> list[Scene]:
    """La scaletta scritta da fuori: {name, bars, base, drums, voice, hook, effect, turn, baseAt, voiceAt: {"1": secondi, "2": …}}. I brani sono 1 e 2."""
    out = []
    if not 1 <= len(rows) <= 24:
        raise RemixError(lang.t("A running order has 1 to 24 scenes"))
    for i, r in enumerate(rows):
        def song(key: str, x: Any) -> int | None:
            if x in (None, "", 0, "0"):
                return None
            if x in (1, 2, "1", "2"):
                return int(x) - 1
            raise RemixError(lang.t("Scene {n}: “{key}” is 1, 2 or nothing, not “{value}”", n=i + 1, key=key, value=x))
        voice, effect = r.get("voice"), str(r.get("effect") or "")
        voice = ENGLISH_VOICES.get(voice, voice) if isinstance(voice, str) else voice
        s = Scene(str(r.get("name") or lang.t("Scene {n}", n=i + 1))[:40], int(r.get("bars") or 8), song("base", r.get("base")), song("drums", r.get("drums")),
                  voice if voice in ("alterna", "insieme") else song("voice", voice), bool(r.get("hook")), ENGLISH_EFFECTS.get(effect, effect), int(r.get("turn") or 4))
        if not 1 <= s.bars <= 64 or s.effect not in EFFECTS:
            raise RemixError(lang.t("Scene {n}: 1 to 64 bars, effect one of {effects}", n=i + 1, effects=", ".join(lang.t(EFFECT_NAMES[e]) for e in EFFECTS if e)))
        if s.base is not None and r.get("baseAt") is not None:
            s.base_at = bar_of(s.base, float(r["baseAt"]))
        s.voice_at = {int(k) - 1: bar_of(int(k) - 1, float(t)) for k, t in (r.get("voiceAt") or {}).items() if str(k) in ("1", "2") and t is not None}
        if s.base is None and s.drums is None and s.voice is None:
            raise RemixError(lang.t("Scene {n}: nobody is playing", n=i + 1))
        out.append(s)
    if sum(s.bars for s in out) > 400:
        raise RemixError(lang.t("The remix would be too long"))
    return out


def plan(maps: list[Map]) -> list[Scene]:
    """La scaletta di partenza, adattata a chi ha una voce."""
    sung = [m.has("vocals") for m in maps]
    v = lambda want: want if (all(sung) if isinstance(want, str) else sung[want]) else (0 if sung[0] else 1 if sung[1] else None)  # noqa: E731
    # whole verses, each voice also over the other's backing, few changes; where the backing changes, one dissolves into the other (`melt`)
    return [
        Scene("Intro", 8, base=1, drums=None, effect="apre"),
        Scene(lang.t("Verse##section"), 16, base=0, drums=0, voice=v(0)),
        Scene(lang.t("Second verse##section"), 16, base=0, drums=0, voice=v(1), hook=True),
        Scene(lang.t("Chorus##section"), 16, base=1, drums=1, voice=v(1)),
        Scene(lang.t("Breather"), 8, base=1, drums=None, voice=v(0), effect="respiro"),
        Scene(lang.t("Build##section"), 4, base=1, drums=0, effect="salita"),
        Scene(lang.t("Finale##section"), 16, base=1, drums=0, voice=v(0), hook=True),
        Scene(lang.t("Outro##scene"), 8, base=0, drums=None, effect="chiude"),
    ]


@dataclass(slots=True)
class Part:
    """Un pezzo di un gruppo di tracce: battute `a`-`b` del brano `who`, messe alla battuta `at`."""
    who: int
    group: str
    a: float
    b: float
    at: float
    gain: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0


class Weaver:
    def __init__(self, maps: list[Map], scenes: list[Scene]) -> None:
        self.maps, self.scenes = maps, scenes
        self.parts: list[Part] = []
        self.filters: dict[tuple[int, str], list[tuple[float, float, float]]] = {}      # (battuta, passa-alto, passa-basso)
        self.throws: dict[int, list[float]] = {0: [], 1: []}                            # dove la voce finisce nell'eco
        self.wide: list[tuple[float, float]] = []                                      # tratti in cui la voce sta in una stanza grande
        self.chords: list[dict[str, Any]] = []
        self.sections: list[dict[str, Any]] = []
        self.told: list[dict[str, Any]] = []
        self.rises: list[tuple[float, float]] = []
        self.hits: list[float] = []
        self.next_base: tuple[int, int] | None = None       # (brano, battuta) già promessi alla scena dopo dall'aggancio

    # --- scelte ---

    def verse(self, who: int, n: int, *, chorus: bool, wanted: int | None = None, bed: np.ndarray | None = None) -> int | None:
        """La battuta da cui prendere `n` battute cantate."""
        m = self.maps[who]
        if not m.has("vocals"):
            return None
        if wanted is not None:
            return max(m.song.first, min(wanted, m.song.last - 1))
        best, found = -1e9, None
        for k in m.starts():
            if k + n > m.song.last or (sung := m.sung(k, n)) < 0.25:
                continue
            clean = m.opens(k, 0.35, 0.3)[1] + m.closes(k + n, 0.6, 0.2)[1]
            score = sung + 0.25 * clean + 0.9 * m.fresh("vocals", k, n) + (0.8 if chorus else -0.6) * m.chorus(k, n) + 0.2 * m.loud("vocals", k, n)
            if bed is not None:
                score += 1.6 * sits(m.chroma(k, n, "vocals"), bed)
            if score > best:
                best, found = score, k
        return found

    def bed(self, who: int, n: int, voice: np.ndarray | None, *, strong: bool, after: np.ndarray | None) -> int:
        """La battuta da cui prendere la base: che regga la voce, e che continui la melodia della scena prima (`after`)."""
        m = self.maps[who]
        best, found = -1e9, max(0, m.song.first)
        for k in m.starts():
            if k < m.song.first or k + n > m.song.last:
                continue
            power = m.loud("music", k, n) + 0.6 * m.loud("bass", k, n) + 0.4 * m.loud("drums", k, n)
            score = (0.7 if strong else 0.35) * power + 0.35 * m.fresh("music", k, n) + (0.4 if strong else -0.1) * m.chorus(k, n)
            score -= 0.8 * m.holes("music", k, n)
            if strong:                  # un basso che manca proprio all'attacco della scena la sgonfia
                score -= 1.2 * m.holes("bass", k, n) + 1.0 * m.holes("bass", k, min(PHRASE, n))
            if voice is not None:
                score += 2.2 * sits(voice, m.chroma(k, n, "bass", "music"))
            if after is not None and k - PHRASE >= m.song.first:
                score += 1.2 * alike(after, m.chroma(k - PHRASE, PHRASE, "music"))
            if score > best:
                best, found = score, k
        return found

    def riff(self, who: int, under: np.ndarray) -> tuple[float, int] | None:
        """La frase del brano `who` che somiglia di più a questa base."""
        m = self.maps[who]
        if not m.has("music"):
            return None
        def fits(k: int) -> float:
            """Le melodie che si somigliano, purché le note stiano insieme."""
            tune = m.chroma(k, PHRASE, "music")
            return alike(under, tune) - max(0.0, 0.55 - sits(tune, under))
        tries = [(fits(k), k) for k in m.starts() if k + PHRASE <= m.song.last and m.loud("music", k, PHRASE) > 0.35]
        return max(tries, default=None)

    # --- posa ---

    def put(self, who: int, g: str, a: float, n: float, at: float, **how: float) -> None:
        if not self.maps[who].has(g) or n <= 0:
            return
        self.parts.append(Part(who, g, a, a + n, at, **how))
        self.maps[who].spend(g, a, n)

    def say(self, who: int, k: int, n: int, at: int, *, gain: float = 0.0, after: bool = True) -> tuple[float, float]:
        """`n` battute di voce, tagliate nei respiri attorno a `k` e a `k + n`. `after`: dopo parla l'altro, quindi non si sfora."""
        m = self.maps[who]
        a, _ = m.opens(k, 0.35 if at else 0.0, 0.3)
        b, clean = m.closes(k + n, 0.6, 0.12 if after else 0.4)
        self.put(who, "vocals", a, b - a, at + a - k, gain=gain, fade_in=0.0 if clean else 0.02, fade_out=0.03 if clean else 0.08)
        self.throws[who].append(at + b - k)
        return a, b

    def shade(self, who: int, g: str, a: float, b: float, hp: tuple[float, float] = (OPEN_HP, OPEN_HP), lp: tuple[float, float] = (OPEN_LP, OPEN_LP)) -> None:
        """Filtri dalla battuta `a` alla `b`, e poi di nuovo aperti."""
        lane = self.filters.setdefault((who, g), [])
        steps = max(1, int((b - a) * 4)) if hp[0] != hp[1] or lp[0] != lp[1] else 1
        for i in range(steps + 1):
            x = i / steps       # le frequenze si percepiscono in ottave: si sale a passi uguali
            lane.append((a + 0.002 + (b - a - 0.004) * x, hp[0] * (hp[1] / hp[0]) ** x, lp[0] * (lp[1] / lp[0]) ** x))

    # --- scene ---

    def run(self) -> None:
        at = 0
        for i, s in enumerate(self.scenes):
            self.scene(s, at, self.scenes[i + 1] if i + 1 < len(self.scenes) else None)
            at += s.bars
        self.length = at

    def voices(self, s: Scene) -> list[tuple[int, int, int, int]]:
        """Chi canta, da dove, a che battuta della scena e per quanto. Le strofe di ciascuno vanno avanti, non ricominciano."""
        n, chorus = s.bars, is_chorus(s.name) or fold(s.name).startswith(("finale", "tutti", "all together"))  # it
        if s.voice is None:
            return []
        if s.voice in (0, 1):
            k = self.verse(int(s.voice), n, chorus=chorus, wanted=s.voice_at.get(int(s.voice)))
            return [] if k is None else [(int(s.voice), k, 0, n)]
        if s.voice == "insieme":
            one = self.verse(0, n, chorus=chorus, wanted=s.voice_at.get(0))
            if one is None:
                return []
            two = self.verse(1, n, chorus=chorus, wanted=s.voice_at.get(1), bed=self.maps[0].chroma(one, n, "vocals", "music"))
            return [(0, one, 0, n)] + ([] if two is None else [(1, two, 0, n)])
        turn = max(1, min(s.turn, n // 2))
        each = (n + turn) // (2 * turn) * turn
        first = [self.verse(w, each, chorus=chorus, wanted=s.voice_at.get(w)) for w in (0, 1)]
        out, used = [], [0, 0]
        for i, start in enumerate(range(0, n, turn)):
            who = i % 2
            if first[who] is None:
                continue
            out.append((who, first[who] + used[who], start, min(turn, n - start)))
            used[who] += turn
        return out

    def scene(self, s: Scene, at: int, then: Scene | None) -> None:
        n, maps = s.bars, self.maps
        base = s.base if s.base is None or maps[s.base].has("music") or maps[s.base].has("bass") else 1 - s.base
        lines = self.voices(s)
        sung = np.zeros((n * SLOTS, 12), np.float32)
        for who, k, start, size in lines:
            sung[start * SLOTS:(start + size) * SLOTS] += maps[who].chroma(k, size, "vocals")

        k = None
        if base is not None:
            m = maps[base]
            own = [x for x in lines if x[0] == base]
            if s.base_at is not None:
                k = s.base_at
            elif self.next_base and self.next_base[0] == base:
                k = self.next_base[1]
            elif len(lines) == 1 and own:
                k = own[0][1]               # la voce resta sulla sua musica
            else:
                k = self.bed(base, min(n, m.bars - max(0, -m.song.first)), sung if lines else None, strong=s.effect == "" and s.drums is not None, after=self.tail(at))
            k = max(m.song.first, min(k, m.song.last - min(n, PHRASE)))
        self.next_base = None

        told: dict[str, Any] = {"name": s.name, "bar": at, "bars": n, "base": None if base is None else (base, k), "voices": [(w, v) for w, v, *_ in lines[:2]]}
        build = s.effect == "salita"
        stop = n - BEAT if build and then else n        # un respiro di silenzio prima del colpo
        if base is not None and k is not None:
            self.lay(base, k, at, stop, s)
            if at and not self.rises_to(at) and not (s.hook and n <= 8) and s.effect != "salita":
                self.melt(base, at, min(8, n // 2 if s.hook else n), drums=s.drums == base)
        if s.drums is not None:
            d = s.drums if maps[s.drums].has("drums") else 1 - s.drums
            if maps[d].has("drums"):
                self.roll(d, at, n) if build else self.beat(d, base, k, at, n)
        for w, v, start, size in lines:
            second = s.voice == "insieme" and w == 1
            self.say(w, v, size, at + start, gain=LEVELS["second"] if second else 0.0, after=isinstance(s.voice, str) and s.voice == "alterna")
        if s.hook and base is not None and k is not None:
            told["hook"] = self.hook(1 - base, base, k, at, n, late=s.effect == "" and n > 8 and bool(lines), then=then)
        if build:
            self.rises.append((at, at + stop))
        if then is not None and then.effect in ("", "respiro") and then.drums is not None and (build or s.drums is None):
            self.hits.append(at + n)
        if s.effect == "respiro":
            self.wide.append((at, at + n))
        self.sections.append({"start": at, "end": at + n, "label": s.name})
        self.told.append(told)

    def tail(self, at: int) -> np.ndarray | None:
        """La melodia che si sta sentendo nelle ultime quattro battute."""
        for p in reversed(self.parts):
            if p.group == "music" and p.gain == 0 and p.at <= at - PHRASE and p.at + p.b - p.a >= at - 1:
                return self.maps[p.who].chroma(int(round(p.a + at - PHRASE - p.at)), PHRASE, "music")
        return None

    def rises_to(self, at: int) -> bool:
        """After a rise the new backing hits: nothing to dissolve."""
        return any(abs(b - at) <= BEAT for _, b in self.rises)

    def melt(self, base: int, at: int, n: int, *, drums: bool) -> None:
        """The backing that was playing goes on under the new one and fades away, instead of stopping dead: all of it but the bass, since two together turn to mud."""
        old = self.maps[1 - base]
        for g in ("music", "drums") if drums else ("music",):
            last = next((p for p in reversed(self.parts) if p.who == 1 - base and p.group == g and abs(p.at + p.b - p.a - at) < 0.02 and p.gain == 0), None)
            if not last:
                continue
            room = old.song.last - last.b
            back = max(0, int(np.ceil((n - room) / PHRASE))) * PHRASE      # the song ends too soon: its last phrases come round again
            start, size = (last.b - back, n) if last.b - back >= old.song.first else (last.b, min(n, room))
            if size >= 2:
                self.put(1 - base, g, start, size, at, fade_out=float(size))
                if g == "music":
                    self.shade(1 - base, g, at, at + size, (OPEN_HP, 500))

    def lay(self, who: int, k: int, at: int, n: float, s: Scene) -> None:
        m = self.maps[who]
        for g in ("bass", "music"):
            if g == "bass" and s.effect in ("apre", "respiro", "salita", "chiude"):
                continue                    # senza basso: quando torna, si sente
            if g == "bass" and n >= 8 and (spots := self.fill(who, k, int(n))):
                for x, j in enumerate(spots):
                    self.put(who, g, j, 1, at + x)
                continue
            left, start = n, 0.0
            size = min(n, m.song.last - k)
            while left > 0.01:              # il brano è finito: si riprende la stessa frase
                piece = min(left, size)
                self.put(who, g, k, piece, at + start, fade_out=2.0 if s.effect == "chiude" and left <= size else 0.0)
                left, start = left - piece, start + piece
        self.chords += [{**c, "start": c["start"] / m.song.bar, "end": c["end"] / m.song.bar} for c in slide(m.song.chords, m.song.bar, k, k + n, at)]
        if s.effect == "apre":
            self.shade(who, "music", at, at + n, (180, OPEN_HP), (420, 14000))
        elif s.effect == "respiro":
            self.shade(who, "music", at, at + n, (90, 90), (3200, 6500))
        elif s.effect == "salita":
            self.shade(who, "music", at, at + n, (60, 1400))
        elif s.effect == "chiude":
            self.shade(who, "music", at, at + n, (OPEN_HP, 220), (15000, 700))

    def fill(self, who: int, k: int, n: int) -> list[int] | None:
        """Le battute da cui prendere il basso, se nel tratto tace per tre o più di fila: lì suona quello di un'altra battuta con la stessa armonia."""
        m = self.maps[who]
        if k + n > m.song.last or not m.has("bass") or not m.has("music"):
            return None
        out, x, changed = [k + i for i in range(n)], 0, False
        empty = [m.loud("bass", k + i, 1) < 0.15 for i in range(n)]
        while x < n:
            size = next((i for i in range(n - x) if not empty[x + i]), n - x)
            if size >= 3:
                for i in range(x, x + size):
                    under = m.chroma(k + i, 1, "music")
                    tries = [(alike(under, m.chroma(j, 1, "music")), j) for j in range(m.song.first, m.song.last) if (j - k - i) % PHRASE == 0 and m.loud("bass", j, 1) > 0.4]
                    if tries and max(tries)[0] > 0.45:
                        out[i], changed = max(tries)[1], True
            x += max(1, size)
        return out if changed else None

    def beat(self, who: int, base: int | None, k: int | None, at: int, n: int) -> None:
        """La batteria: la sua, se è dello stesso brano della base; se no il tratto più pieno."""
        m = self.maps[who]
        if who == base and k is not None and k + n <= m.song.last and m.loud("drums", k, n) > 0.35 and not m.holes("drums", k, n):
            return self.put(who, "drums", k, n, at)
        size = min(8, n)
        found = max((s for s in m.starts() if s + size <= m.song.last), key=lambda s: m.loud("drums", s, size) + 0.2 * m.chorus(s, size) - 2 * m.holes("drums", s, size), default=max(0, m.song.first))
        for start in range(0, n, size):
            self.put(who, "drums", found, min(size, n - start), at + start)
        return None

    def roll(self, who: int, at: int, n: int) -> None:
        """La rullata: il colpo sul due, ripetuto sempre più fitto."""
        m = self.maps[who]
        found = max((s for s in m.starts() if s + 1 <= m.song.last), key=lambda s: m.loud("drums", s + BEAT, 0.12), default=0) + BEAT
        steps = [(0.0, 0.5, BEAT), (0.5, 0.75, BEAT / 2), (0.75, 1.0, BEAT / 4)]
        for a, b, step in steps:
            t = a * n
            while t < b * n - 1e-6 and t < n - BEAT - 1e-6:
                x = t / n
                self.put(who, "drums", found, step * 0.96, at + t, gain=-9 + 8 * x, fade_out=step * 0.3)
                t += step
        self.shade(who, "drums", at, at + n, (120, 500))

    def hook(self, who: int, base: int, k: int, at: int, n: int, *, late: bool, then: Scene | None) -> dict[str, Any] | None:
        """Il gancio dell'altro brano, dove somiglia alla base. Se poi la base passa a lui, l'ultima frase è già la sua: la melodia continua."""
        tries = [(got[0], got[1], x) for x in range(n // 2 if late else 0, max(1, n - PHRASE + 1), PHRASE)
                 if (got := self.riff(who, self.maps[base].chroma(k + x, PHRASE, "music")))]
        if not tries or max(tries)[0] < CLOSE:
            return None
        score, frase, start = max(tries)
        m = self.maps[who]
        for x in range(start, n, PHRASE):
            self.put(who, "music", frase, min(PHRASE, n - x), at + x, gain=LEVELS["hook"], fade_in=1.0 if x == start and (late or x) else 0.0, fade_out=0.0)
        self.shade(who, "music", at + start, at + n, (260, 160) if late else (200, 200))
        if then is not None and then.base == who and then.base_at is None and not isinstance(then.voice, int) and frase + PHRASE + then.bars <= m.song.last:
            self.next_base = (who, frase + PHRASE)
        return {"like": round(score, 2), "from": (who, frase), "to": (base, k + start), "bar": at + start}


# --- dalle parti alle tracce ---

def tracks(w: Weaver) -> list[dict[str, Any]]:
    out = []
    bar = w.maps[0].song.bar
    for who, m in enumerate(w.maps):
        for t in m.song.tracks:
            g = group(t["role"])
            mine = sorted((p for p in w.parts if p.who == who and p.group == g), key=lambda p: p.at)
            if not mine or not t["clips"]:
                continue
            whole = {**{k: v for k, v in t.items() if k not in ("clips", "automation")}, "name": f"{t['name']} · {short(m.song.name)}"[:120],
                     "guest": m.song.guest, "clips": [], "automation": {}}
            for i, p in enumerate(_joined(mine)):
                piece = window(m.song, t, p.a, p.b, p.at, fade_in=p.fade_in, fade_out=p.fade_out)
                for c in piece["clips"]:
                    c["gainDb"] = round(c["gainDb"] + p.gain, 2)
                whole["clips"] += piece["clips"]
                for key, points in piece["automation"].items():
                    whole["automation"].setdefault(key, []).extend(points)
            if whole["clips"]:
                whole["effects"] = [*t["effects"]]
                _dress(whole, w, who, g, bar)
                out.append(whole)
    order = {g: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda t: (order[group(t["role"])], t["guest"]))
    return out


def _joined(parts: list[Part]) -> list[Part]:
    """Due pezzi di fila anche nell'originale restano uno solo: nessun taglio da nascondere."""
    out: list[Part] = []
    for p in parts:
        last = out[-1] if out else None
        if last and abs(last.b - p.a) < 0.02 and abs(last.at + last.b - last.a - p.at) < 0.02 and last.gain == p.gain:
            last.b, last.fade_out = p.b, p.fade_out
        elif last and last.at + last.b - last.a > p.at + 1e-6 and p.group == "vocals":
            last.b = max(last.a, last.a + p.at - last.at)       # la stessa voce non si accavalla con sé stessa
            out.append(Part(**{k: getattr(p, k) for k in Part.__slots__}))
        else:
            out.append(Part(**{k: getattr(p, k) for k in Part.__slots__}))
    return [p for p in out if p.b - p.a > 0.01]


def _dress(t: dict[str, Any], w: Weaver, who: int, g: str, bar: float) -> None:
    lane = sorted(w.filters.get((who, g), []))
    for i, (mode, rest) in enumerate((("hp", OPEN_HP), ("lp", OPEN_LP))):
        points = [(x[0], x[1 + i]) for x in lane]
        if all(abs(v - rest) < 1 for _, v in points):
            continue
        full: list[tuple[float, float]] = [(0.0, rest)] if points[0][0] > 0.01 else []
        for (a, v), nxt in zip(points, [*points[1:], None]):
            if full and full[-1][1] == rest and a - full[-1][0] > 0.01:
                full.append((a - 0.004, rest))
            full.append((a, v))
            if nxt is None or nxt[0] - a > 0.5:         # finito il tratto si riapre
                full.append((a + 0.004, rest))
        fx = new_id("fx")
        t["effects"].append({"id": fx, "type": "filter", "enabled": True, "params": {"mode": mode, "freq": rest, "q": 0.8}})
        t["automation"][f"{fx}.freq"] = [{"time": round(a * bar, 6), "value": round(min(21000.0, max(16.0, v)), 2)} for a, v in full]
    if g != "vocals":
        return
    fx, room = new_id("fx"), new_id("fx")
    beats = w.maps[0].song.beats
    t["effects"].append({"id": fx, "type": "delay", "enabled": True, "params": {"timeMs": round(min(4000, bar / beats * 0.75 * 1000), 2), "feedback": 0.42, "mix": 0.0, "pingpong": 1}})
    points = [(0.0, 0.0)]
    for end in sorted(w.throws[who]):
        if end - 0.45 > points[-1][0]:
            points += [(end - 0.4, 0.0), (end - 0.05, 0.3), (end + 1.0, 0.3), (end + 1.4, 0.0)] if end - 0.4 > points[-1][0] else []
        else:                           # la frase dopo è già cominciata: niente eco sopra le parole
            points = [p for p in points if p[0] < end - 0.45]
    t["automation"][f"{fx}.mix"] = _clear([{"time": round(a * bar, 6), "value": v} for a, v in points], t["clips"])
    if w.wide:
        t["effects"].append({"id": room, "type": "reverb", "enabled": True, "params": {"space": "hall", "mix": 0.0, "decay": 3.2}})
        pts = [(0.0, 0.0)]
        for a, b in w.wide:
            pts += [(max(0.0, a - 0.01), 0.0), (a + 0.25, 0.28), (b, 0.28), (b + 0.5, 0.0)]
        t["automation"][f"{room}.mix"] = [{"time": round(a * bar, 6), "value": v} for a, v in pts]


def _clear(points: list[dict[str, float]], clips: list[dict[str, Any]]) -> list[dict[str, float]]:
    """L'eco si spegne quando la stessa voce ricomincia."""
    starts = sorted(c["start"] for c in clips)
    out: list[dict[str, float]] = []
    for p in points:
        if p["value"] and out and any(out[-1]["time"] < s <= p["time"] for s in starts) and out[-1]["value"]:
            s = next(s for s in starts if out[-1]["time"] < s <= p["time"])
            out.append({"time": round(max(out[-1]["time"], s - 0.02), 6), "value": out[-1]["value"]})
            out.append({"time": round(s, 6), "value": 0.0})
            continue
        if p["value"] == 0 and out and out[-1]["value"] == 0 and p["time"] <= out[-1]["time"]:
            continue
        out.append(p)
    return out


def level(maps: list[Map], g: str, who: int) -> float:
    """Quanti dB cambiare a un gruppo del secondo brano perché pesi come quello del primo."""
    if who == 0:
        return 0.0
    a, b = maps[0].lufs, maps[1].lufs
    if g in a and g in b:
        return min(6.0, max(-12.0, a[g] - b[g]))
    both = [a[x] - b[x] for x in a if x in b]
    return min(6.0, max(-12.0, sum(both) / len(both))) if both else 0.0


# --- salite e colpi ---

def sweeps(w: Weaver) -> np.ndarray | None:
    """L'unica traccia nuova: fruscio che sale prima di un ritorno, colpo basso quando arriva."""
    if not w.rises and not w.hits:
        return None
    bar = w.maps[0].song.bar
    size = int((w.length * bar + 0.5) * SAMPLE_RATE)
    out = np.zeros((size, 2), np.float32)
    rng = np.random.default_rng(8)

    def add(sound: np.ndarray, t: float) -> None:
        i = int(t * SAMPLE_RATE)
        n = min(len(sound), size - i)
        if n > 0:
            out[i:i + n] += sound[:n]
    for a, b in w.rises:
        add(_rise((b - a) * bar, rng), a * bar)
    for x in w.hits:
        add(_hit(rng), x * bar)
    return out


def _bands(n: int, rng: np.random.Generator, centre: np.ndarray, width: float) -> np.ndarray:
    """Rumore stereo che si muove in frequenza: `centre` in Hz, campione per campione."""
    from scipy.signal import butter, sosfilt

    noise = rng.standard_normal((n, 2)).astype(np.float32)
    marks = 250 * 2.0 ** np.arange(0, 6.1, 0.5)
    out = np.zeros((n, 2), np.float32)
    where = np.log2(centre / 250) * 2
    for i, f in enumerate(marks):
        near = np.clip(1 - np.abs(where - i) / width, 0, 1)
        if near.any():
            sos = butter(2, [f / 1.3, min(f * 1.3, 20000)], "band", fs=SAMPLE_RATE, output="sos")
            out += (sosfilt(sos, noise, axis=0) * near[:, None]).astype(np.float32)
    return out


def _rise(seconds: float, rng: np.random.Generator) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    x = np.arange(n) / max(1, n)
    y = _bands(n, rng, 300 * 2 ** (4.6 * x), 3.0) * (x ** 2.2)[:, None]
    y[-256:] *= np.linspace(1, 0, 256)[:, None]
    return (y * 0.16 / max(1e-6, float(np.abs(y).max()))).astype(np.float32)


def _hit(rng: np.random.Generator) -> np.ndarray:
    n = int(2.4 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    low = np.sin(2 * np.pi * (38 * t + 22 * 0.05 * (1 - np.exp(-t / 0.05)))) * np.exp(-t / 0.45)
    air = _bands(n, rng, 250 * 2 ** (5 * np.exp(-t / 0.5)), 3.0) * np.exp(-t / 0.6)[:, None]
    y = 0.3 * low[:, None] + 0.1 * air / max(1e-6, float(np.abs(air).max()))
    y[:64] *= np.linspace(0, 1, 64)[:, None]
    y[-2048:] *= np.linspace(1, 0, 2048)[:, None]
    return y.astype(np.float32)


def check(maps: list[Map]) -> None:
    for m in maps:
        if not ({"music", "bass"} & set(m.lufs)):
            raise RemixError(lang.t("“{name}” has to be separated into tracks first", name=short(m.song.name)))


def ideas(maps: list[Map], limit: int = 8) -> dict[str, Any]:
    """Ciò che si sente confrontando i due brani: coppie di frasi simili e strofe pronte da passarsi."""
    pairs, seen = [], []
    for score, i, j in twins(maps[0], maps[1]):
        if any(abs(i - a) < PHRASE and abs(j - b) < PHRASE for a, b in seen) or sum(i == a for a, _ in seen) > 1:
            continue
        seen.append((i, j))
        pairs.append({"like": round(score, 2), "first": i, "second": j})
        if len(pairs) == limit:
            break
    lines = []
    for m in maps:
        own = [{"bar": k, "sung": round(m.sung(k, PHRASE), 2), "clean": m.opens(k, 0.35, 0.3)[1] and m.closes(k + PHRASE, 0.6, 0.2)[1]}
               for k in m.starts() if k + PHRASE <= m.song.last and m.sung(k, PHRASE) > 0.3]
        lines.append(own)
    return {"pairs": pairs, "voices": lines}
