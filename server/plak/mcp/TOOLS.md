# Writing a tool

One Python file. Look at `list` first: copying and adapting the closest one (`read`, then `create` under another name) is the shortest way. Name in English, lowercase, with `_` between words (`level_vocals`). What the user reads (the first line of the docstring, history labels, names of new tracks) is in the user's language; what `run` returns is for you.

```python
"""Turns one track down where the vocals are singing."""
import numpy as np

PARAMETERS = {"track": ("keys", "the one to turn down"), "by": (3.0, "dB")}   # name: (default, explanation)
SR = 48_000

def run(o, track, by):                      # the same names as PARAMETERS
    vocals, under = o.track("vocals"), o.track(track)
    sound = o.audio(vocals["id"])           # [n, 2], 48 kHz
    step = SR // 10
    loud = np.array([np.sqrt(np.mean(sound[i:i + step] ** 2)) for i in range(0, len(sound), step)])
    singing = loud > 0.1 * loud.max()
    base, points, before = under["gainDb"], [], None
    for i, s in enumerate(singing):
        if s != before:
            t = i * 0.1
            points += [{"time": max(0.0, t - 0.05), "value": base if s else base - by}, {"time": t + 0.05, "value": base - by if s else base}]
            before = s
    o.apply([{"op": "automation.set", "trackId": under["id"], "param": "gainDb", "points": points}], f"{under['name']} lower under the vocals")
    return f"Turned down by {by:g} dB in {len(points) // 4} stretches, the first from bar {o.bar(singing.argmax() * 0.1)}."

def test(o):                                # on a fake song: here you check that it does its job
    text = run(o, "keys", 3.0)
    points = o.track("keys")["automation"]["gainDb"]
    assert min(p["value"] for p in points) == o.track("keys")["gainDb"] - 3, points
    assert "4 stretches" in text, text
```

## The bench (`o`)

- `o.project`: name, bpm, timeSignature, key, duration, beats, downbeats, chords, sections, tracks, master.
- `o.tracks("vocals", "drums")` the audible ones with those roles, without arguments all audible ones · `o.track("vocals")` a single one, by name, id or common word.
- `o.audio(id, start, end)` one track; `o.audio()` the mix; `dry=True` without effects and volume. Long songs: in 30 s pieces.
- `o.seconds("bar 9")` · `o.bar(12.5)` · `o.beats()` the time of every beat · `o.lyrics()` the sung lines, empty if the song has not been listened to.
- `o.level(track, start, end)` in dB · `o.phrase("cut a finger")` where it is said, {start, end} taken from the sound · `o.hear(start, end)` the words you can make out now, with times · `o.retune(audio, semitones, duration)` changes pitch and length.
- `o.curve(track, [(seconds, value)…], param="gainDb")` gives the operation for an automation over that stretch: the rest of the curve stays as it is. The value is the volume in dB, not a difference.
- `o.other("name")` another project, read only.
- `o.apply([operations], "label")` the same ones as `edit_project`, a single step in the history: give them all together (at most 60 calls).
- `o.new_track(name, audio, start, role)` · `o.new_audio(audio)` gives an assetId · `o.progress(0.5, "halfway")`.

## Rules

- Only numpy, scipy, the standard library and `import sounds` (computed instruments: `read_guide("sounds")`). No network, files or other programs. 120 seconds, 3 GB.
- `run` returns the text to read: numbers and bars, short. If it can't be done, `raise ValueError("why, and what to do")`.
- If it stops halfway the project goes back to how it was. `print` helps you understand errors.
- The song `test` gets: 120 bpm, A minor, 8 bars (16 s). Verse 1-4, Chorus 5-8, chords Am F C G. Tracks by role: vocals (sing from 0, 4, 8 and 12 s, 3 s each time, with Italian lyrics), drums (kick on 1 and 3, snare on 2 and 4), bass, keys (notes). Track and section names are in the user's language: ask by role.
- If `test` builds its own tracks (`o.new_track`, with computed sounds whose right answer you know), it starts instead from an empty song at 120 bpm.
- Build a tool when the work will be repeated or has to be computed. For a single edit the other tools are enough. If a feature everyone would need is missing, `suggest`.
- Older tools with `PARAMETRI`, `esegui`, `prova` and Italian method names still work.
