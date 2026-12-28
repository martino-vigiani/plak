# Creare suoni nuovi col codice

Dentro `run_code` c'è `suoni`: strumenti calcolati, pronti. Tu scrivi la parte, il resto è fatto. Una chiamata sola, con applica=true quando sei sicuro.

```python
q = suoni.accordi(o, "battuta 9", "battuta 17")            # [(movimento, durata, "F#m"), …] contati da battuta 9
largo = suoni.note("C#4+F#4+A4:8 B3+D4+F#4:4 C#4+F4+G#4:4")   # nota:durata in movimenti, + accordo, - pausa, ! accento
canto = suoni.note("F#5:3 A5:1 G#5:4 | -:1 F#5:3 D5:2 F5:2")
bassi = suoni.note("F#2:8 B2:4 C#3:4")
parte = largo + canto + bassi
x = suoni.suona(o, "archi", parte, "battuta 9", dinamica=[(0, .3), (12, .8), (16, .5)])
[suoni.stonate(o, parte, "battuta 9"), suoni.metti(o, "Archi", x, "battuta 9", sotto=7)]
```

## Cosa c'è

- `suona(o, strumento, note, da, dinamica, sala=…)`: archi (`corti=True` spiccato, `tremolo=True`; violini, viole, violoncelli e contrabbassi si scelgono da soli con l'altezza), organo (`registro` raccolto, chiaro, pieno), synth, pad, rhodes, piano, chitarra, flauto, 808. Note attaccate = legate.
- `batteria(o, {"cassa": "x.....x...x.....", "rullante": "........x.......", "charleston": "x.5.x.5rx.5.x.r."}, da, battute=8, swing=0)`: un segno è un sedicesimo; anche aperto, rim, crash.
- `salita(o, "ritornello", movimenti=8, nota="F#3")` e `botto(o, "ritornello", nota="F#1")` danno (audio, inizio): `x, t = …; suoni.metti(o, "Salita", x, t, sotto=5, ruolo="fx")`.
- `metti(o, nome, audio, da, sotto, ruolo, voce_libera)` porta al volume giusto, fa posto alla voce, scrive la traccia e dice com'è venuta. `sotto`: 3-4 in primo piano, 6-9 accompagnamento, 10-12 tappeto.
- `stanza(x, secondi, quanto)` riverbero · `filtra(x, "low", 800)` · `forte(x)` LUFS. Un suono che manca si fa con `np` e scipy, poi `metti`.

## Perché suoni bene

- **Continua e legata al brano**: la parte riempie tutto il tratto e segue ogni accordo. Buchi solo se l'utente li chiede: sotto la voce si tengono note lunghe, negli spazi ci si muove. `metti` dice il silenzio più lungo.
- **Più linee, non un blocco**: basso, due o tre voci interne che si muovono poco, una melodia con un'idea che torna variata. Mai solo accordi ribattuti.
- **Cresce**: `dinamica` cambia a ogni sezione, qualcosa entra ogni 4-8 battute, il momento forte è preparato da un vuoto.
- **Posto nel mix**: l'accompagnamento sta fra 200 e 2000 Hz; i bassi solo se il basso del brano tace. Il volume si deve sentire: nel dubbio `sotto` 6, non 12.
- Le `stonate` si correggono prima di scrivere. Dopo, `listen_back` sul tratto.

## Quale strada

- **Uno strumento vero** (archi, violini, coro, organo, piano, campane, chitarre): prima `find_instruments` e `write_part`. È campionato, suona meglio di quello calcolato e le note si vedono e si ritoccano.
- **Ciò che nel catalogo non c'è**: salite, botti, synth, bassi, tremoli che crescono, trame, un suono fatto apposta per quel punto: qui. Anche una base intera sotto una voce sola, quando le parti vanno calcolate insieme.
- Rifare un suono già nel brano (allungarlo, continuarlo): copia l'audio del brano con `o.audio` e rimontalo a tempo, invece di imitarlo.
- `generate_audio` è un altro modello, che non si può correggere nota per nota: solo se l'utente lo chiede, o per una voce cantata.
