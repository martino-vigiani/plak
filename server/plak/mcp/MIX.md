# Mix

Order: volumes first, then panning, then EQ, then dynamics and space. Every step is checked with `listen_back`.

Targets for headphones and streaming: about -14 LUFS on the whole song, true peak ≤ -1 dBTP.
If the mix is too loud turn down the master or the tracks, don't rely on the limiter.

Starting volumes, relative to kick and vocals at 0 dB (then by ear and by the numbers):
snare -2 · bass -3 · hi-hat -9 · cymbals -10 · chords (piano, guitar) -6 · pads and strings -10 · lead melody -4.

Panning: kick, snare, bass and vocals in the center. Chords and guitars to the sides (±0.3…0.6), light percussion ±0.2…0.4.

Frequencies (`eq` or `filter` effect):
- everything that is not kick or bass: hp filter 90-150 Hz;
- kick and bass split the lows: if the kick sits at 55-65 Hz, the bass rests at 80-120, or the other way round;
- vocals: room between 1 and 4 kHz by taking 2-3 dB off the chords; presence with a light high shelf;
- mud at 200-400 Hz: cut 2-4 dB; harshness at 2.5-4 kHz: narrow cut.

Dynamics: `compressor` on the vocals (ratio 3, threshold -18, attack 10, release 120), on the drums (ratio 4, attack 20 to keep the punch), on the bass (ratio 4). Pumping: `duck` on the bass with the kick as source (amountDb 4-8, release 120-200); for the vocals, a light duck (2-3 dB) on the chords with the vocals as source.

Space: one consistent reverb (same family), little on the kick and none on the bass. Vocals: plate, mix 0.15-0.25, predelayMs 30. Delay in time: a quarter = 60000/bpm ms, an eighth = half.

Warmth: `saturation` drive 0.15-0.35 on bass and drums. Width: `width` 1.2-1.5 on pads, never on the bass.

Final level: `mix_tracks` with `lufs=-14` brings the master to target by listening back, and says whether the limiter is working too hard.

Recipes:
- punchier drums: volume +2…3, `compressor` threshold -20, ratio 3, attackMs 15, makeupDb 5, then `saturation` drive 0.45. The push raises the cymbals too: `eq` highFreq 8000, highGain -4…-6;
- making room for the melody: on the chords `eq` midFreq 2500, midGain -3 and `duck` with the melody as source (amountDb 2-4, attackMs 15, releaseMs 250);
- pumping bass: `duck` on the bass with the kick as source, amountDb 7-10, releaseMs 180-220 at 120 bpm.
