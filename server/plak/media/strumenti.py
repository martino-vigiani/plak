"""Che cosa c'è fra gli strumenti melodici, e con che nome.

Due pareri indipendenti: la rete a 53 strumenti divide, il riconoscitore di macOS (`orecchio`) ascolta il risultato.
Un nome si dà solo se sono d'accordo. Ciò che non si riconosce resta in «Altro», e la somma delle tracce non cambia mai."""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
import soxr

from plak.core import lang

from . import nets, orecchio

# Il posto nella memoria comune -> (teste della rete, da sommare; ciò che l'orecchio deve sentirci).
FAMIGLIE: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "piano": (("piano",), ("piano",)),
    "epiano": (("digital-piano",), ("electric_piano",)),
    "organ": (("organ",), ("organ", "electronic_organ", "hammond_organ")),
    "synth": (("synth",), ("synthesizer", "theremin")),
    "guitar": (("guitar",), ("guitar", "acoustic_guitar", "electric_guitar", "guitar_strum", "guitar_tapping", "steel_guitar_slide_guitar")),
    "strings": (("bowed_strings",), ("bowed_string_instrument", "violin_fiddle", "cello", "double_bass", "orchestra")),
    "brass": (("brass",), ("brass_instrument", "trumpet", "trombone", "french_horn")),
    "winds": (("woodwind",), ("wind_instrument", "flute", "clarinet", "oboe", "bassoon", "saxophone")),
    "wind": (("wind",), ()),                      # fiati e ottoni insieme: a scegliere è l'orecchio
    "harp": (("harp",), ("harp",)),
    "bells": (("bells", "glockenspiel", "marimba"), ("mallet_percussion", "glockenspiel", "marimba_xylophone", "vibraphone", "bell", "tubular_bells")),
}
NOMI = {"piano": lang.mark("Piano"), "epiano": lang.mark("Electric piano"), "organ": lang.mark("Organ"), "synth": lang.mark("Synth"), "guitar": lang.mark("Guitar"), "strings": lang.mark("Strings"),
        "brass": lang.mark("Brass"), "winds": lang.mark("Winds"), "harp": lang.mark("Harp"), "bells": lang.mark("Bells"), "other": lang.mark("Other")}
RUOLI = {"piano": "piano", "epiano": "keys", "organ": "keys", "synth": "synth", "guitar": "guitar", "strings": "strings", "brass": "brass", "winds": "winds",
         "harp": "strings", "bells": "keys", "other": "other"}
# Quando l'orecchio è sicuro si può dire di più della famiglia.
PRECISI = {"trumpet": ("brass", lang.mark("Trumpet")), "trombone": ("brass", lang.mark("Trombone")), "french_horn": ("brass", lang.mark("French horn##stem")), "saxophone": ("winds", lang.mark("Sax")),
           "flute": ("winds", lang.mark("Flute##stem")), "clarinet": ("winds", lang.mark("Clarinet")), "oboe": ("winds", lang.mark("Oboe")), "violin_fiddle": ("strings", lang.mark("Violin")),
           "cello": ("strings", lang.mark("Cello"))}
POSTI = (*FAMIGLIE, "other")

CERTO = 0.45          # sotto, il pianoforte della prima separazione non è un pianoforte (visto: veri 0,63-0,78, falsi sotto 0,38)
FORSE = 0.20          # per la chitarra basta poco: nel dubbio resta com'era
SENTITO = 0.25        # quanto l'orecchio deve sentire la famiglia proposta dalla rete
FORTE = 0.40          # quanto deve sentirne un'altra per correggerla
CONTA = 0.05          # una famiglia spiega almeno il 5% dell'energia…
TRATTI, PEZZO = 0.4, 5  # …o il 40% di almeno due tratti da 5 s: un flauto che suona solo nel ponte
CAPITO = 0.75         # se tutte insieme non spiegano tre quarti di «Altro», non lo si è capito: resta intero
MARGINE = 0.08        # …e deciderlo da una parte del brano chiede questo scarto in più
NUOVO = 0.40          # nei tratti saltati l'orecchio sente qualcosa che negli altri non c'era (visto: brani senza niente di nuovo fino a 0,33)
MUTO = 1e-4


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float32)))) if x.size else 0.0


def _voto(sente: dict[str, float], famiglia: str) -> float:
    return max((sente.get(c, 0.0) for c in FAMIGLIE[famiglia][1]), default=0.0)


def conferma(voci: dict[str, np.ndarray]) -> dict[str, str]:
    """Pianoforte e chitarra della prima separazione restano solo se lo sono davvero; se no passano in `other`."""
    ok = {}
    for nome in ("piano", "guitar"):
        x = voci[nome]
        if _rms(x) < MUTO:
            continue
        sente = orecchio.ascolta(x)
        vero = not sente or (sente.get("piano", 0) >= CERTO if nome == "piano" else max(_voto(sente, "guitar"), sente.get("plucked_string_instrument", 0)) >= FORSE)
        if vero:
            ok[nome] = lang.t(NOMI[nome])
        else:
            voci["other"] += x
            x[:] = 0
    return ok


def vale_la_pena(voci: dict[str, np.ndarray]) -> bool:
    return len(voci["other"]) >= 48_000 and _rms(voci["other"]) >= 1e-3


Energie = tuple[np.ndarray, np.ndarray, np.ndarray]


def famiglie(teste: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {f: teste[t[0]] if len(t) == 1 else np.sum([teste[k] for k in t], axis=0, dtype=np.float32) for f, (t, _) in FAMIGLIE.items()}


def energie(pool: np.ndarray, parti: dict[str, np.ndarray], sr: int = nets.SR) -> Energie:
    """Tratto per tratto: l'energia di `pool`, quanto gli somiglia ogni famiglia, e quanto si somigliano fra loro."""
    tagli = range(0, pool.shape[1], PEZZO * sr)
    pp, pf, ff = np.zeros(len(tagli)), np.zeros((len(tagli), len(parti))), np.zeros((len(tagli), len(parti), len(parti)))
    for i, s in enumerate(tagli):
        p = pool[:, s:s + PEZZO * sr].reshape(-1).astype(np.float32)
        f = np.stack([x[:, s:s + PEZZO * sr].reshape(-1).astype(np.float32) for x in parti.values()])
        pp[i], pf[i], ff[i] = p @ p, f @ p, f @ f.T
    return pp, pf, ff


def scegli(nomi: list[str], e: Energie, conta: float = CONTA, tratti_min: int = 2) -> tuple[list[str], float]:
    """Le famiglie che servono a spiegare il suono, una alla volta, dalla più importante. Ritorna anche la parte rimasta senza spiegazione."""
    pp, pf, ff = e
    tot = pp.sum()
    if tot <= 0:
        return [], 1.0
    udibili = pp > tot / len(pp) * 0.01
    prese: list[int] = []
    resto = pp.copy()
    while len(prese) < 5:
        # |resto - f|² = |resto|² - 2 resto·f + |f|²
        utile = 2 * (pf - ff[:, prese].sum(1)) - np.einsum("ijj->ij", ff)
        intero = utile.sum(0) / tot
        tratti = ((utile[udibili] / pp[udibili, None]) >= TRATTI).sum(0)
        buone = [j for j in range(len(nomi)) if j not in prese and (intero[j] >= conta or (tratti[j] >= tratti_min and intero[j] > 0))]
        if not buone:
            break
        j = max(buone, key=lambda j: intero[j])
        prese.append(j)
        resto -= utile[:, j]
    return [nomi[j] for j in prese], float(max(resto.sum(), 0) / tot)


def basta(nomi: list[str], e: Energie) -> list[str] | None:
    """Con una parte del brano: le famiglie, se è già chiaro che non c'è niente da dividere (una sola, o nessuna che lo spieghi). None: serve il resto.

    Qui basta poco perché uno strumento conti: un dubbio costa qualche secondo, uno strumento perso non torna."""
    prese, oscuro = scegli(nomi, e, CONTA / 2, 1)
    if oscuro > 1 - CAPITO + MARGINE:
        return []
    return prese if len(prese) <= 1 and oscuro < 1 - CAPITO - MARGINE else None


def sorpresa(altro: np.ndarray, sentiti: list[tuple[int, int]], controlla: Callable[[], None] = lambda: None) -> bool:
    """Nei tratti che la rete ha saltato c'è uno strumento che negli altri (`sentiti`, in campioni) non si sente? Un assolo breve può starci dentro tutto."""
    lungo, famiglie_, piano = PEZZO * 48_000, [f for f in FAMIGLIE if f != "wind"], _rms(altro) * 0.1

    def voti(a: int, b: int) -> np.ndarray:
        controlla()
        sente = orecchio.ascolta(altro[a:b])
        return np.array([_voto(sente, f) for f in famiglie_])

    def massimi(tratti: list[tuple[int, int]]) -> np.ndarray:
        pezzi = [(i, min(i + lungo, b)) for a, b in tratti for i in range(a, b, lungo)]
        return np.max([voti(a, b) for a, b in pezzi if b - a >= 48_000 and _rms(altro[a:b]) > piano] or [np.zeros(len(famiglie_))], axis=0)

    saltati, fine = [], 0
    for a, b in [*sorted(sentiti), (len(altro), len(altro))]:
        if a > fine:
            saltati.append((fine, a))
        fine = max(fine, b)
    return bool((massimi(saltati) - massimi(sentiti)).max() >= NUOVO)


def battezza(sente: dict[str, float], famiglia: str) -> tuple[str, str] | None:
    """(posto, nome) se i due pareri tornano, altrimenti None. L'orecchio può correggere la famiglia solo quando è sicuro."""
    if not sente:                                      # senza il secondo parere non si battezza niente
        return None
    voti = {f: _voto(sente, f) for f in FAMIGLIE if f != "wind"}
    if famiglia == "wind":
        famiglia = max(("brass", "winds"), key=voti.get)
    altra = max(voti, key=voti.get)
    if voti[famiglia] < SENTITO:
        if voti[altra] < FORTE or altra == "piano":    # un pianoforte lo devono sentire tutti e due
            return None
        famiglia = altra
    if famiglia == "piano" and voti["piano"] < CERTO:
        return None
    fine = max((c for c, (f, _) in PRECISI.items() if f == famiglia), key=lambda c: sente.get(c, 0), default=None)
    return famiglia, lang.t(PRECISI[fine][1] if fine and sente.get(fine, 0) >= CERTO else NOMI[famiglia])


def nomina(voci: dict[str, np.ndarray], famiglia: str) -> dict[str, str]:
    """`other` è uno strumento solo: l'audio non si tocca, cambia il nome."""
    altro = voci["other"]
    if (b := battezza(orecchio.ascolta(altro), famiglia)) is None:
        return {}
    voci[b[0]] += altro
    altro[:] = 0
    return {b[0]: b[1]}


def assegna(voci: dict[str, np.ndarray], pool: np.ndarray, teste: dict[str, np.ndarray], controlla: Callable[[], None] = lambda: None) -> dict[str, str]:
    """Divide `voci["other"]` (che a 44,1 kHz è `pool`) nei posti di `voci`. Ritorna i nomi di ciò che ha trovato."""
    parti = famiglie(teste)
    prese, oscuro = scegli(list(parti), energie(pool, parti))
    altro = voci["other"]
    if not prese or oscuro > 1 - CAPITO:
        return {}
    if len(prese) == 1:
        return nomina(voci, prese[0])
    nomi: dict[str, str] = {}
    for f in prese:
        controlla()
        x = soxr.resample(parti[f].T.astype(np.float32), nets.SR, 48_000, "VHQ")[:len(altro)]
        if (b := battezza(orecchio.ascolta(x), f)) is None:
            continue
        voci[b[0]][:len(x)] += x
        altro[:len(x)] -= x
        nomi[b[0]] = b[1] if b[0] not in nomi or nomi[b[0]] == b[1] else lang.t(NOMI[b[0]])
    # Briciole: se in «Altro» non resta quasi niente, tornano alla traccia più forte.
    if nomi and _rms(altro) < 0.12 * max(_rms(voci[k]) for k in nomi):
        voci[max(nomi, key=lambda k: _rms(voci[k]))] += altro
        altro[:] = 0
    return nomi
