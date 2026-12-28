# Notazione

Tempi in **movimenti** (1 = un quarto). Il formato si riconosce da sé. `//` commenta.

## Melodia e accordi scritti nota per nota

Nota con l'ottava (C4 = do centrale) `:durata`; senza durata vale la precedente. `[ ]` accordo, `r` pausa.

```
C4:1 E4:.5 [C3 E3 G3]:2 r:.5
```

```
C4:.5 D4 E4 F4 G4:2 | A4:1 G4 F4 E4 | D4:3 r:1 |
```

`|` chiude la battuta (deve avere 4 movimenti; l'ultima può restare corta). Durate anche `1/3` o `.5t` (terzina).
`~` lega alla stessa nota dopo, `>` accento, `'` staccato. `{ }:d` divide d movimenti (terzine e simili).
`%` ripete la battuta, `( )x4` ripete un gruppo, `&` torna all'inizio per una seconda voce.

```
E4:1> E4:.5' F4:.5' G4:2~ | G4:1 {A4 B4 C5}:1 D5:2 | % |
(C3:.5 C4)x4 | [A2 E3]:4 |
C5:2 B4 | A4:4 | & [C3 E3 G3]:4 | [F3 A3 C4]:4 |
```

Forza: `ppp pp p mp mf f ff fff` da lì in poi, `@0.6` sulla singola nota, `<` cresce e `>` cala fino alla prossima.

```
p C4:1 < D4 E4 F4 | f G4:2@0.5 > A4:1 G4 | mp F4:4
```

## Giri di accordi

Una battuta per `|`; più accordi nella battuta la dividono (o `Am:3 E7:1`). `-` tiene, `%` ripete, `N` tace.

```
Am7 | Fmaj7 | C | G
| Dm9 G13 | Cmaj7 | % | E7:2 Am:2 | x2
```

`stile:` sceglie come suonarlo: tenute (predefinito), quarti, ottavi, levare, stab, charleston, arpeggio, ballad, alberti, basso.

```
stile: arpeggio
Am | F | C | G
```

```
stile: basso
Am - - G | F
```

## Batteria

Un pezzo per riga, un carattere per casella: `x` colpo, `X` accento, `o` medio, `g` fantasma, `2 3 4 6 8` rullatina,
`.` pausa. 16 caselle = una battuta di sedicesimi (8 = ottavi, 12 e 24 = terzine, 32 = trentaduesimi).
Le righe più corte si ripetono; `|%` ripete la battuta, `*4` la riga.

```
kick:    X.....x.x.......|x.......x.x.....
snare:   ....x..g....x...
hat:     x.x.x.x.x.x.3.x.
openhat: ..............x.
```

```
cassa     x...x...x...x...
rullante  ....x.......x..2
charleston/8t: x.xx.xx.xx.x
ride:     x..x.x.x|%
```

Pezzi (italiano o inglese): kick/cassa, snare/rullante, rim/bordo, clap/battimani, hat/charleston, openhat/hat aperto,
pedal, tom basso, tom, tom alto, floor tom/timpano, crash, ride, bell, shaker, maracas, tamburello, cowbell, conga,
bongo, timbale, agogo, clave, woodblock, triangolo, oppure il numero General MIDI (`38:`).

## Swing

`swing:` sui sedicesimi, `swing8:` sugli ottavi: 50 = dritto, 66 = terzinato.

```
swing: 58
kick: x.........x.....
hat:  x.x.x.x.x.x.x.x.
```

## Quello che si legge con `read_notes`

`bN movimento:nota/durata[@forza]`, col movimento da 1. Riscritto così, vale.

```
b1  1:A1/0.5 1.5:A2/0.5 3:E2/1@0.6
b2  1:F1/2 3:G1/2
```
