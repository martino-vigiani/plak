# Arrangement

Typical form (in bars): intro 4-8, verse 8 or 16, pre-chorus 4, chorus 8, verse, chorus, bridge 8, chorus, outro 4.
For a beat: intro 4, A 8, B 8, A 8, B 8, outro 4.

Energy is built by taking away: the intro has two or three elements; the verse leaves room for the vocals; the chorus has everything and lifts (octave up, cymbals, doublings); the bridge changes chords or rhythm.

Every 4-8 bars something changes:
- drum fill in the last bar, crash on the first hit of the new section;
- break: 1 or 2 beats of silence before the chorus (`edit_clips` action `mute`);
- an element comes in or goes out (hi-hat, pad, countermelody);
- the bass varies the last bar; the chords change inversion.

## A huge request (“insane”, “1000x”, “crazy good”, “epic”)

It is not a touch-up: it is a whole arrangement, in a variant, and it shows in the number of ideas. First use `manage_saved` to look for the saved sets: they say what the user loves and how it is done. Then decide the story, and only after that the sounds.

1. **One single moment to remember**, usually halfway through the last chorus, not at its start. For one beat the whole backing goes silent and the voice stays on words that call for the return (`read_lyrics`), with the tail of choir and strings in the air. On the downbeat everything comes back, with impact, cymbal and bell, and **from there something comes in that has never been heard in the song**: a high melody, the octave above, an extra high note in the choir. The hit comes from the void; if the chorus already starts with everything, there is nothing left to give afterwards.
2. **Six to ten layers, each with a job**: one holds (choir, long chords), one runs (staccato strings in sixteenths, accents that shift the rhythm), one sings high (violins), one adds weight (the voice an octave down, at -7 dB), one marks the points (bell, hits), one prepares (a tremolo that grows, a riser), one colors the verse (pizzicato). Three parts that come in together and stay the same to the end are a pad, not an arrangement.
3. **A staircase**: every chorus has more layers than the one before, the verse breathes, before every chorus something rises or empties out. If the first part of the song stays as it was, the start has at least one sign of what will come.
4. **Sampled instruments for everything that has notes**: `find_instruments` “choir”, “strings”, “bells”, then `write_part` or a custom tool that writes the parts together. The computed ones in `sounds` for risers, impacts, tremolos and whatever the catalog lacks.
5. **The ending is its own**: few parts, the last word echoing, the last chord right on the true bass.
6. **Bring them forward.** In the first draft the new layers are almost always too shy, even by 10 dB: turn them up, then take bass out of the backing and 2 dB off the master so the hits have room.
7. **Check with the map**: `custom_tools` `run` `layer_map` on the last chorus and on the others. The entries must be staggered, the void must be visible and after the void a new row must appear. If not, it is not finished.

## A tension effect (gate, chops, “club effect”, risers)

It is there to make what comes next hit harder: if you choose the spot, it is the last bar before a chorus, never the intro. Look for where piano and bass stop and the voice stays. If there is nothing to make pulse there, add a bright held sound (full organ, synth) on the chords of that spot and chop that: `solo_chops` with `only`=that track, `tighten` and `rise` 6-8, with the filter opening from 700 to 9,000 Hz. It ends abruptly on the downbeat, when the drums come back. The voice is not touched.

## Details

Human feel: different velocities (accents on the downbeats, hi-hats alternating loud/soft), ghost notes on the snare, a touch of swing for hip hop and lo-fi.
Register: bass 28-50 (MIDI), chords 52-72, melody 67-84. Two instruments in the same register cover each other.

To arrange a loop: `create_beat` or the parts, then `edit_clips` (`duplicate` to repeat, `mute`/`delete` to bring in and take out), `write_part` for the fills, and `listen_back` section by section.
