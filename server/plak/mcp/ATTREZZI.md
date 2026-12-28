# Scrivere un attrezzo

Un file Python solo. Prima si guarda `elenco`: copiare e adattare quello più vicino (`leggi`, poi `crea` con un altro nome) è la via più breve. Nome in inglese, minuscolo, con `_` fra le parole (`level_vocals`); descrizione e messaggi in italiano.

```python
"""Abbassa una traccia dove canta la voce."""
import numpy as np

PARAMETRI = {"traccia": ("tastiera", "quella da abbassare"), "di_quanto": (3.0, "dB")}   # nome: (valore iniziale, spiegazione)
SR = 48_000

def esegui(o, traccia, di_quanto):          # gli stessi nomi di PARAMETRI
    voce, sotto = o.traccia("voce"), o.traccia(traccia)
    suono = o.audio(voce["id"])             # [n, 2], 48 kHz
    passo = SR // 10
    forza = np.array([np.sqrt(np.mean(suono[i:i + passo] ** 2)) for i in range(0, len(suono), passo)])
    canta = forza > 0.1 * forza.max()
    base, punti, prima = sotto["gainDb"], [], None
    for i, c in enumerate(canta):
        if c != prima:
            t = i * 0.1
            punti += [{"time": max(0.0, t - 0.05), "value": base if c else base - di_quanto}, {"time": t + 0.05, "value": base - di_quanto if c else base}]
            prima = c
    o.applica([{"op": "automation.set", "trackId": sotto["id"], "param": "gainDb", "points": punti}], f"{sotto['name']} più piano sotto la voce")
    return f"Abbassata di {di_quanto:g} dB in {len(punti) // 4} tratti, il primo da battuta {o.battuta(canta.argmax() * 0.1)}."

def prova(o):                               # su un brano finto: qui si controlla che faccia il suo mestiere
    testo = esegui(o, "tastiera", 3.0)
    punti = o.traccia("tastiera")["automation"]["gainDb"]
    assert min(p["value"] for p in punti) == o.traccia("tastiera")["gainDb"] - 3, punti
    assert "4 tratti" in testo, testo
```

## Il Banco (`o`)

- `o.progetto`: name, bpm, timeSignature, key, duration, beats, downbeats, chords, sections, tracks, master.
- `o.tracce("vocals", "drums")` quelle accese di un ruolo, senza argomenti tutte · `o.traccia("voce")` una sola, per nome, id o parola comune.
- `o.audio(id, da, a)` una traccia; `o.audio()` il mix; `asciutta=True` senza effetti e volume. Brani lunghi: a pezzi di 30 s.
- `o.secondi("battuta 9")` · `o.battuta(12.5)` · `o.movimenti()` gli istanti dei beat · `o.parole()` i versi cantati, vuoto se il brano non è stato ascoltato.
- `o.livello(traccia, da, a)` in dB · `o.frase("taglia un dito")` dove si dice, {start, end} presi dal suono · `o.ascolta(da, a)` le parole che si capiscono adesso, coi tempi · `o.intona(audio, semitoni, durata)` cambia altezza e durata.
- `o.curva(traccia, [(secondi, valore)…], param="gainDb")` dà l'operazione per un'automazione in quel tratto: il resto della curva resta com'è. Il valore è il volume in dB, non una differenza.
- `o.altro("nome")` un altro progetto, solo da leggere.
- `o.applica([operazioni], "etichetta")` le stesse di `edit_project`, un passo solo nello storico: si danno tutte insieme (al massimo 60 chiamate).
- `o.nuova_traccia(nome, audio, inizio, ruolo)` · `o.nuovo_audio(audio)` dà un assetId · `o.avanza(0.5, "a metà")`.

## Regole

- Solo numpy, scipy, la libreria standard e `import suoni` (strumenti calcolati: `read_guide("suoni")`). Niente rete, file, altri programmi. 120 secondi, 3 GB.
- `esegui` restituisce il testo da leggere: numeri e battute, breve. Se non si può fare, `raise ValueError("perché, e cosa fare")`.
- Se si ferma a metà il progetto torna com'era. `print` serve a capire gli errori.
- Il brano di `prova`: 120 bpm, La minore, 8 battute (16 s). Strofa 1-4, Ritornello 5-8, accordi Am F C G. Tracce «Voce» (canta da 0, 4, 8 e 12 s, 3 s per volta, con le parole), «Batteria» (cassa su 1 e 3, rullante su 2 e 4), «Basso», «Tastiera» (a note).
- Se `prova` si costruisce le tracce da sé (`o.nuova_traccia`, con suoni calcolati di cui si sa la risposta giusta) parte invece da un brano vuoto a 120 bpm.
- Si costruisce un attrezzo se il lavoro è da ripetere o da calcolare. Per una modifica sola bastano gli altri strumenti. Se manca una funzione che servirebbe a tutti, `proponi`.
