"""Tempi: secondi, «1:23», «bar 9» / «battuta 9», «9.3», nomi di sezione. Le battute partono da 1."""
from __future__ import annotations

import bisect
import re
from typing import Any

from plak.core.names import SECTION_WORDS, fold, section_kind  # noqa: F401  (`fold` si importa anche da qui)

from . import fmt
from .stdio import ToolError

_PLAYHEAD = ("playhead", "cursor", "here", "qui", "cursore")     # it
_START = ("start", "beginning", "inizio")     # it
_END = ("end", "fine")     # it
_SECONDS = r"(?:s|sec|secs|seconds?|secondi)"     # it
_BAR = r"(?:battut[ae]|batt\.?|bars?|b)"     # it
# Ciò che è già un tempo scritto in un altro modo, e non il testo di un segnaposto.
_TIMED = "|".join((rf"[\d.:,\s]+{_SECONDS}?", rf"{_BAR}\s*\d.*", *_START, *_END, *_PLAYHEAD))
_MARKER = re.compile(r"(?:(?:il|al|dal|the|at|from|to) )?(?:segnaposto|marker)\b[\s:]*(.*)")     # it
_RANGE = re.compile(rf"{_BAR}\s*(\d+)\s*(?:-|a|fino a|to|through|thru)\s*(?:{_BAR}\s*)?(\d+)")     # it


class Grid:
    """La griglia del progetto: downbeat analizzati se ci sono, altrimenti regolare da bpm."""

    def __init__(self, project: dict[str, Any]) -> None:
        self.project = project
        self.bpm = float(project.get("bpm") or 120)
        self.beats_per_bar = int((project.get("timeSignature") or [4, 4])[0])
        self.downbeats = list(project.get("downbeats") or [])

    @property
    def beat(self) -> float:
        return 60.0 / self.bpm

    @property
    def bar_length(self) -> float:
        if len(self.downbeats) > 1:
            gaps = sorted(b - a for a, b in zip(self.downbeats, self.downbeats[1:]))
            return gaps[len(gaps) // 2]
        return self.beats_per_bar * self.beat

    def bar_start(self, bar: int) -> float:
        """Inizio della battuta `bar` (da 1)."""
        index = bar - 1
        marks = self.downbeats or [0.0]
        if index < len(marks):
            return marks[max(0, index)]
        return marks[-1] + (index - len(marks) + 1) * self.bar_length

    def position(self, seconds: float) -> tuple[int, float]:
        """(battuta da 1, movimento da 1) del tempo dato."""
        marks = self.downbeats or [0.0]
        t = seconds + 0.02  # i tempi analizzati cadono un soffio prima o dopo il movimento
        if t >= marks[-1]:
            extra = int((t - marks[-1]) // self.bar_length)
            bar, start, length = len(marks) + extra, marks[-1] + extra * self.bar_length, self.bar_length
        else:
            index = max(0, bisect.bisect_right(marks, t) - 1)
            bar, start, length = index + 1, marks[index], marks[index + 1] - marks[index]
        beat = 1 + max(0.0, seconds - start) / (length / self.beats_per_bar)
        return bar, round(beat * 4) / 4

    def label(self, seconds: float) -> str:
        bar, beat = self.position(seconds)
        if beat >= self.beats_per_bar + 1:
            bar, beat = bar + 1, 1
        return str(bar) if beat == 1 else f"{bar}.{fmt.num(beat, 2)}"

    # --- lettura di quello che scrive Claude ---

    def sections(self, text: str) -> list[dict[str, Any]]:
        """Sezioni che corrispondono a «chorus», «ritornello», «strofa 2», …"""     # it
        match = re.fullmatch(r"(.+?)\s*(\d+)?", fold(text))
        if not match:
            return []
        word, nth = match.group(1), match.group(2)
        key = section_kind(word)
        found = [s for s in self.project.get("sections") or []
                 if section_kind(s["label"]) == key or fold(s["label"]) == fold(text)]
        if nth:
            exact = [s for s in found if fold(s["label"]) == fold(text)]
            found = exact or found[int(nth) - 1: int(nth)]
        return found

    def marker(self, value: str) -> dict[str, Any] | None:
        """Il segnaposto di cui si parla: «marker rima», «segnaposto 2», o solo il testo della sua nota."""     # it
        marks = self.project.get("markers") or []
        named = _MARKER.fullmatch(fold(value))
        wanted = (named.group(1) if named else fold(value)).strip("\"' ")
        texts = [fold(m.get("text") or "") for m in marks]
        found = [m for m, t in zip(marks, texts) if m["id"] == value or (wanted and t == wanted)]
        if not found and named and wanted.isdigit():
            found = marks[int(wanted) - 1: int(wanted)] if int(wanted) else []
        elif not found and wanted:
            found = [m for m, t in zip(marks, texts) if re.search(rf"\b{re.escape(wanted)}\b", t)]
        elif not found and named:
            found = marks
        if len(found) == 1:
            return found[0]
        if not found and not named:
            return None
        listed = ", ".join(f"{i}) {fmt.quote(m.get('text') or 'no text', 40)} {fmt.clock(m['start'])}" for i, m in enumerate(marks, 1)) or "none"
        raise ToolError(f"{'Several markers match' if found else 'No marker'} {fmt.quote(value)}. There are: {listed}. "
                        "Give its number: “marker 1”.")

    def time(self, value: str | float | int, playhead: float | None = None) -> float:
        if isinstance(value, (int, float)):
            return max(0.0, float(value))
        text = fold(value).replace(",", ".")
        if match := re.fullmatch(rf"(\d+(?:\.\d+)?)\s*{_SECONDS}?", text):
            return float(match.group(1))
        if match := re.fullmatch(r"(\d+):(\d{1,2}(\.\d+)?)", text):
            return int(match.group(1)) * 60 + float(match.group(2))
        if match := re.fullmatch(rf"{_BAR}\s*(\d+)(?:[.:](\d+(?:\.\d+)?))?", text):
            bar, beat = int(match.group(1)), float(match.group(2) or 1)
            if bar < 1:
                raise ToolError("Bars start at 1.")
            return self.bar_start(bar) + (beat - 1) * (self.bar_length / self.beats_per_bar)
        if text in _START:
            return 0.0
        if text in _END:
            return float(self.project.get("duration") or 0)
        if text in _PLAYHEAD:
            if playhead is None:
                raise ToolError("The playhead is not available: the dashboard is not open. Give a time.")
            return playhead
        if found := self.sections(text):
            return float(found[0]["start"])
        if mark := self.marker(str(value)):
            return float(mark["start"])
        names = ", ".join(fmt.clean(s["label"], 30) for s in self.project.get("sections") or []) or "none"
        raise ToolError(f"Time not understood: {fmt.quote(value)}. Use seconds (“12.5”), “1:23”, “bar 9” "
                        f"(or “bar 9.3” for its third beat), a section name (there are: {names}) or “marker …”.")

    def _loose(self, value: str) -> dict[str, Any] | None:
        """Un segnaposto, se il testo non è già un tempo scritto in un altro modo («9», «here»)."""
        return None if re.fullmatch(_TIMED, fold(value)) else self.marker(value)

    def span(self, start: str | float | None, end: str | float | None,
             playhead: float | None = None) -> tuple[float | None, float | None]:
        """Intervallo da «start»/«end». Un nome di sezione o «bars 9-16» in «start» bastano da soli."""
        a = b = None
        if start not in (None, ""):
            text = fold(str(start).replace("–", "-").replace("—", "-"))     # `fold` toglierebbe il trattino lungo, e «9–12» diventerebbe 912
            if match := _RANGE.fullmatch(text):
                a, b = self.bar_start(int(match.group(1))), self.bar_start(int(match.group(2)) + 1)
            elif found := self.sections(text):
                a, b = float(found[0]["start"]), float(found[0]["end"])
            elif isinstance(start, str) and (mark := self._loose(start)):
                a, b = float(mark["start"]), mark.get("end")
            else:
                a = self.time(start, playhead)
        if end not in (None, ""):
            found = self.sections(str(end))
            mark = None if found or not isinstance(end, str) else self._loose(end)
            b = float(found[-1]["end"]) if found else float(mark.get("end") or mark["start"]) if mark else self.time(end, playhead)
        if a is not None and b is not None and b <= a:
            raise ToolError(f"Empty range: {fmt.clock(a)} → {fmt.clock(b)}.")
        return a, b
