"""L'intreccio: un remix a scene, dove i due brani si passano melodie e voci.

Ogni scena dice chi suona la base, chi la batteria, chi canta. Il resto lo decide l'ascolto (`phrases`): dove la voce respira per
passare la parola, quale strofa regge su quali accordi, quali pezzi dell'altro brano seguono gli accordi di questa base (`follow`).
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
from .follow import follow
from .phrases import GROUPS, PHRASE, SLOTS, Map, alike, group, lands, sits, twins

BEAT = 0.25
CLOSE = 0.45            # how well the other melody has to sit on these chords to be played
LEVELS = {"hook": 0.5, "drums": -4.0}       # against the same part of the song that leads the scene
LOUD = -14.0            # LUFS, at most: where songs are kept here
TUNE = 6.0              # LUFS under the voice: a melody is not left further down than this while they sing
ROOM = {"bass": 0.0, "drums": -1.0}      # LUFS against the voice, at most
PICKUP = 0.35           # bars before its own that a voice can start
LIFT = 12.0             # dB a verse can be raised by, before the separation is heard behind it
OVERLAP = 0.004         # bars: two pieces of a melody cross instead of leaving a hole
OPEN_LP, OPEN_HP = 21000.0, 20.0


@dataclass(slots=True)
class Scene:
    """`base`: 0 (primo brano), 1 (secondo) o None. `drums`: anche «insieme». `voice`: 0, 1, «alterna», «insieme» o None."""
    name: str
    bars: int = 16
    base: int | None = 0
    drums: int | str | None = 0
    voice: int | str | None = None
    hook: bool = True                   # the other song's melody too, fitted to the chords of this backing
    effect: str = ""                    # apre · respiro · salita · chiude
    turn: int = 4                       # battute a testa quando le voci si alternano
    base_at: int | None = None          # da che battuta del suo brano, se l'ha scelta qualcuno
    voice_at: dict[int, float] = field(default_factory=dict)        # exactly from there: a word, not a bar


EFFECTS = ("", "apre", "respiro", "salita", "chiude")
VOICES = (None, 0, 1, "alterna", "insieme")
# come si scrivono in inglese: la scaletta li accetta nelle due lingue
EFFECT_NAMES = {"apre": lang.mark("open##effect"), "respiro": lang.mark("breath##effect"), "salita": lang.mark("rise##effect"), "chiude": lang.mark("close##effect")}
ENGLISH_EFFECTS = {"open": "apre", "breath": "respiro", "breathe": "respiro", "rise": "salita", "build": "salita", "close": "chiude"}
ENGLISH_VOICES = {"alternate": "alterna", "together": "insieme", "both": "insieme"}


def read(rows: list[dict[str, Any]], maps: list[Map], bars_of) -> list[Scene]:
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
        drums = ENGLISH_VOICES.get(str(r.get("drums")), r.get("drums"))
        s = Scene(str(r.get("name") or lang.t("Scene {n}", n=i + 1))[:40], int(r.get("bars") or 8), song("base", r.get("base")), drums if drums == "insieme" else song("drums", drums),
                  voice if voice in ("alterna", "insieme") else song("voice", voice), r.get("hook") not in (False, 0, "false", "no"), ENGLISH_EFFECTS.get(effect, effect), int(r.get("turn") or 4))
        if not 1 <= s.bars <= 64 or s.effect not in EFFECTS:
            raise RemixError(lang.t("Scene {n}: 1 to 64 bars, effect one of {effects}", n=i + 1, effects=", ".join(lang.t(EFFECT_NAMES[e]) for e in EFFECTS if e)))
        if s.base is not None and r.get("baseAt") is not None:
            s.base_at = round(bars_of(s.base, float(r["baseAt"])))
        s.voice_at = {int(k) - 1: bars_of(int(k) - 1, float(t)) for k, t in (r.get("voiceAt") or {}).items() if str(k) in ("1", "2") and t is not None}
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
    # Whole verses, each voice first over the other's backing, both melodies all along; few changes of voice, and an end where everybody plays.
    # At a slow tempo a verse is 8 bars and not 16: what counts is how long it lasts.
    long = 8 if maps[0].song.bar > 2.6 else 16
    return [
        Scene("Intro", long // 2, base=1, drums=None, effect="apre"),
        Scene(lang.t("Verse##section"), long, base=1, drums=1, voice=v(0)),
        Scene(lang.t("Second verse##section"), long, base=0, drums=0, voice=v(1)),
        Scene(lang.t("Chorus##section"), long, base=1, drums=1, voice=v(0)),
        Scene(lang.t("Build##section"), 4, base=1, drums=0, voice=v(0), effect="salita"),       # who was singing goes on: nobody enters on an empty backing
        Scene(lang.t("Finale##section"), long, base=0, drums="insieme", voice=v(1)),
        Scene(lang.t("Finale##section"), long, base=1, drums="insieme", voice=v(0)),
        Scene(lang.t("Outro##scene"), 4, base=0, drums=None, effect="chiude"),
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
    shift: int = 0                      # semitones, on top of the ones of the whole song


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
        self.quiet = 0.0                                                               # until when somebody sings, so far
        self.singer: int | None = None                                                 # who sang last
        self.choir = False                                                             # the last answer is sung over the other's words

    # --- scelte ---

    def verse(self, who: int, n: int, *, chorus: bool, bed: np.ndarray | None = None) -> int | None:
        """La battuta da cui prendere `n` battute cantate."""
        m = self.maps[who]
        if not m.has("vocals"):
            return None
        done = max((p.b for p in self.parts if p.who == who and p.group == "vocals"), default=None)
        best, found = -1e9, None
        for k in m.starts():
            if k + n > m.song.last or (sung := m.sung(k, n)) < 0.25:
                continue
            score = (1.5 if n <= PHRASE else 1) * sung + 0.8 * m.whole(k, n) + 0.9 * m.fresh("vocals", k, n) + (0.8 if chorus else -0.6) * m.chorus(k, n) + 0.2 * m.loud("vocals", k, n)
            if bed is not None:
                score += 1.6 * sits(m.chroma(k, n, "vocals"), bed)
            if done is not None and abs(k - done) < 0.7:        # the same singer goes on with the song
                score += 0.4
            if score > best:
                best, found = score, k
        return found

    def bed(self, who: int, n: int, voice: np.ndarray | None, *, strong: bool, low: bool, after: np.ndarray | None) -> int:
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
            elif low:
                score -= 1.2 * m.holes("bass", k, n - 1)
            if voice is not None:
                score += 2.2 * sits(voice, m.chroma(k, n, "bass", "music"))
            if after is not None and k - PHRASE >= m.song.first:
                score += 1.2 * alike(after, m.chroma(k - PHRASE, PHRASE, "music"))
            if score > best:
                best, found = score, k
        return found

    # --- posa ---

    def put(self, who: int, g: str, a: float, n: float, at: float, **how: float) -> None:
        if not self.maps[who].has(g) or n <= 0:
            return
        self.parts.append(Part(who, g, a, a + n, at, **how))
        self.maps[who].spend(g, a, n)

    def room(self, at: float) -> float:
        """How many bars before `at` a voice can start: nobody is singing there, and the song has begun."""
        return min(at, max(0.1, min(PICKUP, at - self.quiet)))

    def say(self, who: int, k: int, n: float, at: float, *, exact: float | None = None, after: bool = True, lead: float = 0.0) -> tuple[float, float]:
        """`n` bars of a voice from `k`, on its own beats: cut at the starts and ends of its lines, or in a breath. `exact`: from that very word.
        `after`: somebody else sings next, so it does not run over; `lead`: and starts that much before its bar."""
        m, room = self.maps[who], self.room(at)
        last = next((p for p in reversed(self.parts) if p.who == who and p.group == "vocals"), None)
        if last and abs((last.at - last.a) - (at - k)) < 0.01 and at - last.at - last.b + last.a < 1.5:
            a = last.b                  # the same verse going on: no cut
        else:
            a = max(m.word(exact), k - room) if exact is not None else m.opens(k, max(room, 0.03), min(1.0, n / 4))[0]
        b, clean = m.closes(k + n - lead, min(1.2, n / 3), 0.0 if lead else 0.05 if after else 0.4)
        b = max(b, a + 0.5)
        self.put(who, "vocals", a, b - a, at + a - k, fade_in=0.0 if clean else 0.003 if m.words else 0.02, fade_out=0.03 if clean else 0.01 if m.words else 0.08)       # a fade eats the word it is on
        self.throws[who].append(at + b - k)
        self.quiet = max(self.quiet, at + b - k)
        return a, b

    def answer(self, who: int, k: int, n: int, at: int, lead: tuple[int, int, float], exact: float | None = None) -> list[tuple[float, float]]:
        """The lines of `who` that fall where the other one rests: two people talking at once are not understood. `lead`: (who, its bar, where it ends).
        `exact`: from that word, which is sung whatever happens: some phrases later if it has room there, or on top of the other."""
        m, busy = self.maps[who], [(a - lead[1], b - lead[1]) for a, b in self.maps[lead[0]].words if a < lead[2]]
        if exact is not None:
            lines = [(max(a, m.word(exact)), b) for a, b in m.lines if b > exact + 0.05 and a < k + n]

            def rests(x: int) -> list[tuple[float, float]]:
                return [(a, b) for a, b in lines if b <= k + n - x and sum(max(0.0, min(b - k + x, d) - max(a - k + x, c)) for c, d in busy) < 0.15 * (b - a) + 0.02]
            late = next((x for x in range(0, n, PHRASE) if rests(x)[:1] == lines[:1]), None)
            self.choir = late is None
            out, late = (rests(late), late) if late is not None else ([(a, b if b <= k + n else max(a + 0.1, m.closes(k + n, 2, 0.05)[0])) for a, b in lines], 0)
            for a, b in out:
                self.put(who, "vocals", a - 0.01, b - a + 0.03, at + late + a - k - 0.01, fade_in=0.01, fade_out=0.03)
                self.quiet = max(self.quiet, at + late + b - k)
            return out

        def free(k: int) -> list[tuple[float, float]]:
            return [(a, b) for a, b in m.lines if a >= k and b <= k + n and sum(max(0.0, min(b - k, d) - max(a - k, c)) for c, d in busy) < 0.15 * (b - a) + 0.02]
        k = max([k, *m.starts()], key=lambda x: (sum(b - a for a, b in free(x)) > 0 and x == k, sum(b - a for a, b in free(x))))     # another verse only if this one has none
        for a, b in free(k):
            self.put(who, "vocals", a - 0.01, b - a + 0.03, at + a - k - 0.01, fade_in=0.01, fade_out=0.03)
        return free(k)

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
        self.ride()

    def lead(self, who: int, exact: float | None) -> float:
        """How many bars before its own bar that word starts, if it is a pick-up."""
        return 0.0 if exact is None else max(0.0, float(np.floor(exact + PICKUP)) - self.maps[who].word(exact))

    def voices(self, s: Scene, at: float = 0) -> list[tuple[int, int, int, int]]:
        """Chi canta, da dove, a che battuta della scena e per quanto. Le strofe di ciascuno vanno avanti, non ricominciano."""
        n, chorus = s.bars, is_chorus(s.name) or fold(s.name).startswith(("finale", "tutti", "all together"))  # it
        if s.voice is None:
            return []
        def bar(who: int, size: int, bed: np.ndarray | None = None, start: int = 0) -> int | None:
            if (exact := s.voice_at.get(who)) is not None:
                k = int(np.floor(exact + PICKUP))          # a pick-up belongs to the bar it leads to
                return k - (k - exact - self.room(at + start) > 0.08 / self.maps[who].song.bar)         # with no room before the scene, it is sung inside it
            return self.verse(who, size, chorus=chorus, bed=bed)
        if s.voice in (0, 1):
            k = bar(int(s.voice), n)
            return [] if k is None else [(int(s.voice), k, 0, n)]
        if s.voice == "insieme":
            one = bar(0, n)
            two = None if one is None else bar(1, n, self.maps[0].chroma(one, n, "vocals", "music"))
            return [(w, k, 0, n) for w, k in enumerate((one, two)) if k is not None]
        turn = max(1, min(s.turn, n // 2))
        each = (n + turn) // (2 * turn) * turn
        first = [bar(w, each, start=w * turn) for w in (0, 1)]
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
        lines = self.voices(s, at)
        sung = np.zeros((n * SLOTS, 12), np.float32)
        for who, k, start, size in lines:
            sung[start * SLOTS:(start + size) * SLOTS] += maps[who].chroma(k, size, "vocals")

        k = None
        if base is not None:
            m = maps[base]
            own = [x for x in lines if x[0] == base]
            if s.base_at is not None:
                k = s.base_at
            elif len(lines) == 1 and own:
                k = own[0][1]               # la voce resta sulla sua musica
            else:
                k = self.bed(base, min(n, m.bars - max(0, -m.song.first)), sung if lines else None, strong=s.effect == "" and s.drums is not None, low=s.effect == "salita",
                             after=self.tail(at))
            k = max(m.song.first, min(k, m.song.last - min(n, PHRASE)))

        told: dict[str, Any] = {"name": s.name, "bar": at, "bars": n, "base": None if base is None else (base, k), "voices": []}
        build = s.effect == "salita"
        stop = n - BEAT if build and then else n        # un respiro di silenzio prima del colpo
        if base is not None and k is not None:
            enters = at > 0 and any(x[0] != self.singer for x in lines[:1])      # when a voice comes in, the bass stays
            bass = n if enters or not s.effect else n - 1 if build else 0        # a build loses it for its last bar only
            self.lay(base, k, at, stop, s, bass=bass)
            if s.hook:
                told["hook"] = self.along(1 - base, base, at, n)        # before a hit it hangs alone for a beat
            if bass and not maps[base].has("bass") and maps[1 - base].has("bass"):
                told["bass"] = self.lend(1 - base, base, at, stop)
            melts = at and not self.rises_to(at) and s.effect != "salita"
            if melts and not told.get("hook"):
                told["fades"] = self.melt(base, at, min(8, n), "music")
        if s.drums is not None:
            d = 0 if s.drums == "insieme" else int(s.drums)
            d = base if s.drums == "insieme" and base is not None and maps[base].has("drums") else d if maps[d].has("drums") else 1 - d
            if maps[d].has("drums"):
                self.roll(d, at, n) if build else self.beat(d, base, k, at, n)
                laid = len(self.parts)
                if s.drums == "insieme" and not build:
                    if maps[1 - d].has("drums"):
                        self.beat(1 - d, None, None, at, n, gain=LEVELS["drums"])
                    if self.landing(laid, at, n):
                        self.shade(1 - d, "drums", at, at + n, (300, 300))      # one kick at a time
                    else:
                        told["alone"] = d
                elif d == base and k is not None and melts:
                    self.melt(base, at, min(8, n), "drums")
                    self.landing(laid, at, n)
        for i, (w, v, start, size) in enumerate(lines):
            if s.voice == "insieme" and i and (maps[w].lines or w not in s.voice_at):
                told["voices"] += [(w, a, b) for a, b in self.answer(w, v, size, at, (lines[0][0], lines[0][1], told["voices"][0][2]), s.voice_at.get(w))]
                if self.choir and w in s.voice_at:
                    told["choir"] = True
                continue
            first = all(x[0] != w for x in lines[:i])
            if s.voice == "alterna" and i + 1 < len(lines):
                near, word = lines[i + 1][0], s.voice_at.get(lines[i + 1][0]) if i == 0 else None
            else:
                near = then.voice if then is not None and then.voice in (0, 1) else 0
                word = then.voice_at.get(near) if then is not None and then.voice is not None else None
            told["voices"].append((w, *self.say(w, v, size, at + start, exact=s.voice_at.get(w) if first else None, lead=self.lead(near, word),
                                                after=s.voice == "alterna" or then is not None and then.voice not in (None, s.voice))))
        self.singer = lines[-1][0] if lines else self.singer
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
            if p.group == "music" and p.at <= at - PHRASE and p.at + p.b - p.a >= at - 1:
                return self.maps[p.who].chroma(int(round(p.a + at - PHRASE - p.at)), PHRASE, "music")
        return None

    def rises_to(self, at: int) -> bool:
        """After a rise the new backing hits: nothing to dissolve."""
        return any(abs(b - at) <= BEAT for _, b in self.rises)

    def playing(self, who: int, at: float, n: float) -> np.ndarray:
        """The notes of that song's melody as it was laid from bar `at`: (slots, 12)."""
        out = np.zeros((int(np.ceil(n)) * SLOTS, 12), np.float32)
        for p in self.parts:
            i, j = (int(round((x - at) * SLOTS)) for x in (max(p.at, at), min(p.at + p.b - p.a, at + n)))
            if p.who == who and p.group == "music" and j > i:
                out[i:j] = self.maps[who].chroma(p.a + max(0.0, at - p.at), int(np.ceil((j - i) / SLOTS)), "music")[:j - i]
        return out

    def along(self, who: int, base: int, at: int, n: float) -> dict[str, Any] | None:
        """The melody of `who` under the whole scene, made of the pieces that follow the chords of the backing, as loud as it is there."""
        m, own = self.maps[who], self.maps[base]
        runs, fit = follow(self.playing(base, at, n), m)
        if not runs or fit < CLOSE:
            return None
        usual = self.loudness(base, at, at + n, "music")
        for r in runs:
            here = max(usual - 4, self.loudness(base, at + r.at, at + r.at + r.n, "music"))
            size = min(r.n, n - r.at)
            gain = here + LEVELS["hook"] - m.lufs_at("music", r.a, size) - level(self.maps, "music", who)
            last = r is runs[-1]
            self.put(who, "music", r.a, size + (0 if last else OVERLAP), at + r.at, gain=round(min(10.0, max(-10.0, gain)), 1), fade_out=0.0 if last else OVERLAP, shift=r.shift)
        return {"fit": round(fit, 2), "song": who, "pieces": len(runs), "moved": sorted({r.shift for r in runs if r.shift})}

    def lend(self, who: int, base: int, at: int, n: float) -> int | None:
        """The backing's song has no bass: the other one's, from the pieces that follow its chords. Who plays it, or None if nothing does."""
        runs, fit = follow(self.playing(base, at, n), self.maps[who], "bass")
        if fit < CLOSE:
            return None
        for r in runs:
            self.put(who, "bass", r.a, min(r.n, n - r.at), at + r.at, shift=r.shift)
        return who

    def landing(self, laid: int, at: float, n: float) -> bool:
        """Whether the drums laid from the part `laid` on land with the ones that were there. If they don't, or there are none, they are taken away again."""
        def hits(parts: list[Part]) -> np.ndarray:
            rows = [np.zeros((0, 2))]
            for p in parts:
                h = self.maps[p.who].hits
                h = h[(h[:, 0] >= p.a) & (h[:, 0] < p.b)]
                rows.append(np.c_[h[:, 0] - p.a + p.at, h[:, 1]])
            return np.concatenate(rows)
        new, song = self.parts[laid:], self.maps[0].song
        if not new or not lands(hits([p for p in self.parts[:laid] if p.group == "drums" and p.at < at + n and p.at + p.b - p.a > at]), hits(new), song.bar, song.beats):
            del self.parts[laid:]
            return False
        return True

    def loudness(self, who: int | None, a: float, b: float, *groups: str) -> float:
        """About how loud what was laid from bar `a` to `b` is, in LUFS. `who` None: both songs."""
        total = 0.0
        for p in self.parts:
            x, y = max(a, p.at), min(b, p.at + p.b - p.a)
            if y > x and p.group in groups and who in (None, p.who):
                total += (y - x) / (b - a) * 10 ** ((self.maps[p.who].lufs_at(p.group, p.a + x - p.at, y - x) + level(self.maps, p.group, p.who) + p.gain) / 10)
        return 10 * float(np.log10(total + 1e-8))

    def ride(self) -> None:
        """Each verse as far in front of what plays under it as the two singers are in their own songs, and never below its usual level."""
        front = [d for m in self.maps if (d := m.front()) is not None]
        goal = min(4.0, max(1.5, sum(front) / len(front))) if front else 1.5
        for p in self.parts:
            if p.group != "vocals":
                continue
            under = self.loudness(None, p.at, p.at + p.b - p.a, "drums", "bass", "music")
            now = self.maps[p.who].lufs_at("vocals", p.a, p.b - p.a) + level(self.maps, "vocals", p.who)
            usual = next(m.lufs["vocals"] for m in self.maps if m.has("vocals"))
            want = max(-3.0, max(usual, under + goal) - now)
            p.gain = round(p.gain + min(LIFT, want), 1)
            if want > LIFT:         # sung too softly to be raised that much: what plays under it makes room, both melodies alike
                for q in self.parts:
                    if q.group in ("bass", "music", "drums") and p.at - 0.5 <= q.at < p.at + p.b - p.a - 0.5:
                        q.gain = round(q.gain - min(4.0, want - LIFT), 1)

    def master(self) -> float:
        """The volume that leaves the song at `LOUD`, or where the louder of the two was: the limiter has only peaks to catch."""
        usual = max(10 * np.log10(sum(10 ** (x / 10) for x in m.lufs.values())) for m in self.maps)
        return round(min(0.0, min(float(usual), LOUD) - self.loudness(None, 0, self.length, *GROUPS)), 1)

    def melt(self, base: int, at: int, n: int, g: str) -> float:
        """The backing that was playing goes on under the new one and fades away, instead of stopping dead: its melody or its drums, not the bass, since two together
        turn to mud. For how many bars."""
        old = self.maps[1 - base]
        last = next((p for p in reversed(self.parts) if p.who == 1 - base and p.group == g and abs(p.at + p.b - p.a - at) < 0.02 and not p.shift), None)
        if not last:
            return 0
        room = old.song.last - last.b
        back = max(0, int(np.ceil((n - room) / PHRASE))) * PHRASE      # the song ends too soon: its last phrases come round again
        start, size = (last.b - back, n) if last.b - back >= old.song.first else (last.b, min(n, room))
        if size < 2:
            return 0
        self.put(1 - base, g, start, size, at, gain=last.gain, fade_out=float(size))
        if g == "music":
            self.shade(1 - base, g, at, at + size, (OPEN_HP, 500))
        return size

    def lay(self, who: int, k: int, at: int, n: float, s: Scene, *, bass: int) -> None:
        m = self.maps[who]
        low = m.lufs_at("music", k, n) + level(self.maps, "music", who) if s.voice is not None and m.has("music") else 0.0
        lift = min(6.0, max(0.0, next((x.lufs["vocals"] for x in self.maps if x.has("vocals")), 0.0) - TUNE - low)) if low else 0.0
        for g in ("bass", "music"):
            if g == "bass" and bass < 1:
                continue                    # senza basso: quando torna, si sente
            if g == "bass" and bass == n >= (8 if s.voice is None else 4) and (spots := self.fill(who, k, int(n))):
                for x, j in enumerate(spots):
                    self.put(who, g, j, 1, at + x)
                continue
            left, start = min(n, bass) if g == "bass" else n, 0.0
            size = min(n, m.song.last - k)
            while left > 0.01:              # il brano è finito: si riprende la stessa frase
                piece = min(left, size)
                self.put(who, g, k, piece, at + start, gain=round(lift, 1) if g == "music" else 0.0, fade_out=2.0 if s.effect == "chiude" and left <= size else 0.0)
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

    def beat(self, who: int, base: int | None, k: int | None, at: int, n: int, gain: float = 0.0) -> None:
        """La batteria: la sua, se è dello stesso brano della base; se no il tratto più pieno."""
        m = self.maps[who]
        if who == base and k is not None and k + n <= m.song.last and m.loud("drums", k, n) > 0.35 and not m.holes("drums", k, n):
            return self.put(who, "drums", k, n, at, gain=gain)
        size = min(8, n)
        found = max((s for s in m.starts() if s + size <= m.song.last), key=lambda s: m.loud("drums", s, size) + 0.2 * m.chorus(s, size) - 2 * m.holes("drums", s, size), default=max(0, m.song.first))
        for start in range(0, n, size):
            self.put(who, "drums", found, min(size, n - start), at + start, gain=gain)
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
                    c["gainDb"], c["transpose"] = round(c["gainDb"] + p.gain, 2), c.get("transpose", 0) + p.shift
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
        if last and abs(last.b - p.a) < 0.02 and abs(last.at + last.b - last.a - p.at) < 0.02 and (last.gain, last.shift) == (p.gain, p.shift):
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
    """How many dB to change a group of a song by, so that both weigh the same against the voice: as halfway between the two songs,
    with an 808 that does not stand over the singer. With a song that has no voice, the second as loud as the first."""
    own = maps[who].lufs
    if g not in own:
        return 0.0
    if all(m.has("vocals") for m in maps):
        both = [m.lufs[g] - m.lufs["vocals"] for m in maps if m.has(g)]
        goal = maps[0].lufs["vocals"] + min(sum(both) / len(both), ROOM.get(g, 0.0))
    elif who == 0:
        return 0.0
    else:
        shared = [maps[0].lufs[x] - own[x] for x in maps[0].lufs if x in own]
        goal = maps[0].lufs[g] if maps[0].has(g) else own[g] + (sum(shared) / len(shared) if shared else 0.0)
    return min(6.0, max(-12.0, goal - own[g]))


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
