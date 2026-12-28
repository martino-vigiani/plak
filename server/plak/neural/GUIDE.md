# Neural generation: how to ask for it

`generate_audio` (job `generate.neural`). The model (ACE-Step 1.5 XL turbo) runs on the Mac, free. It makes **finished audio, not notes**: for a part to adjust note by note use `write_part` or `add_accompaniment`; to move a melody cleanly to another instrument use `convert_track`.

The model is optional and big: it never downloads by itself. If it is missing the tool generates nothing and tells you how to offer it; the user starts the download from “Disk space”.

## Which mode

| `mode` | When | What it listens to | What happens in the project |
| --- | --- | --- | --- |
| `new` | a beat or a song from scratch | nothing | new track; with no project (or `new_project`) it creates one |
| `similar` | “a beat that is similar but different” | `track`, or everything that plays | new track, the original is muted |
| `layer` | “add an organ, some drums” | the active tracks (or `track`) | new track with that instrument only, the rest is unchanged |
| `redo` | regenerate a stretch (`start`, `end`) | the music around it, up to 12 s on each side | new track on that stretch only, the original is silent there |
| `continue` | extend from `start` (or from the end) for `seconds` | the 24 s before | new track attached after |
| `style` | same melody or structure, another style | as `similar` | as `similar` |

`similar` and `style` accept `keep_original`. With `versions` 2-4 you get several takes: only the first plays, the others are muted. The seed makes a big difference: 2 or 3 versions are better than a rewritten request. The seeds in the result reproduce the same take (`seed`).

## `description`

In English, 10 to 40 words, comma separated: **genre, instruments with an adjective, mood, production**.

- `Lo-fi hip hop beat, mellow Rhodes electric piano, soft upright bass, dusty drums, warm vinyl texture`
- `Deep house, four on the floor kick, rolling sub bass, airy pads, late night mood, clean modern mix`
- `Cinematic orchestral, slow strings, solo cello melody, distant piano, melancholic, wide concert hall`

Rules:
- BPM and key do **not** go in the text: pass `bpm` and `key` (`A minor`), or they come from the project. With no project and no `bpm` it starts at 100.
- No names of artists or songs: describe the sound. No instructions (“make”, “add”): only what the music is like.
- In `layer` name **the instrument first** and describe only that: `Church pipe organ, sustained chords, cathedral reverb`. The first recognized word decides what gets isolated: drums, bass, vocals or everything else (melodic).
- In `redo` and `continue` describe **everything** that must play, not just what is new: `Lo-fi beat with a jazzy trumpet solo`.
- In `similar` the text can be left out (keeps the timbre) or used to move the genre.

## `variation`: how much it changes (0-1, normally 0.5)

- `similar`, `layer`: 0.2 follows the chords and rhythm closely, 0.5 follows them, 0.9 is free and may leave the chords.
- `style`: below 0.3 some of the old timbre remains, 0.3-0.7 keeps the melody, above 0.7 mostly the structure remains.
- `redo`: below 0.8 it blends with what is around it, from 0.8 it follows the description more.

## Sung words

`lyrics` with sections in square brackets, one line per verse, 6-10 syllables, and `language` (`en`, `it`…). In `description` describe the voice (`female vocal, intimate, breathy`).

```
[Verse]
Walking slowly in the rain
[Chorus]
And the city lights for us
```
About 3 s per line: with too many words in too little time the model skips some. The voice comes in where it should, but check the pronunciation by ear.

## Length and timings

4 to 240 s at a time; `new` rounds to whole bars. Measured times with a warm model: 30 s of music in about 10 s, 2 minutes in about 45 s; `layer` and `style` of one track about 15 s for every 20 s, because the instrument is isolated afterwards. The first request adds about 10 s; the model stays ready for a minute and then frees the memory (8 GB, 11 at most).

## Real limits

- `layer`: the instrument follows chords and tempo, but it is born inside an arrangement and then isolated: it may bring along a chord pad, and a “solo” is never quite alone. For a precise line, write the notes.
- `style` on a single melody adds an accompaniment of the same color. For the same melody, note for note, on another instrument: `convert_track`.
- Tempo corrects itself. Key does not: it is often the one asked for or its relative, sometimes a neighbor. Check with `listen_back` and, if needed, transpose the clip.
- If the job says the instrument did not come through, change the seed or simplify the text.
