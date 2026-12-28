# Notation

Times are in **beats** (1 = a quarter note). The format is detected automatically. `//` starts a comment.

## Melody and chords written note by note

A note with its octave (C4 = middle C) `:duration`; with no duration the previous one applies. `[ ]` chord, `r` rest.

```
C4:1 E4:.5 [C3 E3 G3]:2 r:.5
```

```
C4:.5 D4 E4 F4 G4:2 | A4:1 G4 F4 E4 | D4:3 r:1 |
```

`|` closes the bar (it must hold 4 beats; the last one may stay short). Durations also `1/3` or `.5t` (triplet).
`~` ties to the same note next, `>` accent, `'` staccato. `{ }:d` splits d beats (triplets and the like).
`%` repeats the bar, `( )x4` repeats a group, `&` goes back to the start for a second voice.

```
E4:1> E4:.5' F4:.5' G4:2~ | G4:1 {A4 B4 C5}:1 D5:2 | % |
(C3:.5 C4)x4 | [A2 E3]:4 |
C5:2 B4 | A4:4 | & [C3 E3 G3]:4 | [F3 A3 C4]:4 |
```

Velocity: `ppp pp p mp mf f ff fff` from there on, `@0.6` on a single note, `<` swells and `>` fades until the next one.

```
p C4:1 < D4 E4 F4 | f G4:2@0.5 > A4:1 G4 | mp F4:4
```

## Chord progressions

One bar per `|`; several chords in a bar split it (or `Am:3 E7:1`). `-` holds, `%` repeats, `N` is silent.

```
Am7 | Fmaj7 | C | G
| Dm9 G13 | Cmaj7 | % | E7:2 Am:2 | x2
```

`style:` picks how to play it: sustained (default), quarters, eighths, offbeat, stab, charleston, arpeggio, ballad, alberti, bass.

```
style: arpeggio
Am | F | C | G
```

```
style: bass
Am - - G | F
```

## Drums

One drum per line, one character per cell: `x` hit, `X` accent, `o` medium, `g` ghost, `2 3 4 6 8` roll,
`.` rest. 16 cells = one bar of sixteenths (8 = eighths, 12 and 24 = triplets, 32 = thirty-seconds).
Shorter lines repeat; `|%` repeats the bar, `*4` the line.

```
kick:    X.....x.x.......|x.......x.x.....
snare:   ....x..g....x...
hat:     x.x.x.x.x.x.3.x.
openhat: ..............x.
```

```
kick      x...x...x...x...
snare     ....x.......x..2
hi-hat/8t: x.xx.xx.xx.x
ride:     x..x.x.x|%
```

Drums (Italian names are accepted too): kick, snare, rim, clap, hat, openhat,
pedal, low tom, tom, high tom, floor tom, crash, ride, bell, shaker, maracas, tambourine, cowbell, conga,
bongo, timbale, agogo, clave, woodblock, triangle, or the General MIDI number (`38:`).

## Swing

`swing:` on sixteenths, `swing8:` on eighths: 50 = straight, 66 = triplet feel.

```
swing: 58
kick: x.........x.....
hat:  x.x.x.x.x.x.x.x.
```

## What `read_notes` returns

`bN beat:note/duration[@velocity]`, with beats from 1. Written back like this, it is valid.

```
b1  1:A1/0.5 1.5:A2/0.5 3:E2/1@0.6
b2  1:F1/2 3:G1/2
```
