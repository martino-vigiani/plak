"""La batteria: griglie del genere, varianti ogni 4 battute, fill ogni 8, note fantasma, velocity e microtiming."""
from __future__ import annotations

import random

from .notation import drum_pitch
from .patterns_genres import Genre, Hit

_VEL = {"x": 0.8, "X": 0.98, "o": 0.6, "g": 0.3}
_ACCENTED = ("hat", "shaker", "ride", "tamb")
PERCUSSION = ("shaker", "conga", "tamb", "timbale")
_LENGTH = {"openhat": 0.5, "ride": 1.0, "crash": 4.0}


class Kit:
    """Le scelte di un brano: quale variante di ogni pezzo. Poi `bar` scrive una battuta alla volta."""

    def __init__(self, genre: Genre, rng: random.Random):
        self.genre = genre
        self.rng = rng
        self.main = {piece: rng.choice(options) for piece, options in genre.drums.items()}
        self.extra = {piece: rng.choice(options) for piece, options in genre.b_drums.items()}
        self.fills = list(genre.fills)
        rng.shuffle(self.fills)
        self.variations = rng.sample(range(4), 4)
        self.used_fills = 0

    @staticmethod
    def _row(grid: str, bar: int) -> list[str]:
        segments = [s for s in grid.split("|") if s]
        return list(segments[bar % len(segments)])

    def _groove(self, section: str, bar: int, full: bool) -> dict[str, list[str]]:
        genre = self.genre
        rows = {p: self._row(g, bar) for p, g in self.main.items()}
        for piece, grid in self.extra.items():
            perc = piece in PERCUSSION and "perc" in genre.instruments
            if section == "B" or (full and section == "A") or (perc and section != "intro") \
                    or (section in ("intro", "break") and piece in genre.intro):
                if piece == "ride" and section == "B":
                    rows.pop("hat", None)
                rows[piece] = self._row(grid, bar)
        if section in ("intro", "break"):
            rows = {p: r for p, r in rows.items() if p in genre.intro and not (section == "break" and p == "kick")}
        return rows

    def bar(self, section: str, number: int, size: int, start_bar: int, full: bool) -> list[tuple[str, Hit]]:
        """Battuta `number` (da 0) di una sezione lunga `size`. Torna (pezzo, colpo)."""
        genre, rng = self.genre, self.rng
        if not self.main:
            return []
        rows = self._groove(section, number, full)
        fill_bar = size >= 2 and (number % 8 == 7 or number == size - 1) and section in ("A", "B")
        if section == "finale" and number == size - 1:
            rows = {"kick": list("X..............."), "crash": list("X...............")}
        elif section == "break" and number == size - 1 and ("snare" in genre.drums or "clap" in genre.drums):
            piece = "snare" if "snare" in genre.drums else "clap"
            rows = {p: r for p, r in rows.items() if p in ("hat", "shaker", "ride")}
            rows[piece] = list("x...x...x.x.xxxx")
        elif fill_bar and self.fills:
            fill = self.fills[self.used_fills % len(self.fills)]
            self.used_fills += 1
            for piece, tail in fill.items():
                row = rows.setdefault(piece, ["."] * 16)
                row[16 - len(tail):] = tail
        elif number % 4 == 3 and section not in ("intro", "break"):
            self._vary(rows, self.variations[(number // 4) % 4])
        if section not in ("intro", "break") and "snare" in rows:
            steps, chance = genre.ghosts
            for step in steps:
                if rows["snare"][step] == "." and rows["snare"][(step + 1) % 16] not in "xX" and rng.random() < chance:
                    rows["snare"][step] = "g"
        if genre.crash and number == 0 and start_bar > 0 and section != "break":
            rows.setdefault("crash", ["."] * 16)[0] = "x"
        if "openhat" in rows and "hat" in rows:  # lo stesso charleston: aperto o chiuso, non insieme
            rows["hat"] = ["." if o not in ".g" else h for h, o in zip(rows["hat"], rows["openhat"])]
        out: list[tuple[str, Hit]] = []
        for piece, row in rows.items():
            for step, ch in enumerate(row):
                if ch == "?":
                    ch = "o" if rng.random() < 0.45 else "."
                if ch in _VEL:
                    out.append((piece, self._hit(piece, start_bar + number, step, _VEL[ch], 0.25)))
                elif ch.isdigit():
                    n = int(ch)
                    for k in range(n):
                        out.append((piece, self._hit(piece, start_bar + number, step, 0.52 + 0.3 * k / n, 0.25 / n,
                                                     offset=k * 0.25 / n)))
        return out

    def _vary(self, rows: dict[str, list[str]], which: int) -> None:
        """La piccola variazione di fine frase: sempre qualcosa di udibile."""
        kick, timekeeper = rows.get("kick"), "hat" if "hat" in rows else "ride" if "ride" in rows else None
        if which == 0 and kick:
            step = next((s for s in (14, 11, 10, 7, 15) if kick[s] == "."), None)
            if step is not None:
                kick[step] = "o"
                return
        if which == 1 and timekeeper:
            rows.setdefault("openhat", ["."] * 16)[14] = "o"
            return
        if which == 2 and timekeeper:
            rows[timekeeper][12:] = ["."] * 4
            if "snare" in rows:
                rows["snare"][15] = "g"
            return
        for piece in ("snare", "clap", "rim"):
            if piece in rows:
                rows[piece][15] = "o"
                return
        if timekeeper:
            rows[timekeeper][14:] = ["4", "."]

    def _hit(self, piece: str, bar: int, step: int, velocity: float, dur: float, offset: float = 0.0) -> Hit:
        genre, rng = self.genre, self.rng
        if piece in _ACCENTED:
            velocity *= genre.hat_accent[step % 4]
        velocity *= 1 + max(-2.0, min(2.0, rng.gauss(0, 1))) * 0.06
        key = piece if piece in genre.timing else "hat" if piece in _ACCENTED else None
        shift, spread = genre.timing.get(key, (0.0, 1.0))
        ms = shift + max(-2.0, min(2.0, rng.gauss(0, 1))) * spread
        return Hit(4 * bar + step / 4 + offset, _LENGTH.get(piece, dur), drum_pitch(piece),
                   round(min(1.0, max(0.08, velocity)), 3), ms=ms)
