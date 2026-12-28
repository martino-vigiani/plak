# Arrangiamento

Forma tipica (in battute): intro 4-8, strofa 8 o 16, preritornello 4, ritornello 8, strofa, ritornello, ponte 8, ritornello, finale 4.
Per un beat: intro 4, A 8, B 8, A 8, B 8, finale 4.

L'energia si costruisce togliendo: l'intro ha due o tre elementi; la strofa lascia spazio alla voce; il ritornello ha tutto e sale (ottava sopra, piatti, raddoppi); il ponte cambia accordi o ritmo.

Ogni 4-8 battute qualcosa cambia:
- fill di batteria nell'ultima battuta, crash sul primo colpo della sezione nuova;
- stacco: 1 o 2 movimenti di silenzio prima del ritornello (`edit_clips` azione «silenzia»);
- un elemento entra o esce (hi-hat, tappeto, controcanto);
- il basso varia l'ultima battuta; gli accordi cambiano rivolto.

## Una richiesta enorme («assurdo», «1000x», «da paura», «epico»)

Non è un ritocco: è un arrangiamento intero, in una variante, e si vede dal numero di idee. Prima cerca con `manage_saved` gli insiemi salvati: dicono cosa ama l'utente e come si fa. Poi decidi la storia, e solo dopo i suoni.

1. **Un momento solo da ricordare**, di solito a metà dell'ultimo ritornello, non al suo inizio. Per un movimento tutta la base tace e resta la voce su parole che chiamano il rientro (`read_lyrics`), con la coda di coro e archi nell'aria. Sul battere rientra tutto, con botto, piatto e campana, e **da lì entra qualcosa che nel brano non si era mai sentito**: una melodia alta, l'ottava sopra, una nota acuta in più nel coro. Il colpo lo fa il vuoto; se il ritornello comincia già con tutto, dopo non resta niente da dare.
2. **Da sei a dieci strati, ognuno con un mestiere**: chi tiene (coro, accordi lunghi), chi corre (archi staccati in sedicesimi, accenti che spostano il ritmo), chi canta in alto (violini), chi pesa (la voce un'ottava sotto, a -7 dB), chi segna i punti (campana, colpi), chi prepara (tremolo che cresce, salita), chi colora la strofa (pizzicato). Tre parti che entrano insieme e restano uguali fino alla fine sono un tappeto, non un arrangiamento.
3. **Una scala**: ogni ritornello ha più strati del precedente, la strofa respira, prima di ogni ritornello qualcosa sale o si svuota. Se la prima parte del brano resta com'era, l'inizio ha almeno un segno di ciò che verrà.
4. **Strumenti campionati per tutto ciò che ha note**: `find_instruments` «coro», «archi», «campane», poi `write_part` o un attrezzo che scrive le parti insieme. Quelli calcolati di `suoni` per salite, botti, tremoli e ciò che nel catalogo manca.
5. **Il finale è suo**: poche parti, l'ultima parola in eco, l'ultimo accordo giusto sul basso vero.
6. **Portali avanti.** Alla prima stesura gli strati nuovi sono quasi sempre troppo timidi, anche di 10 dB: alzali, poi togli bassi alla base e 2 dB al master perché i colpi abbiano spazio.
7. **Controlla col disegno**: `custom_tools` «usa» `layer_map` sull'ultimo ritornello e sugli altri. Le entrate devono essere a scaglioni, il vuoto si deve vedere e dopo il vuoto deve comparire una riga nuova. Se non è così, non è finito.

## Un effetto di tensione (gate, scatti, «effetto discoteca», salite)

Serve a far arrivare più forte ciò che viene dopo: se il punto lo scegli tu, è l'ultima battuta prima di un ritornello, mai l'introduzione. Cerca dove piano e basso si fermano e resta la voce. Se lì non c'è niente da far pulsare, aggiungi un suono tenuto brillante (organo pieno, synth) sugli accordi di quel punto e fai andare a scatti quello: `solo_chops` con `cosa`=quella traccia, `stringe` e `cresce` 6-8, col filtro che si apre da 700 a 9.000 Hz. Finisce di colpo sul battere, quando rientra la batteria. La voce non si tocca.

## Dettagli

Umanità: velocity diverse (accenti sui battere, hi-hat alternati forte/piano), note fantasma sul rullante, un filo di swing per hip hop e lo-fi.
Registro: basso 28-50 (MIDI), accordi 52-72, melodia 67-84. Due strumenti nello stesso registro si coprono.

Per arrangiare un loop: `create_beat` o le parti, poi `edit_clips` («duplica» per ripetere, «silenzia»/«elimina» per far entrare e uscire), `write_part` per i fill, e `listen_back` sezione per sezione.
