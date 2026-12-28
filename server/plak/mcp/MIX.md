# Mix

Ordine: prima i volumi, poi il panorama, poi gli EQ, poi dinamica e spazio. Ogni passo si verifica con `listen_back`.

Bersagli per l'ascolto in cuffia e streaming: circa -14 LUFS sul brano intero, true peak ≤ -1 dBTP.
Se il mix è troppo forte abbassa il master o le tracce, non affidarti al limiter.

Volumi di partenza, rispetto a cassa e voce a 0 dB (poi a orecchio e coi numeri):
rullante -2 · basso -3 · hi-hat -9 · piatti -10 · accordi (piano, chitarra) -6 · tappeti e archi -10 · melodia solista -4.

Panorama: cassa, rullante, basso e voce al centro. Accordi e chitarre ai lati (±0.3…0.6), percussioni leggere ±0.2…0.4.

Frequenze (effetto `eq` o `filter`):
- tutto ciò che non è cassa o basso: filtro hp 90-150 Hz;
- cassa e basso si dividono: se la cassa sta a 55-65 Hz, il basso si appoggia a 80-120, o viceversa;
- voce: spazio tra 1 e 4 kHz togliendo 2-3 dB agli accordi; presenza con high shelf leggero;
- fango a 200-400 Hz: taglio di 2-4 dB; asprezza a 2.5-4 kHz: taglio stretto.

Dinamica: `compressor` sulla voce (ratio 3, threshold -18, attack 10, release 120), sulla batteria (ratio 4, attack 20 per lasciare il colpo), sul basso (ratio 4). Pompaggio: `duck` sul basso con source la cassa (amountDb 4-8, release 120-200); per la voce, duck leggero (2-3 dB) sugli accordi con source la voce.

Spazio: un riverbero coerente (stessa famiglia), poco sulla cassa e niente sul basso. Voce: plate, mix 0.15-0.25, predelayMs 30. Delay a tempo: un quarto = 60000/bpm ms, un ottavo = metà.

Calore: `saturation` drive 0.15-0.35 su basso e batteria. Larghezza: `width` 1.2-1.5 su tappeti, mai sul basso.

Volume finale: `mix_tracks` con `lufs=-14` porta il master a segno riascoltando, e dice se il limiter lavora troppo.

Ricette:
- batteria più potente: volume +2…3, `compressor` threshold -20, ratio 3, attackMs 15, makeupDb 5, poi `saturation` drive 0.45. La spinta alza anche i piatti: `eq` highFreq 8000, highGain -4…-6;
- lasciare spazio alla melodia: sugli accordi `eq` midFreq 2500, midGain -3 e `duck` con source la melodia (amountDb 2-4, attackMs 15, releaseMs 250);
- basso che pompa: `duck` sul basso con source la cassa, amountDb 7-10, releaseMs 180-220 a 120 bpm.
