# Generazione neurale: come chiederla

Lavoro `generate.neural`. Il modello (ACE-Step 1.5 XL turbo) gira sul Mac, gratis. Crea **audio finito, non note**: per una parte da ritoccare nota per nota si usano le parti scritte o `accompany`, per cambiare strumento a una melodia in modo pulito `convert`.

## Quale modalità

| `mode` | Quando | Cosa ascolta | Cosa succede nel progetto |
| --- | --- | --- | --- |
| `text` | un beat o un brano da zero | niente | traccia nuova; senza progetto ne crea uno |
| `similar` | «un beat simile ma diverso» | `trackId`, `trackIds` o tutto quello che suona | traccia nuova, l'originale diventa muto |
| `layer` | «aggiungi un organo, una batteria» | le tracce attive (o `trackIds`) | traccia nuova col solo strumento, il resto non cambia |
| `repaint` | rifare un tratto (`start`, `end`) | la musica intorno, fino a 12 s per lato | traccia nuova solo nel tratto, lì l'originale tace |
| `extend` | continuare da `start` (o dalla fine) per `duration` | i 24 s prima | traccia nuova attaccata |
| `restyle` | stessa melodia o struttura, altro stile | come `similar` | come `similar` |

`similar` e `restyle` accettano `muteOriginal=false`. Con `variations` 2-4 si ottengono più versioni: suona solo la prima, le altre sono mute. Il seme fa molta differenza: meglio 2 o 3 versioni che una richiesta riscritta. `seeds` nel risultato serve a rifare la stessa.

## `prompt`

In inglese, da 10 a 40 parole, a virgole: **genere, strumenti con un aggettivo, atmosfera, produzione**.

- `Lo-fi hip hop beat, mellow Rhodes electric piano, soft upright bass, dusty drums, warm vinyl texture`
- `Deep house, four on the floor kick, rolling sub bass, airy pads, late night mood, clean modern mix`
- `Cinematic orchestral, slow strings, solo cello melody, distant piano, melancholic, wide concert hall`

Regole:
- BPM e tonalità **non** vanno nel testo: si danno `bpm` e `key` (`A minor`), o arrivano dal progetto. Senza progetto e senza `bpm` si parte da 100.
- Niente nomi di artisti o brani: si descrive il suono. Niente istruzioni («fai», «aggiungi»): solo com'è la musica.
- In `layer` si nomina **per primo lo strumento** e si descrive solo quello: `Church pipe organ, sustained chords, cathedral reverb`. Dalla prima parola riconosciuta dipende cosa si isola: batteria, basso, voce o tutto il resto (melodici).
- In `repaint` ed `extend` si descrive **tutto** quello che deve suonare, non solo la novità: `Lo-fi beat with a jazzy trumpet solo`.
- In `similar` il testo si può omettere (tiene il timbro) o usare per spostare il genere.

## `strength`: quanto cambia (0-1, normale 0.5)

- `similar`, `layer`: 0.2 ricalca gli accordi e il ritmo, 0.5 li segue, 0.9 è libero e può uscire dagli accordi.
- `restyle`: sotto 0.3 resta anche parte del timbro vecchio, 0.3-0.7 tiene la melodia, sopra 0.7 resta soprattutto la struttura.
- `repaint`: sotto 0.8 si lega a quello che c'è intorno, da 0.8 guarda di più la descrizione.

## Parole cantate

`lyrics` con le sezioni tra quadre, una riga per verso, 6-10 sillabe, e `language` (`it`, `en`…). Nel `prompt` si descrive la voce (`female vocal, intimate, breathy`).

```
[Verse]
Cammino piano sotto la pioggia
[Chorus]
E la città si accende per noi
```
Circa 3 s a verso: con troppe parole in poco tempo il modello ne salta. La voce entra dove deve, ma la pronuncia va controllata all'ascolto.

## Durata e tempi

Da 4 a 240 s per volta; `text` arrotonda a battute intere. Tempi misurati, a modello caldo: 30 s di musica in circa 10 s, 2 minuti in circa 45 s; `layer` e `restyle` di una traccia circa 15 s ogni 20 s, perché poi si isola lo strumento. La prima richiesta aggiunge circa 10 s; il modello resta pronto un minuto e poi libera la memoria (8 GB, 11 al massimo).

## Limiti veri

- `layer`: lo strumento segue accordi e tempo, ma nasce dentro un arrangiamento e viene poi isolato: può portarsi dietro un tappeto di accordi, e un «solo» non è mai del tutto solo. Per una linea precisa si scrivono le note.
- `restyle` di una melodia singola aggiunge un accompagnamento dello stesso colore. Per la stessa melodia, nota per nota, su un altro strumento: `convert`.
- Il tempo si corregge da solo. La tonalità no: spesso è quella chiesta o la sua relativa, a volte una vicina. Si controlla con `listen_back` e, se serve, si traspone la clip.
- Se il lavoro dice che «lo strumento non è emerso», si cambia seme o si semplifica il testo.
