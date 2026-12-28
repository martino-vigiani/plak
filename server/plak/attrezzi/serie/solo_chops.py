"""Stacchi a ritmo e gate: tutto, o una traccia, si spegne e riaccende di scatto a tempo."""
import numpy as np

PARAMETRI = {
    "da": ("battuta 5", "dove cominciano"),
    "a": ("battuta 7", "dove finiscono: da lì torna tutto"),
    "resta": ("voce", "ciò che si sente sempre: una o più tracce, separate da virgole"),
    "cosa": ("", "solo queste tracce vanno a scatti (il «gate» su un organo); vuoto = tutto tranne `resta`"),
    "passo": ("1/8", "quanto dura ogni scatto: 1/4, 1/8, 1/16, 1/32, 1/8t"),
    "schema": ("x.", "si ripete: x = acceso, . = spento («x..x..x.»)"),
    "stringe": (False, "accelera: seconda metà col passo dimezzato, ultimo quarto dimezzato ancora"),
    "cresce": (0.0, "di quanti dB parte più piano, per arrivare al volume di sempre"),
}
ZITTO, SCATTO = -100.0, 0.006


def esegui(o, da, a, resta, cosa, passo, schema, stringe, cresce):
    inizio, fine = o.secondi(da), min(o.secondi(a), o.progetto["duration"])
    segni = [s for s in str(schema).lower() if s in "x."]
    if not segni or "." not in segni:
        raise ValueError("«schema» va scritto con x e punti, per esempio «x.»: il punto è dove si spegne")
    try:
        sotto = str(passo).lower()
        quanto = 4 / int(sotto.rstrip("t").split("/")[1]) * (2 / 3 if sotto.endswith("t") else 1)
    except (IndexError, ValueError, ZeroDivisionError):
        raise ValueError(f"«passo» {passo!r} non si capisce: 1/4, 1/8, 1/16 o 1/8t") from None
    griglia = o.movimenti()
    if len(griglia) < 2 or fine <= inizio:
        raise ValueError("In quel tratto non c'è niente su cui fare gli stacchi")
    n = np.arange(len(griglia), dtype=float)
    lungo = float(np.median(np.diff(griglia)))
    griglia, n = np.append(griglia, griglia[-1] + lungo * np.arange(1, 9)), np.append(n, n[-1] + np.arange(1, 9))
    primo, ultimo = np.interp([inizio, fine], griglia, n)
    if ultimo - primo < quanto * 2:
        raise ValueError("Il tratto è troppo corto per questi stacchi: servono almeno due scatti")
    tagli, qui = [], primo
    while qui < ultimo - 1e-6:
        fatto = (qui - primo) / (ultimo - primo)
        tagli.append(qui)
        qui += quanto / (4 if stringe and fatto >= 0.75 - 1e-6 else 2 if stringe and fatto >= 0.5 - 1e-6 else 1)
    tempi = np.interp([*tagli, ultimo], n, griglia)
    acceso = [segni[i % len(segni)] == "x" for i in range(len(tagli))]
    quali = lambda testo: {o.traccia(r.strip())["id"] for r in str(testo).split(",") if r.strip()}
    scelte = quali(cosa)
    fermi = set() if scelte else quali(resta)
    altre = [t for t in o.tracce() if (t["id"] in scelte if scelte else t["id"] not in fermi)]
    if not altre:
        raise ValueError("Non c'è altro da spegnere")
    ops = []
    for t in altre:
        curva = t["automation"].get("gainDb") or [{"time": 0.0, "value": t["gainDb"]}]
        com_era = lambda s: float(np.interp(s, [p["time"] for p in curva], [p["value"] for p in curva]))
        punti = []
        for s, e, si in zip(tempi, tempi[1:], acceso):
            for x in (s, max(s + SCATTO, e - SCATTO)):
                punti.append((float(x), com_era(x) - cresce * (fine - x) / (fine - inizio) if si else ZITTO))
        ops.append(o.curva(t["id"], punti))
    o.applica(ops, f"Stacchi a ritmo da battuta {o.battuta(inizio)} a {o.battuta(fine)}")
    return f"{acceso.count(False)} stacchi da battuta {o.battuta(inizio)} a {o.battuta(fine)}, passo {passo}{' che stringe' if stringe else ''}: {'a scatti' if scelte else 'resta'} {', '.join(t['name'] for t in o.tracce() if t['id'] in (scelte or fermi))}."


def prova(o):
    prima = o.audio(o.traccia("batteria")["id"], 0, 16)
    testo = esegui(o, "battuta 5", "battuta 7", "voce", "", "1/8", "x.", False, 0)
    dopo = o.audio(o.traccia("batteria")["id"], 0, 16)
    assert "8 stacchi" in testo, testo
    pezzo = lambda x, s, e: float(np.sqrt(np.mean(x[int(s * 48_000):int(e * 48_000)] ** 2)))
    assert np.allclose(prima[:int(7.95 * 48_000)], dopo[:int(7.95 * 48_000)], atol=1e-4), "prima del tratto è cambiato qualcosa"
    assert pezzo(dopo, 12.1, 15.9) > 0.9 * pezzo(prima, 12.1, 15.9), "dopo il tratto non torna tutto"
    for k in range(8):
        assert pezzo(dopo, 8.26 + k * 0.5, 8.48 + k * 0.5) < 0.002, k
        assert pezzo(dopo, 8.01 + k * 0.5, 8.2 + k * 0.5) > 0.5 * pezzo(prima, 8.01 + k * 0.5, 8.2 + k * 0.5), k
    assert "stringe" in esegui(o, "battuta 1", "battuta 3", "voce, basso", "", "1/4", "x.", True, 0)
    basso, voce = (o.audio(o.traccia(n)["id"], 12, 16) for n in ("basso", "voce"))
    esegui(o, "battuta 7", "battuta 9", "", "basso", "1/16", "x.", False, 12)
    dopo = o.audio(o.traccia("basso")["id"], 12, 16)
    assert np.allclose(voce, o.audio(o.traccia("voce")["id"], 12, 16), atol=1e-4), "si è spenta anche la voce"
    assert pezzo(dopo, 0.14, 0.24) < 0.002 < 0.02 < pezzo(basso, 0.14, 0.24), "il basso non va a scatti"
    assert pezzo(dopo, 0.01, 0.11) < 0.4 * pezzo(basso, 0.01, 0.11), "non parte più piano"
