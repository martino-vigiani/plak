"""Programmini Python usa e getta: si provano su una copia, e se vanno bene si applicano."""
from __future__ import annotations

from typing import Any

import anyio.to_thread

from .app import tool
from .stdio import Context
from .studio import pending, studio
from .t_attrezzi import esito


@tool("run_code", destructive=True)
async def codice(ctx: Context, code: str, apply: bool = False, project: str = "") -> str:
    """Runs at once a small Python program you write, without saving it: count, measure, search the audio, make new sounds that fit the song (`sounds`: strings, organ, synth, pads, keys, drums, risers and impacts; how to use it in read_guide("sounds")), rebuild clips with a calculation. The most direct way when no tool does exactly what is needed.

    Runs on a COPY of the project and answers with the value of the last line; with apply=true it works on the real project (an error halfway puts it back as it was).
    Ready to use: `np`, `SR`, `sounds` and `o`: o.project, o.tracks("vocals"), o.track("vocals"), o.audio(track, start, end), o.level(track, start, end), o.bars() with chords, o.notes(track), o.lyrics(), o.phrase("cut a finger") → {start, end} to 1/100 s, o.hear(start, end) → the words understood there now, o.retune(audio, semitones, duration), o.seconds("bar 9"), o.beats(), o.other("Pablo"), o.apply([edit_project operations], "label"), o.curve(track, [(seconds, dB)…]) → volume operation, o.timeline("beat") → the song instant by instant (level, bands, hits, notes, chords, words of every track on the same steps: to compare and combine), o.replace(track, audio, start), o.new_track(name, audio, start), o.new_part(name, instrument, notes), o.trial() → a copy to compare several ways, o.variant(name), o.check(start, end), o.transcribe, o.separate, o.tool("solo_chops", …).
    Only numpy and scipy, 120 seconds. Return little: what it answers stays in the conversation. The full guide is `custom_tools` “read” with no name."""
    def begin() -> dict[str, Any]:
        studio.demone.ensure()
        pid = studio.project_id(project)
        studio.worked(pid)
        return studio.start_job("attrezzo.codice", {"codice": code, "applica": apply}, pid)

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(begin))["id"])
    return esito(job) if job["status"] in ("done", "error", "cancelled") else pending(job)
