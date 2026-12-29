# Mix

Order: volumes, panning, EQ, dynamics, space. What the user has already balanced or loves wins over every number here.

**Volumes are measured, not guessed on the fader**: sounds start at different loudness. `listen_back` gives each track's LUFS. In finished songs the lead vocals sit 0-2 dB over everything else together, steady from section to section, and each other part under them by: drums 5, chords and tune 5-6, bass 7, pads 8-10. With no vocals the tune takes their place. A part the user asked for must be heard: when in doubt, louder.

Panning: kick, snare, bass, vocals in the center. Chords and guitars ±0.3-0.6, light percussion ±0.2-0.4.

Frequencies: cut what the listen shows.
- high-pass (90-150 Hz) only a part whose lows collide with kick or bass: on every track it thins the song;
- kick and bass, only if they collide: `duck` the bass, or let the lows belong to whichever reaches deeper;
- vocals covered: first level, then the register and gaps of what covers them, then 2-3 dB off it at 1-4 kHz;
- mud (200-400 Hz), harshness (2.5-4 kHz): 2-3 dB, only where there is too much.

Dynamics: `compressor` threshold 3 dB above the track's own LUFS (minus its volume: effects come before the fader) takes off about 3 dB at ratio 3; give them back with `makeupDb`. Attack 10 on vocals, 20 on drums to keep the punch. Pumping: `duck` on the bass from the kick, amountDb 4-8, releaseMs 120-200.

Space: one kind of reverb, about 9 LU under the dry sound: `mix` 0.25 for plate, 0.2 for hall. predelayMs 40, little on the kick, none on the bass. Echo: a quarter = 60000/bpm ms.

Loudness: `mix_tracks` `lufs=-14` is where Spotify levels songs; chart songs measure about -8: “as loud as real songs” is -9, peak ≤ -2 dBTP, if the limiter doesn't eat it.

Recipes:
- weak or soft lead voice: louder where it is weak, `compressor` as above, `saturation` drive 0.15-0.25, `eq` +2 dB at 3-5 kHz, 2 dB off what covers it. No detuned doubles and no octave copies unless asked: they sound robotic;
- punchier drums: `compressor` ratio 3, attackMs 15, makeupDb 5, then `saturation` drive 0.45; cymbals down with `eq` highFreq 8000, highGain -4;
- room for the tune: `duck` the chords from it, amountDb 2-4, attackMs 15, releaseMs 250.
