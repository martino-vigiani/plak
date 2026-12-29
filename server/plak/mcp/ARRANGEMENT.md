# Arrangement

Typical form (in bars): intro 4-8, verse 8 or 16, pre-chorus 4, chorus 8, verse, chorus, bridge 8, chorus, outro 4.
For a beat: intro 4, A 8, B 8, A 8, B 8, outro 4.

A new backing in place of the old one: mute the old one first, because new parts are set against what is playing.

Two songs in one: `remix_songs` `weave` arranges, mixes and checks it by itself (`read_guide` usage, part=remix). The rest of this page is for what you add to it.

Energy is built by contrast: the intro has two or three elements, the verse leaves room for the vocals, the bridge changes chords or rhythm. A chorus lifts because it is brighter, denser and higher (octave up, cymbals, doublings), much less because it is louder.

At most three independent ideas at once; further layers double or answer one of them. Every 4-8 bars something changes: a fill in the last bar and a crash on the next downbeat, an element in or out, another inversion.

**When a voice comes in, the backing stays.** In its first four bars drums and bass play from the first beat, and the whole backing is no more than 2-3 dB under the bar before. **Gaps**: one or two beats, with the voice still going or right before a return, never under an entrance. A hole anywhere else is a mistake: fill it, or say it is there.

## A huge request (“insane”, “1000x”, “epic”)

Not a touch-up: a whole arrangement, in a variant. First `manage_saved`: the saved sets say what the user loves and how it is done. Then the story, and only then the sounds. Whatever the shape:

- **one moment to remember**, and something in it never heard before in the song;
- **every layer has a job**: hold, run, sing high, add weight, mark the points, prepare. Three parts that enter together and stay the same are a pad, not an arrangement;
- **leave it bare more than you dare**: about a third of the song has nothing new in it, above all the first half of each verse, and even at the top no more than 8 new parts sound together, for a few seconds. New parts almost everywhere in `layer_map` mean: take some out;
- the choruses are a staircase, the ending is its own (few parts, the last chord on the true bass). If the first part stays as it was, its start has one sign of what will come;
- sampled instruments for what has notes (`find_instruments` “choir”, “strings”, “bells”), `sounds` for risers, impacts, tremolos;
- **bring them forward**: new layers come out too shy. If the hits have no room, 2 dB off the master;
- **check with the map**: `custom_tools` `run` `layer_map`. Entries are staggered, and the moment you chose is visible.

Three shapes, to choose from by what the song lacks:

1. **The void** (the user loved this one). Halfway through the last chorus the backing goes silent for one beat; the voice stays on words that call for the return (`read_lyrics`), over the tail of choir and strings. On the downbeat everything is back with impact, cymbal and bell, plus a new high melody or the octave above. Around it: a held choir, staccato strings in sixteenths, violins on top, a tremolo or riser before each chorus, pizzicato in the verse.
2. **The climb**, for a song that never moves. No drop: from the second verse one thing every 4 bars and none leaves, the register opens upwards, the drums go from a pulse to full. The peak is the last chorus, all together for the only time.
3. **The bare one**, for a song already full. The last chorus starts with the voice and one instrument, close and dry, for 4 bars; the others return one by one, in a new rhythm. It wins by what is missing.

## A tension effect (gate, chops, “club effect”, risers)

It makes what comes next hit harder: the last bar before a chorus, never the intro. Look for where piano and bass stop and the voice stays. If nothing there can pulse, add a bright held sound (full organ, synth) on those chords and chop that: `solo_chops` with `only`=that track, `tighten` and `rise` 6-8, filter from 700 to 9,000 Hz. It ends abruptly on the downbeat, with the drums. The voice is not touched.

## Details

Human feel is force, not timing: accents on the beat, offbeats lighter, ghost notes on the snare. On the grid is fine; swing 52-58 for hip hop and lo-fi.
Register (MIDI): bass 28-50, chords 52-72, an instrumental tune 67-84. A second instrument in the register of the voice covers it. Below 48 only octaves and fifths.
