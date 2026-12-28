# Plak: direzione visiva

Un foglio bianco con la musica al centro. L'interfaccia è nera su bianco; il colore appartiene solo al suono: ogni traccia ha il suo, e lo si trova nella forma d'onda, nel nome, nel cursore del volume. Se una cosa è colorata, suona: una clip spenta è grigia e lo dice («Spenta»), anche in una traccia accesa. Un'eccezione sola: il blu `--ai` vuol dire «Claude sta lavorando» (alone attorno allo schermo, barra della chat) e non si usa per altro. Niente stelline, scintille o bacchette magiche per dire «AI»: dove si apre la chat c'è un fumetto, o soltanto le parole.

## Principi

1. **La traccia è la pagina.** La timeline occupa quasi tutto. Il resto compare quando serve (selezione, hover) e sparisce dopo.
2. **Umano, non da ingegnere.** «Volume», «Spazio», «Calore», «Più acuto»: il nome dell'effetto prima, il parametro tecnico dopo, per chi lo cerca. Niente manopole finte, niente pannelli grigi da DAW.
3. **Una cosa per volta.** Si seleziona una traccia e si vede solo ciò che le riguarda.
4. **Si può sempre tornare indietro.** Undo ovunque, nessun dialogo di conferma dove basta un «Annulla».
5. **Le attese raccontano.** Durante l'import si vede cosa succede, con avanzamento vero e forma d'onda che compare. Mai uno spinner muto.

## Materia

- Fondo `#FFFFFF`, superfici secondarie `#FAFAFA`, linee `#EAEAEA`, testo `#0A0A0A`, secondario `#6B6B6B` (AA su bianco). Pulsante primario nero pieno.
- Tema scuro vero (`#0B0B0B`), da `prefers-color-scheme` con scelta manuale.
- Colori delle tracce, saturi ma non fluo, distinguibili anche per chi non distingue bene i colori, e sempre con nome accanto:
  voce `#FF5A5F` · batteria `#0A0A0A` (chiaro) / `#F2F2F2` (scuro) · basso `#3B5BFF` · chitarra `#F59E0B` · pianoforte `#10B981` · altro `#8B5CF6` · organo/aggiunte `#EC4899`, `#06B6D4`, `#84CC16`, `#F97316`, poi `#0F766E`, `#A16207`, `#BE185D`.
- Carattere: uno solo, variabile, servito in locale (Geist o Inter Variable). Numeri tabellari per tempo, bpm e dB. Pochi corpi: 12, 13, 15, 20, 32.
- Angoli 10–14 px per i contenitori, pieni per i pulsanti rotondi. Quasi nessuna ombra: una sola, morbida, per ciò che galleggia.
- Icone a tratto sottile, stessa famiglia.

## Schermate

- **Inizio.** Un campo grande al centro: «Incolla un link di YouTube» (accetta anche file trascinati). Accanto, più piccolo, «Parti da zero». Sotto, i progetti con la loro forma d'onda in miniatura.
- **Studio.** In alto una riga sola: nome, trasporto, tempo, bpm e tonalità, livello d'uscita, esporta. Al centro le tracce con forma d'onda, righello con battute e sezioni, accordi, cursore di riproduzione. In basso la riga «Chiedi a Claude» sempre a portata, che si apre in conversazione. A destra, solo con una traccia selezionata, i suoi controlli.
- **Altri progetti.** Se altrove qualcosa lavora o ha finito compare in alto un segno piccolo col numero: blu se è Claude, nero se è un lavoro. Si apre l'elenco e un tocco porta lì. Sotto a chi lavora e a chi ha finito ci sono i progetti lasciati aperti, con il punto in cui sono fermi: se c'è solo quello il segno è un cerchio vuoto. Senza altri progetti aperti il segno non c'è. Alla fine basta una pillola nera.
- **Ci si ritrova dove si era.** Passando da un progetto a un altro e tornando, ognuno ha ancora il suo punto, il loop, lo zoom, la traccia e il pannello, la chat aperta e il messaggio a metà. Se suonava, riprende. Ricaricando la pagina è lo stesso, ma fermo.
- **Claude ha finito.** Il segno resta finché non lo si vede, ed è nero: il blu si spegne con il lavoro. A conversazione chiusa un rigo sopra a dove si scrive, «✓ Finito · prima frase», che al clic la apre; aperta, un bordo pieno finché non ci si passa sopra o non ci si scrive. Se ci si ferma per un errore, «Si è fermato». Una risposta fermata a mano non avvisa.
- **Le quote di Claude.** Un cerchietto grigio nell'angolo in basso a destra: l'anello è ciò che resta della settimana, il numero ciò che resta delle 5 ore. Diventa pieno solo quando ne resta meno del 10%. Il clic apre il riquadro coi dettagli e la parte del progetto. Mai blu, mai in movimento.
- **La luce sul bordo.** È il bordo stesso che si colora, a pezzetti lungo il contorno (`chat/Light.tsx`): negli angoli si piega con lui. Mai una forma che gira attorno.
- **Mentre si è altrove.** Titolo della scheda «✓ Finito · nome», icona con la spunta e una notifica del Mac senza suono, finché non si torna. Mentre Claude lavora l'icona ha un puntino blu. Il permesso si chiede una volta, al primo messaggio; si spegne dai tre puntini in alto.
- **Punti.** Tasto destro ovunque nel brano, o `N`: un pallino sul righello che si stringe in una linea fine, più leggera del cursore, su tutte le tracce. Un clic ci porta il cursore, il tasto destro lo elimina.
- **Un clic sulle tracce sceglie e basta.** Il cursore si muove trascinandolo, dal righello o da un punto. Con un menu aperto il clic fuori lo chiude e non fa altro; chi l'ha aperto lo richiude.
- **Niente scritte che lampeggiano mentre suona.** Il livello d'uscita sono due barre; i numeri stanno nel suggerimento e nel pannello.
- **Immagini per Claude.** Si incollano, si trascinano o si scelgono col «+»: miniature sopra a ciò che si scrive, al tocco a tutta finestra.
- **«@» nella chat.** Scrivendola si apre sopra alla riga l'elenco di tracce, punti, progetti, salvati e attrezzi; si restringe mentre si scrive. Nasce da un tasto, quindi compare senza movimento. Ciò che si è scelto ha un fondo grigio, mai un colore.
- **Scrivere mentre lavora.** Il pulsante d'invio cambia freccia: su se è un messaggio nuovo, una svolta (`CornerUpRight`) se Claude sta già lavorando e lo si sta correggendo in corsa.
- **Passi di Claude.** Un rigo grigio a testa, breve: «Uso *convert_track* per trascrivere le note di 5 tracce». Quelli uguali e vicini diventano uno («×3»). Una proposta di strumento nuovo è un passo come gli altri, con la lampadina e il suo titolo: nella risposta non se ne parla. Mentre lavora se ne vedono tre, gli altri stanno in «9 passi prima»; finito, resta «12 passi in 6 min» con una freccina che li apre. Ciò che dice tra un passo e l'altro sta piegato lì con loro: fuori resta solo la risposta, l'ultima cosa che dice. Mentre scrive il testo è grigio, finito diventa nero. In vista restano solo le cose nate («Creato un fork «Più notturna»», al tocco ci si va) e le risposte date.
- **Punti del brano nelle risposte.** Claude li scrive come parole su fondo grigio con un piccolo ▸ («il ritornello»). Un clic porta lì la timeline e lo fa sentire: nero e con la pausa mentre suona, e un altro clic lo ferma. Se è un tratto si ferma da solo e resta segnato, chiaro, sulle tracce che si sentivano; quelle escluse si spengono finché suona. Muto e solo del progetto non cambiano mai. Anche un minuto scritto e basta («3:20») si può toccare. Se si parlava di un'altra versione si apre quella, e una pillola riporta indietro.
- **Nomi degli strumenti e degli attrezzi.** In inglese, minuscoli, con `_` fra le parole (`read_notes`, `level_vocals`), sempre così come sono. Quelli di rete (`search_web`, `read_web_page`) hanno accanto il mondo, al posto della spunta nei passi: si vede quando Claude esce da Plak. Tutto il resto è in italiano.
- **Attrezzi.** Dai tre puntini in alto: quelli di Claude, quelli di serie e le proposte che ha lasciato.
- **My Projects.** Tutti i progetti e i salvati, con una ricerca. L'inizio resta il campo per il link.
- **Un insieme salvato.** Quando è bello l'insieme il segnalibro è uno solo: un rigo coi pallini delle sue tracce sovrapposti, il ▸ che fa sentire quel momento com'era e il numero dei pezzi. Aperto mostra il testo scritto per rifarlo e, appese con le stesse linee delle varianti, le tracce che lo fanno. I pezzi non compaiono mai da soli nell'elenco.
- **Spartito.** Dai tre puntini di una traccia a note: carta a tutta pagina, due mani o una, le note che suonano prendono il colore della traccia.
- **Note.** Le tracce suonate da strumenti si aprono in un piano roll dentro la stessa pagina.

## Movimento

- Il cursore segue l'orologio audio a 60/120 fps, su canvas, mai con re-render di React.
- 120–220 ms, `cubic-bezier(0.22, 1, 0.36, 1)`; nessuna animazione sulle azioni da tastiera; `prefers-reduced-motion` rispettato.
- Conversazione e pannello a destra (foglio dal basso sul telefono) si aprono in 320–340 ms con `--ease-drawer` ed escono in 240 ms, anche con Esc e `/`: sono superfici grandi, senza passaggio sembrano un salto. Sono transizioni, quindi si invertono a metà. ⌘K resta istantaneo.
- La timeline prende subito la larghezza nuova; a scorrere sono solo pannello e barra. Niente larghezze animate sopra al canvas.
- Mentre Claude lavora l'alone respira piano e i passi della conversazione entrano uno alla volta: solo `transform` e `opacity`.
- Le pillole nere (avvisi) entrano dal bordo a cui stanno vicine e da lì escono: dal basso, o dall'alto quando la conversazione è aperta. La più recente è la più vicina al bordo, le altre le fanno posto. Un avviso che ne sostituisce un altro lo copre. Si spingono via col dito o col puntatore verso il loro bordo; nel verso opposto resistono.
- Gli elenchi (progetti, tracce, effetti, storico) scorrono quando cambiano: chi resta scivola in 280 ms, chi arriva compare, chi se ne va sfuma senza tenere il posto (`useFlow`). Entrano a scaglioni una volta sola, all'apertura della vista (`.enter`).
- Un'entrata per contenitore: se entra il pannello, il contenuto c'è già. A pannello aperto cambia solo il contenuto: più a fondo da destra, indietro da sinistra, altrimenti in dissolvenza.
- Un valore cambiato da altri (Claude, «Annulla», doppio clic) porta il cursore al posto nuovo scivolando; sotto al dito il cursore è il dito.
- Nelle scelte `Seg` il fondo chiaro scorre; due segni nello stesso posto (ascolta/pausa, muto, segnalibro) si danno il cambio (`Glyphs`). Ciò che si preme cede a 0,97.
- Dopo un tasto non si muove niente per 350 ms: `data-by="key"` nel CSS, `byKey()` nel codice. Restano ferme anche la ricerca, le voci dei menu e tutto ciò che si legge mentre suona.
- Il codice comune sta in `web/src/ui/motion.ts`: si riusa quello, senza curve o durate nuove.
- Le forme d'onda nuove crescono dal centro quando la traccia arriva: è l'unico momento di teatro.

## Tastiera

Spazio play/pausa · ← → battuta · M muto · S solo · ⌘Z / ⇧⌘Z · L loop sulla selezione · N punto (tenuto: un tratto) · 1 2 3 rispondono a Claude quando chiede · + − zoom · F tutto in vista · ⌘K cerca comandi · / chiedi a Claude · ? scorciatoie.

## Varianti

- Una variante è una strada che nasce da un punto. L'albero scende: il tempo va dall'alto in basso, la strada in cui si è è nera e più spessa, le altre grigie. Niente colori: il colore è del suono.
- La freccia in alto esce sempre, anche da una variante: porta a tutti i progetti. Sotto al nome c'è scritto dove si è: «Variante di Base nuova», oppure «Brano di partenza, 2 varianti». Al tocco si apre l'elenco delle versioni, ognuna rientrata sotto quella da cui nasce, con «Sei qui» su quella aperta: da lì si passa a un'altra. La conversazione con Claude è una sola per brano e resta la stessa in tutte le strade. Passando da una strada all'altra restano fermi cursore, zoom, traccia scelta e pannello, e se suonava continua: si confronta a orecchio.
- «Questa strada» mostra le modifiche di dove si è e solo i nomi delle altre; «Tutto l'albero» le mostra tutte. In My Projects un brano ha una riga sola: porta il suo nome, dice qual è l'ultima versione e apre quella. Le versioni, quella di partenza compresa, pendono sotto, chiuse finché non si aprono, e la più recente lo dice.
- Parole: «variante», «strada». Mai «branch» o «fork» sullo schermo (nella ricerca comandi si trovano lo stesso).
