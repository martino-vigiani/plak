# Making new sounds with code

Inside `run_code` you have `sounds`: computed instruments, ready to use (in a tool, `import sounds`). You write the part, the rest is done. A single call, with apply=true when you are sure.

```python
q = sounds.chords(o, "bar 9", "bar 17")                     # [(beat, length, "F#m"), …] counted from bar 9
wide = sounds.notes("C#4+F#4+A4:8 B3+D4+F#4:4 C#4+F4+G#4:4")   # note:length in beats, + chord, - rest, ! accent
tune = sounds.notes("F#5:3 A5:1 G#5:4 | -:1 F#5:3 D5:2 F5:2")
low = sounds.notes("F#2:8 B2:4 C#3:4")
part = wide + tune + low
x = sounds.play(o, "strings", part, "bar 9", dynamics=[(0, .3), (12, .8), (16, .5)])
[sounds.off_key(o, part, "bar 9"), sounds.place(o, "Strings", x, "bar 9", below=7)]   # track name in the user's language
```

## What there is

- `play(o, instrument, part, start, dynamics, room=…)`: strings (`staccato=True` for spiccato, `tremolo=True`; violins, violas, cellos and double basses are picked by pitch), organ (`registration` soft, bright, full), synth, pad, rhodes, piano, guitar, flute, 808. Touching notes = legato.
- `drums(o, {"kick": "x.....x...x.....", "snare": "........x.......", "hihat": "x.5.x.5rx.5.x.r."}, start, bars=8, swing=0)`: one mark is a sixteenth; also open, rim, crash.
- `riser(o, "chorus", beats=8, note="F#3")` and `impact(o, "chorus", note="F#1")` give (audio, start): `x, t = …; sounds.place(o, "Riser", x, t, below=5, role="fx")`.
- `place(o, name, audio, start, below, role, duck)` brings it to the right level, makes room for the vocals, writes the track and says how it came out. `below`: 3-4 up front, 6-9 accompaniment, 10-12 bed.
- `room(x, seconds, amount)` reverb · `filter(x, "low", 800)` · `loudness(x)` LUFS. A missing sound is made with `np` and scipy, then `place`.

## To sound good

- **Continuous and tied to the song**: the part fills the whole stretch and follows every chord. Gaps only if the user asks: under the vocals hold long notes, in the spaces move. `place` reports the longest silence.
- **Several lines, not a block**: bass, two or three inner voices that move little, a melody with an idea that comes back varied. Never just restruck chords.
- **It grows**: `dynamics` changes at every section, something enters every 4-8 bars, the big moment is set up by a gap.
- **Its place in the mix**: the accompaniment sits between 200 and 2000 Hz; low notes only if the song's bass is silent. The volume must be heard: when in doubt `below` 6, not 12.
- Fix what `off_key` reports before writing. Afterwards, `listen_back` on the stretch.

## Which way

- **A real instrument** (strings, violins, choir, organ, piano, bells, guitars): first `find_instruments` and `write_part`. It is sampled, sounds better than the computed one, and the notes can be seen and touched up. From code: `o.new_part(name, instrument, notes)`, or `o.play(instrument, notes)` for just the sound.
- **What the catalog doesn't have**: risers, impacts, synths, basses, growing tremolos, textures, a sound made just for that spot: here. Also a whole backing under a lone vocal, when the parts must be computed together.
- Redoing a sound already in the song (lengthening it, continuing it): copy the song's audio with `o.audio` and reassemble it in time, instead of imitating it.
- `generate_audio` is another model, which can't be corrected note by note: only if the user asks for it, or for a sung voice.
