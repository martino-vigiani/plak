# Writing a tool

One Python file. Look at `list` first: copying and adapting the closest one (`read`, then `create` under another name) is the shortest way. Name in English, lowercase, with `_` between words. The user also runs it alone from the Tools window, with a form made from `PARAMETERS`: the first line of the docstring, explanations, labels, track names and what `run` returns are in their language, short and plain.

```python
"""Turns one track down where the vocals are singing."""
import numpy as np

PARAMETERS = {                              # name: (default, short label, what it accepts)
    "track": ("keys", "track to turn down", "track"),
    "by": (3.0, "how many dB", [0.5, 12]),
}
SR = 48_000

def run(o, track, by):                      # the same names as PARAMETERS
    vocals, under = o.track("vocals"), o.track(track)
    sound, step = o.audio(vocals["id"]), SR // 10          # [n, 2], 48 kHz
    loud = np.array([np.sqrt(np.mean(sound[i:i + step] ** 2)) for i in range(0, len(sound), step)])
    singing = np.r_[False, loud > 0.1 * loud.max(), False]
    edges = np.flatnonzero(np.diff(singing.astype(int))).reshape(-1, 2) * 0.1
    base = under["gainDb"]
    points = [p for a, b in edges for p in ((max(0.0, a - 0.05), base), (a + 0.05, base - by), (b - 0.05, base - by), (b + 0.05, base))]
    o.apply([o.curve(under["id"], points)], f"{under['name']} lower under the vocals")
    return f"Turned down by {by:g} dB in {len(edges)} stretches, the first from bar {o.bar(edges[0][0])}."

def test(o):                                # on a fake song: here you check that it does its job
    text = run(o, "keys", 3.0)
    points = o.track("keys")["automation"]["gainDb"]
    assert min(p["value"] for p in points) == o.track("keys")["gainDb"] - 3, points
    assert "4 stretches" in text, text
```

What it accepts (optional): `[from, to]`, a list of choices, or, with a text as default, `"track"`, `"tracks"` (comma separated), `"moment"`, `"stretch"` (→ `o.span`), `"song"`.

## The bench (`o`), times in seconds

- `o.project`: name, bpm, timeSignature, key, duration, sections, tracks, master… · `o.tracks("vocals", "drums")` the audible ones · `o.track("vocals")` by name, id or common word · `o.other("name")` another project, read only.
- `o.seconds("bar 9")` · `o.span("bars 9-12")` → start, end · `o.bar(12.5)` · `o.beats()` · `o.bars()` [{n, start, end, beats, chord, chords: [{name, start, end, root, bass, tones}], section}].
- `o.audio(id, start, end)`, `o.audio()` the mix, `dry=True` without effects and volume; long songs in 30 s pieces · `o.level(…)` dB · `o.retune(audio, semitones, duration)`.
- `T = o.timeline("beat")` the song instant by instant, everything on the same steps, to compare and combine: `T["start"]`, `bar`, `beat`, `section`, `chord`, `words`, and for `T["mix"]` and every `T["tracks"][name]` the arrays `level`, `peak`, `sub`, `low`, `mid`, `high`, `air` (dB), `width`, `onset`, `onset_at`, `pitch` (MIDI), `sure`, `chroma` [steps, 12]. Steps: “1/4 beat”, “bar”, “2 bars”, “section” or seconds; also start, end, tracks. Where two tracks cover each other: `(bass["low"] > -30) & (kick["low"] > -30)`.
- `o.lyrics()` · `o.phrase("words")` {start, end} · `o.hear(start, end)` the words you can make out now.
- Notes, [{pitch, start, end, velocity}]: `o.notes(track)` · `o.instruments("warm strings")` · `o.play(instrument, notes)` → sound · `o.new_part(name, instrument, notes)` a track.
- Models, slow: `o.transcribe(track, start, end)` → notes · `o.separate(audio)` → {vocals, drums, bass…} · `o.analyze(audio)` → bpm, key, chords… · `o.check(start, end)` → {metrics, findings, faults}.
- Changes: `o.apply([operations], "label")` as in `edit_project`, one step for all (60 calls at most) · `o.curve(track, [(seconds, dB)…])` a volume automation, the rest stays · `o.replace(track, audio, start)` new sound in place of the old, joins included · `o.new_track(name, audio, start, role)` · `o.new_audio(audio)` → assetId · `o.mark(time, "text")`.
- `with o.trial() as t:` a copy that disappears: try several ways, measure, keep the best · `o.variant("name")` a bench on a new variant that stays · `o.tool("solo_chops", start="bar 5")` another tool.
- `o.progress(0.5, "halfway")`: the user sees it.

## Rules

- Only numpy, scipy, the standard library and `import sounds` (`read_guide("sounds")`). No network, files or programs. 120 seconds and 3 GB; `SECONDS = 300` at the top for more, 600 at most.
- If it can't be done, `raise ValueError("why, and what to do")`: the project goes back to how it was.
- `test` gets: 120 bpm, A minor, 8 bars (16 s). Verse 1-4, Chorus 5-8, chords Am F C G. Roles: vocals (from 0, 4, 8, 12 s, 3 s each, Italian lyrics), drums (kick on 1 and 3, snare on 2 and 4), bass, keys (notes). If it makes its own tracks, whose right answer you know, it starts from an empty song.
- A fault is corrected with “edit” (`params` = {exact text: new text}), not by sending the whole code again. `project` in “create” or “edit” also tries it on a copy of the real song; “try” with other `params` for the awkward cases. “list” with `name` tells how the last failure went.
- Build a tool when the work will be repeated or has to be computed. If a feature everyone would need is missing, `suggest`.
- Older tools with Italian names still work.
