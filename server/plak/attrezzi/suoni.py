"""Suoni calcolati, già pronti per un programmino: archi, organo, synth, tastiere, chitarra, basso, batteria, salite e botti.

Una parte è una lista di note (movimento, durata, altezza MIDI, forza); i movimenti si contano da `start` e seguono il tempo vero del
brano. `play` la trasforma in audio, `place` la porta al volume giusto rispetto al resto e la scrive in una traccia.
I nomi sono inglesi; quelli italiani di prima (funzioni, argomenti, strumenti, pezzi della batteria) valgono ancora."""
from __future__ import annotations

import functools
import re
import zlib

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.signal import butter, fftconvolve, lfilter, sosfilt

SR = 48_000
HOP = 192
CR = SR / HOP
SCALE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MAGGIORE, MINORE = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10, 11)


def _anche(**vecchi: str):
    """Gli argomenti per nome valgono anche col nome italiano di prima: `vecchio="new"`. Gemello di quello del Banco."""
    def su(f):
        @functools.wraps(f)
        def g(*args, **kwargs):
            for vecchio, nuovo in vecchi.items():
                if vecchio in kwargs:
                    if nuovo in kwargs:
                        raise TypeError(f"{f.__name__}() got both {vecchio!r} and {nuovo!r}")
                    kwargs[nuovo] = kwargs.pop(vecchio)
            return f(*args, **kwargs)
        return g
    return su


# --- la parte -----------------------------------------------------------------------------------------

@_anche(nome="name")
def pitch(name: str) -> int:
    """«F#4», «Bb3» → numero MIDI (C4 = 60)."""
    m = re.fullmatch(r"([A-Ga-g])([#b]*)(-?\d)", name.strip())
    if not m:
        raise ValueError(f"Note “{name}” not understood: write it like F#4 or Bb3")
    return SCALE[m[1].upper()] + m[2].count("#") - m[2].count("b") + 12 * (int(m[3]) + 1)


@_anche(testo="text", da="start", forza="velocity")
def notes(text: str, start: float = 0.0, velocity: float = 1.0) -> list[tuple[float, float, int, float]]:
    """«F#4:2 -:1 C4+E4+G4:4 | A4:1!» → note. Dopo i due punti la durata in movimenti, «-» è una pausa, «+» un accordo, «!» un accento."""
    fatte, dove = [], float(start)
    for pezzo in text.replace("|", " ").split():
        cosa, _, quanto = pezzo.rpartition(":")
        forte = "!" in pezzo
        cosa = cosa.replace("!", "")
        try:
            durata = float(quanto.rstrip("!"))
        except ValueError:
            raise ValueError(f"“{pezzo}” not understood: note:length, e.g. F#4:2") from None
        if not cosa or durata <= 0:
            raise ValueError(f"“{pezzo}” not understood: note:length, e.g. F#4:2")
        if cosa != "-":
            fatte += [(dove, durata, pitch(n), velocity * (1.25 if forte else 1.0)) for n in cosa.split("+")]
        dove += durata
    return fatte


@_anche(da="start", a="end")
def chords(o, start: str | float = 0.0, end: str | float | None = None) -> list[tuple[float, float, str]]:
    """Gli accordi del brano fra due punti, coi tempi in movimenti contati da `start`: [(movimento, durata, «F#m»)]."""
    quando = _Tempo(o, start)
    fine = o.project["duration"] if end is None else o.seconds(end)
    fatti = []
    for c in o.project["chords"]:
        x, y = max(c["start"], quando.inizio), min(c["end"], fine)
        if y - x > 0.05 and c["name"] != "N":
            i, j = quando.movimento(x), quando.movimento(y)
            fatti.append((round(i * 4) / 4, max(0.25, round((j - i) * 4) / 4), c["name"]))
    return fatti


@_anche(parte="part", da="start")
def off_key(o, part: list, start: str | float = 0.0) -> list[str]:
    """Le note lunghe che non stanno né nella tonalità né nell'accordo di quel momento."""
    quando, tono = _Tempo(o, start), (o.project.get("key") or "").split()
    m = re.match(r"([A-G])([#b]?)", tono[0]) if tono else None
    if not m:
        return []
    base = SCALE[m[1]] + (m[2] == "#") - (m[2] == "b")
    scala = {(base + g) % 12 for g in (MINORE if tono[-1].lower().startswith("min") else MAGGIORE)}
    male = []
    for n in part:
        t = quando(n[0] + min(n[1], 1) / 2)
        if n[1] >= 0.5 and n[2] % 12 not in scala | next((_dentro(c["name"]) for c in o.project["chords"] if c["start"] <= t < c["end"]), set()):
            male.append(f"{_nome(n[2])} at bar {o.bar(quando(n[0]))}")
    return male


def _nome(m: int) -> str:
    return ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")[int(m) % 12] + str(int(m) // 12 - 1)


def _dentro(nome: str) -> set[int]:
    m = re.match(r"([A-G])([#b]?)(.*)", nome)
    if not m:
        return set()
    r, tipo = SCALE[m[1]] + (m[2] == "#") - (m[2] == "b"), m[3]
    gradi = {0, 3 if tipo.startswith(("m", "dim")) and not tipo.startswith("maj") else 4, 6 if "dim" in tipo or "b5" in tipo else 7}
    gradi |= {11} if "maj7" in tipo else {10} if "7" in tipo else set()
    return {(r + g) % 12 for g in gradi}


class _Tempo:
    """Movimenti contati da un punto del brano ↔ secondi, seguendo i movimenti veri."""

    def __init__(self, o, da: str | float) -> None:
        self.inizio = float(o.seconds(da)) if isinstance(da, str) else float(da)
        passi = np.asarray(o.beats(), dtype=float)
        if len(passi) < 2:
            passi = np.arange(0, o.project["duration"] + 8, 60 / (o.project["bpm"] or 120))
        largo = float(np.median(np.diff(passi)))
        prima, dopo = int(passi[0] / largo) + 2, 64
        self.passi = np.r_[passi[0] - largo * np.arange(prima, 0, -1), passi, passi[-1] + largo * np.arange(1, dopo + 1)]
        self.zero = float(np.interp(self.inizio, self.passi, np.arange(len(self.passi))))
        if abs(self.zero - round(self.zero)) < 0.12:      # «battuta 9» cade su un movimento
            self.zero = round(self.zero)

    def __call__(self, movimento):
        return np.interp(np.asarray(movimento, float) + self.zero, np.arange(len(self.passi)), self.passi)

    def movimento(self, secondi: float) -> float:
        return float(np.interp(secondi, self.passi, np.arange(len(self.passi))) - self.zero)


# --- attrezzi comuni ----------------------------------------------------------------------------------

def _hz(m):
    return 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)


@_anche(tipo="kind", ordine="order")
def filter(x, kind: str, hz, order: int = 2):
    """`kind`: «low», «high» o «band» (due frequenze)."""
    return sosfilt(butter(order, hz, kind, fs=SR, output="sos"), x, axis=0)


filtra = filter


def _campana(x, hz, db, q=0.8):
    a, w = 10 ** (db / 40), 2 * np.pi * hz / SR
    k, c = np.sin(w) / 2 / q, np.cos(w)
    b, d = np.array([1 + k * a, -2 * c, 1 - k * a]), np.array([1 + k / a, -2 * c, 1 - k / a])
    return lfilter(b / d[0], d / d[0], x, axis=0)


def _t(secondi: float) -> np.ndarray:
    return np.arange(int(secondi * SR)) / SR


def _orli(x, entra=0.002, esce=0.01):
    x, a, b = x.copy(), min(len(x), int(entra * SR)), min(len(x), int(esce * SR))
    forma = (slice(None),) + (None,) * (x.ndim - 1)
    if a:
        x[:a] *= np.linspace(0, 1, a)[forma]
    if b:
        x[-b:] *= np.linspace(1, 0, b)[forma]
    return x


def _posa(dove, x, t: float, quanto=1.0, lato=0.0) -> None:
    i = int(round(t * SR))
    if i < 0:
        x, i = x[-i:], 0
    if x.ndim == 1:
        v = (lato + 1) * np.pi / 4
        x = np.stack([x * np.cos(v), x * np.sin(v)], 1) * 2 ** 0.5
    n = min(len(x), len(dove) - i)
    if n > 0:
        dove[i:i + n] += quanto * x[:n]


def _sega(giri, passo):
    """Dente di sega pulito: `giri` è la fase in giri, `passo` quanto avanza a ogni campione."""
    p = giri % 1.0
    y = 2 * p - 1
    a, b = p < passo, p > 1 - passo
    q = p[a] / passo[a]
    y[a] -= 2 * q - q * q - 1
    q = (p[b] - 1) / passo[b]
    y[b] -= q * q + 2 * q + 1
    return y


@_anche(secondi="seconds", quanto="amount", seme="seed")
def room(x, seconds: float = 1.8, amount: float = 0.35, seed: int = 5):
    """Riverbero di sala: `seconds` di coda, `amount` se ne sente. Restituisce il suono con la sala."""
    r, t = np.random.default_rng(seed), _t(seconds * 1.35)
    ir, comune = np.zeros((len(t), 2)), r.standard_normal(len(t))
    for lato in (0, 1):
        w = 0.35 * comune + 0.94 * r.standard_normal(len(t))
        for lo, hi, k, g in ((120, 500, 1.05, 0.62), (500, 2000, 1.0, 1.0), (2000, 5000, 0.68, 0.62), (5000, 11000, 0.4, 0.26)):
            b = filtra(w, "band", [lo, hi])
            ir[:, lato] += b / b.std() * g * 10 ** (-3 * t / (seconds * k))
        ir[:, lato] *= np.clip((t - 0.016) / 0.035, 0, 1)
        for _ in range(16):
            i = int(r.uniform(0.009, 0.075) * SR)
            ir[i, lato] += r.choice([-1, 1]) * r.uniform(4, 11) * np.exp(-i / SR / 0.05)
    ir /= np.sqrt((ir ** 2).sum(0).mean())
    m = filtra(0.8 * x + 0.2 * x[:, ::-1], "high", 170)
    return x + amount * np.stack([fftconvolve(m[:, c], ir[:, c])[:len(x)] for c in (0, 1)], 1)


stanza = room


def _voci(parte):
    """Gli accordi divisi in linee: ognuna suona una nota per volta, così si lega da sola."""
    linee: list[list] = []
    for n in sorted(parte, key=lambda n: (n[0], -n[2])):
        libere = [v for v in linee if v[-1][0] + v[-1][1] <= n[0] + 1e-6]
        if libere:
            min(libere, key=lambda v: (n[0] - v[-1][0] - v[-1][1] > 1, abs(v[-1][2] - n[2]))).append(n)
        else:
            linee.append([n])
    return linee


# --- archi --------------------------------------------------------------------------------------------

_ARCHI = {"violini": (1.0, -0.35, 15000), "viole": (0.78, 0.2, 12500), "violoncelli": (0.43, 0.42, 10000), "contrabbassi": (0.27, 0.3, 6000)}
_CASSA = ((60, -40), (130, -22), (196, -9), (240, -3), (280, 2), (330, -2), (400, 1), (460, 4), (540, 4), (640, -2), (800, 0), (1000, 1),
          (1300, -2), (1700, -1.5), (2200, 1.5), (2800, 2), (3500, -2), (5000, -9), (8000, -19), (14000, -34), (80000, -70))


def _sezione(m: float) -> str:
    return "violini" if m >= 67 else "viole" if m >= 55 else "violoncelli" if m >= 40 else "contrabbassi"


def _cassa(taglia: float, r) -> np.ndarray:
    """La cassa armonica di uno strumento, ognuna un po' diversa, come filtro."""
    n = 4096
    f = np.maximum(np.fft.rfftfreq(n, 1 / SR), 20)
    lf = np.log(f)
    db = np.interp(np.log(f / taglia), np.log([p[0] for p in _CASSA]), [p[1] for p in _CASSA])
    griglia = np.linspace(np.log(25), np.log(24000), 1400)
    giu = (griglia[1] - griglia[0]) / np.log(2)
    for largo, forte in ((0.07, 2.6), (0.025, 2.4)):
        g = gaussian_filter1d(r.standard_normal(1400), largo / giu)
        db = db + forte * np.interp(lf, griglia, g / g.std()) * (1 if largo > 0.05 else np.clip((f - 300) / 900, 0, 1))
    ir = np.roll(np.fft.irfft(10 ** (np.maximum(db, -80) / 20), n), n // 2) * np.hanning(n)
    return ir.astype(np.float32)


def _lento(r, n: int, hz: float):
    x = gaussian_filter1d(r.standard_normal(n), CR / (2 * np.pi * hz))
    return x / (x.std() + 1e-9)


def _archi(linee, quando, lungo, spinta, quanti: int, corti: bool, tremolo: bool):
    fuori = np.zeros((lungo, 2), np.float32)
    for indice, linea in enumerate(linee):
        sezione = _sezione(np.mean([n[2] for n in linea]))
        taglia, lato, _ = _ARCHI[sezione]
        frasi = []
        for n in linea:
            if frasi and not corti and n[0] - (frasi[-1][-1][0] + frasi[-1][-1][1]) < 0.26:
                frasi[-1].append(n)
            else:
                frasi.append([n])
        for chi in range(quanti):
            r = np.random.default_rng(zlib.crc32(f"{indice}-{sezione}".encode()) + 977 * chi)
            y = np.zeros(lungo, np.float32)
            stona, ritardo = r.normal(0, 3.5), r.normal(0, 0.007)
            vr, vd = r.uniform(5.0, 6.1), r.uniform(10, 17) * (0.75 if sezione == "violoncelli" else 0.45 if sezione == "contrabbassi" else 1)
            punto, livello = r.uniform(0.10, 0.15), 10 ** (r.normal(0, 1.0) / 20)
            soffio = filtra(r.standard_normal(SR * 4), "band", [900 * taglia ** 0.5, 6500 * taglia ** 0.4])
            soffio /= soffio.std()
            for frase in frasi:
                _frase_arco(y, frase, quando, spinta, r, taglia, stona, ritardo, vr, vd, punto, livello, soffio, corti, tremolo)
            y = fftconvolve(y, _cassa(taglia, r))[2048:2048 + lungo].astype(np.float32)
            p = np.clip(lato + 0.42 * (2 * (chi + 0.5) / quanti - 1) + r.normal(0, 0.03), -0.95, 0.95)
            dl, v = int(abs(p) * 0.00028 * SR), (p + 1) * np.pi / 4
            tardi = np.r_[np.zeros(dl, np.float32), y[:lungo - dl]]
            fuori[:, 0] += np.cos(v) * (tardi if p > 0 else y)
            fuori[:, 1] += np.sin(v) * (tardi if p < 0 else y)
    return _campana(_campana(fuori, 180, -5.5, 0.8), 800, 2.5, 0.7) / quanti ** 0.7


def _frase_arco(y, frase, quando, spinta, r, taglia, stona, ritardo, vr, vd, punto, livello, soffio, corti, tremolo) -> None:
    inizio, fine = float(quando(frase[0][0])), float(quando(frase[-1][0] + frase[-1][1]))
    st = max(0, int((inizio - 0.15) * SR))
    nc = int(((fine + 0.7) * SR - st) / HOP) + 2
    tc = (st + np.arange(nc) * HOP) / SR
    d = spinta(tc)
    tono, amp, vib, attacco, forza = np.full(nc, float(frase[0][2])), np.zeros(nc), np.zeros(nc), np.zeros(nc), np.full(nc, float(frase[0][3]))
    via = [float(quando(n[0])) + ritardo + r.normal(0, 0.006 if corti else 0.010) for n in frase]
    for i, n in enumerate(frase):
        a = max(via[i], 0.001)
        b = via[i + 1] if i + 1 < len(frase) else float(quando(n[0] + n[1])) + ritardo
        s = tc - a
        if corti:
            tiene = np.minimum(0.19, max(0.06, b - a))
            e = np.where(s >= 0, (1 - np.exp(-np.clip(s, 0, 9) / 0.006)) * np.exp(-np.clip(s - 0.035, 0, 9) / 0.055), 0)
            amp = np.maximum(amp, e * np.where(s > tiene, np.clip(1 - (s - tiene) / 0.05, 0, 1), 1) * r.uniform(0.88, 1.12))
            attacco += np.where(s >= 0, np.exp(-np.clip(s, 0, 9) / 0.014), 0)
            continue
        nella = (s >= 0) & (tc < b)
        if i:
            w = 0.007 + 0.0016 * min(abs(n[2] - frase[i - 1][2]), 7) * r.uniform(0.6, 1.3)
            g = 1 / (1 + np.exp(-np.clip(s / w, -60, 60)))
            tono = tono * (1 - g) + (n[2] + r.normal(0, 0.025)) * g
            amp *= 1 - (0.18 if b - a < 0.5 else 0.36) * np.exp(-0.5 * (s / 0.032) ** 2)
            forza = np.where(s >= 0, n[3], forza)
        else:
            sale = (0.30 - 0.17 * float(np.interp(a, tc, d))) * r.uniform(0.8, 1.25)
            sale = min(sale, max(0.03, (b - a) * 0.5))
            amp = np.where(s >= 0, 1 - np.exp(-(np.clip(s, 0, 9) / sale) ** 1.4 * 2.2), 0)
        vib = np.where(nella, np.clip((s - 0.10) / 0.45, 0, 1) * (0.8 if b - a < 0.5 else 1), vib)
        if b - a > 0.6:
            amp *= np.where(nella, 0.90 + 0.14 * np.sin(np.pi * np.clip(s / (b - a), 0, 1) ** 0.8), 1)
        attacco += np.where(s >= 0, np.exp(-np.clip(s, 0, 9) / 0.03), 0) * 0.35
        if i + 1 == len(frase):
            coda = 0.10 + 0.14 * (1 - float(np.interp(b, tc, d)))
            amp *= np.where(tc > b, np.exp(-np.clip(tc - b, 0, 9) / coda * 1.6), 1)
    amp = amp * gaussian_filter1d(forza, 3) * (1 + 0.045 * _lento(r, nc, 5))
    if tremolo:
        giro = np.abs(np.sin(np.pi * (np.cumsum(r.uniform(10.5, 13) * (1 + 0.08 * _lento(r, nc, 2))) / CR + r.uniform()))) ** 0.6
        amp *= 0.42 + 0.75 * giro
    onda = np.sin(2 * np.pi * (np.cumsum(vr * (1 + 0.05 * _lento(r, nc, 0.8))) / CR + r.uniform()))
    cent = stona + 3.2 * _lento(r, nc, 0.7) + (0 if corti else 1) * vib * vd * (0.55 + 0.6 * d) * onda
    f = _hz(tono + cent / 100)
    arco = (0.10 + 0.90 * d) * np.clip(forza, 0.4, 1.3)
    A = amp * (0.12 + 0.88 * d) * livello
    ns = min((nc - 1) * HOP, len(y) - st)
    if ns <= 0:
        return
    x = np.arange(ns) / HOP
    i0 = x.astype(np.int32)
    q = (x - i0).astype(np.float32)

    def su(c):
        return c[i0] * (1 - q) + c[i0 + 1] * q

    passo = su(f) / SR
    giri = np.cumsum(passo) + r.uniform()
    corda = 0.35 * _sega(giri, passo) + 0.32 * (_sega(giri, passo) - _sega(giri + punto, passo))
    # più l'arco spinge, più il suono è brillante: tre versioni della corda sfumate fra loro
    chiaro = np.clip((1300 + 4200 * arco) * taglia ** 0.45 * (1 + 0.5 * np.clip(attacco, 0, 1) * (1 if corti else 0.3)), 900, 6500)
    tagli = np.array([900.0, 2400.0, 6500.0])
    peso = np.interp(np.log(chiaro), np.log(tagli), [0.0, 1.0, 2.0])
    suono = sum(su(np.clip(1 - np.abs(peso - k), 0, 1)) * filtra(corda, "low", c, 1) for k, c in enumerate(tagli))
    via_rumore = int(r.integers(0, len(soffio)))
    rumore = np.resize(np.roll(soffio, via_rumore), ns) * su(0.010 + 0.05 * np.clip(attacco, 0, 1) * (1.4 if corti else 0.6))
    y[st:st + ns] += ((suono + rumore) * su(A)).astype(np.float32)


# --- organo -------------------------------------------------------------------------------------------

_PRINCIPALE = np.array([1, .62, .42, .27, .19, .12, .085, .06, .04, .028, .02, .014])
_BORDONE, _FLAUTO = np.array([1, .06, .2, .025, .05, .01, .012]), np.array([1, .32, .12, .05, .02])
_REGISTRI = {
    "raccolto": ((1, .8, _PRINCIPALE), (1, .5, _BORDONE), (2, .28, _FLAUTO)),
    "chiaro": ((1, .9, _PRINCIPALE), (1, .4, _BORDONE), (2, .42, _PRINCIPALE), (4, .13, _FLAUTO)),
    "pieno": ((1, 1, _PRINCIPALE), (1, .4, _BORDONE), (2, .55, _PRINCIPALE), (3, .17, _FLAUTO), (4, .27, _PRINCIPALE), (6, .09, _FLAUTO), (8, .08, _FLAUTO)),
}


def _canna(hz, durata, spettro, r):
    n = int((durata + 0.21) * SR)
    t = np.arange(n) / SR
    while hz > 5600:
        hz /= 2
    hz *= 2 ** (r.normal(0, 1.3) / 1200)
    k = max(4, int(n / SR * 5) + 4)
    mosso = np.interp(t, np.linspace(0, n / SR, k), r.standard_normal(k))
    fase, parla = 2 * np.pi * np.cumsum(hz * (1 + mosso * .00025)) / SR, float(np.clip(.045 * (220 / hz) ** .35, .016, .06))
    y = np.zeros(n)
    for h, a in enumerate(spettro, 1):
        if hz * h > 15000:
            break
        e = 1 - np.exp(-(t / (parla * (1.0 if h == 1 else .65 + .05 * h))) ** 1.6 * 2.2)
        y += a * e * (1 + .5 * np.exp(-t / .035) if h == 2 else 1) * np.sin(h * fase + r.uniform(0, 6.28))
    y *= 1 + .012 * mosso
    fiato = filtra(r.standard_normal(n), "band", [min(hz * 1.6, 9000), min(hz * 4.5, 16000)])
    y += fiato / (fiato.std() + 1e-9) * (.10 * np.exp(-t / .022) * (1 - np.exp(-t / .003)) + .006 * (1 - np.exp(-t / .05)))
    return _orli(y * np.where(t < durata, 1, np.exp(-np.maximum(t - durata, 0) / .0225)), 0, .005)


def _organo(parte, registro: str):
    registro = _REGISTRATION.get(registro, registro)
    if registro not in _REGISTRI:
        raise ValueError(f"Registration “{registro}”: pick one of {', '.join(_REGISTRATION)}")
    r = np.random.default_rng(7)

    def una(t, durata, m, v, dove):
        for volte, forte, spettro in _REGISTRI[registro]:
            _posa(dove, _canna(float(_hz(m)) * volte, max(.05, durata - .03), spettro, r), t + r.normal(0, .002), forte * v, (.32 if m % 2 else -.32))
    return una


# --- le altre voci: ognuna fa una nota ----------------------------------------------------------------

def _synth(t0, durata, m, v, dove, r, prima=None):
    """Solista caldo a denti di sega: scivola dalla nota prima se è legata."""
    t = _t(durata + .12)
    p = np.full(len(t), float(m))
    if prima is not None:
        p += (prima - m) / (1 + np.exp(np.clip((t - .045) / .010, -60, 60)))
    p += .12 * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - .18) / .15, 0, 1)
    y = np.zeros((len(t), 2))
    for cent, lato, salto, g in ((0, 0, 0, .8), (-7, -.55, 0, .5), (7, .55, 0, .5), (0, 0, -12, .4)):
        passo = _hz(p + salto + cent / 100) / SR
        s = _sega(np.cumsum(passo) + r.uniform(), passo)
        y += g * s[:, None] * np.array([np.cos((lato + 1) * np.pi / 4), np.sin((lato + 1) * np.pi / 4)])
    apre = np.exp(-t / .12)[:, None]
    y = filtra(y, "low", 1500) * (1 - apre) + filtra(y, "low", 1500 + 3000 * min(v, 1.2)) * (.25 + .75 * apre)
    e = np.minimum(1, t / .004) * (.7 + .3 * np.exp(-t / .12)) * np.where(t < durata, 1, np.exp(-(t - durata) / .03))
    _posa(dove, _orli(np.tanh(1.1 * y * v) / 1.1 * e[:, None], 0, .02), t0)


def _pad(t0, durata, m, v, dove, r):
    t = _t(durata + .7)
    y = np.zeros((len(t), 2))
    for j, cent in enumerate((-9, -4, 3, 8)):
        passo = _hz(m + cent / 100) * (1 + .0012 * np.sin(2 * np.pi * (.23 + .11 * j) * t + r.uniform(0, 6))) / SR
        s, p = _sega(np.cumsum(passo) + r.uniform(), passo), (-.9, .5, -.5, .9)[j]
        y += s[:, None] * np.sqrt([(1 - p) / 2, (1 + p) / 2])
    y = filtra(filtra(y, "low", 700 + 1100 * v), "high", 110)
    _posa(dove, _orli(y * (np.minimum(1, t / .12) * np.where(t < durata, 1, np.exp(-(t - durata) / .18)))[:, None], 0, .05), t0, .4 * v)


def _rhodes(t0, durata, m, v, dove, r):
    f, t = float(_hz(m)), _t(durata + .35)
    e = .35 * np.exp(-t / .18) + .65 * np.exp(-t / (2.4 * 2 ** (-(m - 57) / 22)))
    i = (.35 + 1.3 * min(v, 1.2) ** 1.5) * np.exp(-t / .45) + .12
    y = np.zeros(len(t))
    for cent in (-1.6, 1.6):
        w = 2 * np.pi * f * 2 ** (cent / 1200) * t
        y += np.sin(w + i * np.sin(w)) + .10 * np.sin(2 * w) * np.exp(-t / .9)
    y = y * .5 * e + .05 * v * np.sin(2 * np.pi * f * (14 if f * 14 < 6500 else 7) * t) * np.exp(-t / .05)
    _posa(dove, _orli(y * v * np.where(t < durata, 1, np.exp(-(t - durata) / .09)), .003, .02), t0 + abs(r.normal(0, .004)), 1, (m - 62) / 60)


def _piano(t0, durata, m, v, dove, r):
    """Pianoforte col feltro, scuro."""
    f, t = float(_hz(m)), _t(durata + 1.0)
    y, mosso = np.zeros((len(t), 2)), 1 + .0012 * np.sin(2 * np.pi * .7 * t + r.uniform(0, 6))
    fase = 2 * np.pi * np.cumsum(mosso) / SR
    for k in range(1, 13):
        fk = f * k * np.sqrt(1 + .0004 * k * k)
        if fk > 6500:
            break
        a, tau = k ** -1.45 * np.exp(-(k - 1) * (.42 - .22 * min(v, 1.2))), 1.7 / (1 + .38 * k) * (261 / f) ** .35
        e = a * (.75 * np.exp(-t / tau) + .25 * np.exp(-t / (tau * 3)))
        for c, dt in ((0, -.0006), (1, .0006)):
            y[:, c] += e * np.sin(fk * (1 + dt) * fase + r.uniform(0, 6.28))
    y = y * (1 - np.exp(-t / .003))[:, None] + .05 * (filtra(r.standard_normal(len(t)), "band", [180, 900]) * np.exp(-t / .012))[:, None]
    _posa(dove, _orli(y * v * np.where(t < durata, 1, np.exp(-(t - durata) / .15))[:, None], 0, .1), t0 + abs(r.normal(0, .003)))


def _chitarra(t0, durata, m, v, dove, r):
    f = float(_hz(m))
    P = int(SR / f)
    t = _t(durata + .5)
    lungo = int(len(t) * 1.12) + 100
    pizzico = r.uniform(-1, 1, P)
    pizzico = np.convolve(np.r_[pizzico, pizzico], np.ones(5) / 5, "same")[:P]
    pizzico = pizzico - np.roll(pizzico, max(1, int(P * .22)))
    ex, a, s, g = np.zeros(lungo), np.zeros(P + 3), .17, .9962 ** (220 / f)
    ex[:P] = pizzico - pizzico.mean()
    a[0], a[P], a[P + 1], a[P + 2] = 1, -g * s, -g * (1 - 2 * s), -g * s
    y = lfilter([1], a, ex)
    vib = 7 * np.sin(2 * np.pi * 5.1 * t) * np.clip((t - .28) / .3, 0, 1)
    y = np.interp(np.cumsum(f / (SR / (P + 1.0)) * 2 ** (vib / 1200)), np.arange(lungo), y)
    y = y + sum(k * filtra(y, "band", [c * .9, c * 1.1], 1) for c, k in ((118, .5), (215, .5), (410, .3)))
    y = filtra(y, "low", 1900 + 1900 * min(v, 1.2), 1) * np.where(t < durata, 1, np.exp(-(t - durata) / .12))
    _posa(dove, _orli(y / (np.sqrt(np.mean(y[:SR // 5] ** 2)) + 1e-9) * .3 * v, .0015, .02), t0 + abs(r.normal(0, .004)))


def _808(t0, durata, m, v, dove, r, prima=None):
    t = _t(durata + .02)
    p = np.full(len(t), float(m))
    if prima is not None:
        p += (prima - m) * (1 - np.clip(t / .07, 0, 1) ** .7)
    w = 2 * np.pi * np.cumsum(_hz(p) * (1 + (1.0 * np.exp(-t / .011) if prima is None else 0))) / SR
    x = np.sin(w) * np.exp(-t / 1.15)
    y = .74 * np.tanh(1.5 * x) + .38 * filtra(np.tanh(4 * x + .35) - np.tanh(.35), "band", [90, 1300], 1)
    _posa(dove, _orli(y, .002, .015), t0, v)


def _flauto(t0, durata, m, v, dove, r, prima=None):
    t = _t(durata + .12)
    p = np.full(len(t), float(m)) + (0 if prima is None else (prima - m) * np.exp(-t / .016))
    vib = np.sin(2 * np.pi * 4.7 * t) * np.clip((t - .25) / .5, 0, 1)
    w = 2 * np.pi * np.cumsum(_hz(p + .16 * vib)) / SR
    y = np.sin(w) + .28 * np.sin(2 * w + .5) + .13 * np.sin(3 * w) + .04 * np.sin(4 * w) + .07 * filtra(r.standard_normal(len(t)), "band", [900, 3200], 1)
    e = (1 - np.exp(-t / (.035 if prima is None else .012))) * np.where(t < durata, 1, np.exp(-(t - durata) / .025)) * (1 + .1 * vib)
    _posa(dove, _orli(y * e, 0, .02), t0, .6 * v, .1)


_NOTE = {"synth": (_synth, 1.1, .16), "pad": (_pad, 1.8, .25), "rhodes": (_rhodes, 1.2, .14), "piano": (_piano, 2.2, .22), "chitarra": (_chitarra, 1.4, .18),  # it
         "808": (_808, 0, 0), "flauto": (_flauto, 1.8, .25), "organo": (None, 2.2, .42), "archi": (None, 1.9, .42)}  # it
STRUMENTI = tuple(_NOTE)
# il nome che si usa → quello di dentro (che resta: decide anche il caso con cui suona, quindi il suono)
_ENGLISH = {"strings": "archi", "organ": "organo", "guitar": "chitarra", "flute": "flauto"}  # it
_REGISTRATION = {"soft": "raccolto", "bright": "chiaro", "full": "pieno"}  # it
INSTRUMENTS = tuple(next((e for e, i in _ENGLISH.items() if i == s), s) for s in STRUMENTI)
_LEGATE = ("synth", "flauto", "808")


@_anche(strumento="instrument", parte="part", da="start", dinamica="dynamics", sala="room", quanti="players", corti="staccato",
        registro="registration")
def play(o, instrument: str, part: list, start: str | float = 0.0, dynamics: list | None = None, *, room: float | None = None,
         players: int | None = None, staccato: bool = False, tremolo: bool = False, registration: str = "full"):
    """La parte in audio stereo: il primo campione è l'istante `start`. `dynamics`: [(movimento, 0-1)…], quanto cresce e cala.
    Archi: `staccato` (spiccato), `tremolo`, `players` esecutori per linea. Organo: `registration` soft, bright o full. `room`: quanto riverbero (0-1)."""
    strumento = _ENGLISH.get(instrument, instrument)
    if strumento not in _NOTE:
        raise ValueError(f"There is no “{instrument}”: {', '.join(INSTRUMENTS)}")
    if not part:
        raise ValueError("The part is empty: it needs notes")
    una, secondi, bagnato = _NOTE[strumento]
    tempo = _Tempo(o, start)
    # sotto zero non si va: le note prima di `da` sono un errore di conto, meglio dirlo
    if min(n[0] for n in part) < -1e-6:
        raise ValueError("A note starts before `start`: beats count from 0")

    def quando(b):
        return tempo(b) - tempo.inizio

    fine = max(float(quando(n[0] + n[1])) for n in part)
    lungo = int((fine + max(.8, secondi)) * SR)
    punti = sorted(dynamics or [(0, .7)])
    dove_t, quanto_v = [float(quando(p[0])) for p in punti], [float(np.clip(p[1], 0, 1)) for p in punti]

    def spinta(t):
        return np.interp(t, dove_t, quanto_v)

    parte = sorted(part)
    r = np.random.default_rng(78)
    if strumento == "archi":  # it
        linee = _voci(parte)
        esecutori = players or max(3, min(7, int(2500 / max(1.0, fine * len(linee)))))
        x = _archi(linee, quando, lungo, spinta, esecutori, staccato, tremolo).astype(float)
    else:
        x = np.zeros((lungo, 2))
        voce = _organo(parte, registration) if strumento == "organo" else None
        for linea in (_voci(parte) if strumento in _LEGATE else [parte]):
            prima = None
            for i, (b, durata, m, v) in enumerate(linea):
                t0, t1 = float(quando(b)), float(quando(b + durata))
                lega = strumento in _LEGATE and prima is not None and abs(prima[0] - b) < 1e-3
                if voce:
                    voce(t0, t1 - t0, m, v, x)
                elif strumento in _LEGATE:
                    dopo = i + 1 < len(linea) and abs(linea[i + 1][0] - b - durata) < 1e-3
                    una(t0, t1 - t0 - (0 if dopo else .02), m, v, x, r, prima[1] if lega else None)
                else:
                    una(t0, max(.05, t1 - t0 - .02), m, v, x, r)
                prima = (b + durata, m)
        x *= 10 ** ((spinta(np.arange(lungo) / SR) - .7) * 20 / 20)[:, None]
    x /= max(1e-9, np.abs(x).max()) / .5
    quanta = bagnato if room is None else room
    return _orli(stanza(x, secondi, quanta) if quanta and secondi else x, 0, .05)


suona = play


# --- batteria e passaggi ------------------------------------------------------------------------------

def _cassa_b(r):
    t = _t(.32)
    x = np.sin(2 * np.pi * np.cumsum(50 + 190 * np.exp(-t / .011) + 60 * np.exp(-t / .045)) / SR) * np.exp(-t / .10)
    x = np.tanh(2.2 * x) / np.tanh(2.2) + .3 * filtra(r.standard_normal(len(t)), "band", [1800, 7000]) * np.exp(-t / .0035)
    return _orli(filtra(x, "high", 38), 0, .06)


def _rullante(r, alto=1.0):
    t = _t(.40)
    corpo = np.sin(2 * np.pi * np.cumsum(alto * (185 + 110 * np.exp(-t / .012))) / SR) * np.exp(-t / .055) + .5 * np.sin(2 * np.pi * alto * 331 * t) * np.exp(-t / .035)
    y = []
    for c in (0, 1):
        n = filtra(filtra(r.standard_normal(len(t)), "high", 1400 * alto), "low", 13000) * np.exp(-t / .085)
        mani = np.zeros(len(t))
        for d in (0, .009, .019, .028):
            k = int((d + .0015 * c) * SR)
            mani[k:] += np.exp(-t[:len(t) - k] / (.006 if d < .028 else .07))
        y.append(np.tanh(1.5 * (.9 * corpo + .38 * n + .55 * filtra(r.standard_normal(len(t)), "band", [900 * alto, 5200 * alto]) * mani)))
    return _orli(np.stack(y, 1), .0005, .06)


def _piatto(r, dura):
    t = _t(max(.05, dura * 5))
    x = sum(np.sign(np.sin(2 * np.pi * f * 1.27 * t + r.uniform(0, 6.28))) for f in (2051, 3068, 3691, 5230, 5402, 8007)) / 6
    x = filtra(filtra(x + .55 * r.standard_normal(len(t)), "high", 7200, 4), "low", 15000)
    return _orli(x * np.exp(-t / dura), .0004, .012)


def _rim(r):
    t = _t(.12)
    return _orli(filtra(np.sin(2 * np.pi * 810 * t) + .6 * np.sin(2 * np.pi * 1720 * t) + .3 * r.standard_normal(len(t)), "high", 500) * np.exp(-t / .016), 0, .02)


def _crash(r, dura=2.4):
    t, y = _t(dura), []
    for _ in (0, 1):
        x = filtra(filtra(r.standard_normal(len(t)), "high", 2800), "low", 14500)
        y.append(x * (.55 * np.exp(-t / .09) + .6 * np.exp(-t / (dura / 4.2))))
    return _orli(np.stack(y, 1), .001, .1)


_COLPI = {"cassa": (_cassa_b, .62, 0), "rullante": (_rullante, .40, 0), "charleston": (lambda r: _piatto(r, .022), .17, .14),  # it
          "aperto": (lambda r: _piatto(r, .13), .14, -.25), "rim": (_rim, .10, .5), "crash": (_crash, .16, 0)}  # it
# il nome che si usa → quello di dentro (che resta: decide anche il caso con cui suona, quindi il suono)
_LANES = {"kick": "cassa", "snare": "rullante", "hihat": "charleston", "open": "aperto", "rim": "rim", "crash": "crash"}  # it


@_anche(schema="pattern", da="start", battute="bars")
def drums(o, pattern: dict[str, str], start: str | float = 0.0, bars: int = 1, swing: float = 0.0):
    """`pattern`: {"kick": "x...x...|x.....x.", "snare": "....x...", "hihat": "x.x.x.x5"}: ogni segno è un sedicesimo, «x» forte, 1-9 più piano, «r» rullata, «.» niente.
    Si ripete finché durano le `bars`. Pezzi: kick, snare, hihat, open, rim, crash. `swing` 0-0.3."""
    if sbagliati := {nome for nome in pattern if _LANES.get(nome, nome) not in _COLPI}:
        raise ValueError(f"There is no “{sbagliati.pop()}”: {', '.join(_LANES)}")
    tempo, per = _Tempo(o, start), int(o.project["timeSignature"][0])
    x = np.zeros((int((float(tempo(bars * per)) - tempo.inizio + 1.5) * SR), 2))
    for chiave, riga in pattern.items():
        nome = _LANES.get(chiave, chiave)
        fai, forte, lato = _COLPI[nome]
        r = np.random.default_rng(zlib.crc32(nome.encode()))
        varianti, segni = [fai(r) for _ in range(4)], riga.replace("|", "").replace(" ", "")
        for i in range(bars * per * 4):
            c = segni[i % len(segni)] if segni else "."
            if c in ".-":
                continue
            if c not in "xXr123456789":
                raise ValueError(f"“{c}” in the “{chiave}” pattern isn’t understood: x, 1-9, r or a dot")
            v = 1.0 if c in "xX" else .6 if c == "r" else int(c) / 10
            for k in range(3 if c == "r" else 1):
                t = float(tempo((i + k / 3) / 4 + (swing / 4 if i % 2 else 0))) - tempo.inizio
                _posa(x, varianti[(i + k) % 4], t, forte * (v + .15 * k * (c == "r")) * r.uniform(.94, 1.04), lato)
    return x


batteria = drums


@_anche(fino_a="until", movimenti="beats", nota="note")
def riser(o, until: str | float, beats: float = 8, note: str | None = None):
    """Una salita di tensione che finisce esatta su `until`. `note` (es. «D4») aggiunge un accordo che scivola in su. Restituisce (audio, inizio in secondi)."""
    fine = o.seconds(until) if isinstance(until, str) else float(until)
    tempo = _Tempo(o, fine)
    inizio = max(0.0, float(tempo(-beats)))
    n, r = int((fine - inizio - .05) * SR), np.random.default_rng(3)
    if n < SR // 4:
        raise ValueError("There’s no room for a riser before that point")
    u = np.arange(n) / n
    # il rumore si apre: fasce sempre più alte che entrano una dopo l'altra
    x, bianco = np.zeros((n, 2)), r.standard_normal((n, 2))
    for k, c in enumerate(np.geomspace(400, 9000, 8)):
        x += filtra(bianco, "band", [c * .75, c * 1.33]) * np.exp(-.5 * ((u - (k + .6) / 8) / .16) ** 2)[:, None]
    x = x / (np.abs(x).max() + 1e-9) * (10 ** ((-34 + 34 * u ** .8) / 20))[:, None] + .10 * filtra(r.standard_normal((n, 2)), "high", 6000) * (u ** 4)[:, None]
    if note:
        for j, (g, forte) in enumerate(((0, 1), (7, .8), (12, .9))):
            for cent in (-9, 0, 9):
                passo = _hz(pitch(note) + g + 12 * np.clip((u - .5) / .5, 0, 1) ** 2.6 + cent / 100) / SR
                s = _sega(np.cumsum(passo) + r.uniform(), passo) * forte * (10 ** ((-32 + 30 * u ** .75) / 20)) * .22
                x += (filtra(s, "low", 1200) * (1 - u) + filtra(s, "low", 7000) * u)[:, None] * ([.8, .5], [.5, .8], [.65, .65])[(j + (cent > 0)) % 3]
    for k in range(int(beats)):
        for j in range(1 if k < beats / 2 else 2 if k < beats * .75 else 4):
            passi = 1 if k < beats / 2 else 2 if k < beats * .75 else 4
            q = (k + j / passi) / beats
            t = float(tempo(-beats + k + j / passi)) - inizio
            if q >= .4 and t >= 0:
                _posa(x, _rullante(r, 1 + .7 * q)[:SR // 6], t, 10 ** ((-26 + 16 * q) / 20))
    return _orli(stanza(x, 1.1, .2), .01, .02), inizio


salita = riser


@_anche(dove="at", nota="note")
def impact(o, at: str | float, note: str | None = None):
    """Il colpo che apre un ritornello: piatto, cassa e un basso profondo su `note` (es. «F#1»). Restituisce (audio, inizio in secondi)."""
    r, x = np.random.default_rng(9), np.zeros((int(3.5 * SR), 2))
    _posa(x, _cassa_b(r), 0, .7)
    _posa(x, _crash(r, 3.2), 0, .22)
    _808(0, 2.2, pitch(note) if note else 30, .55, x, r)
    return stanza(x, 1.8, .12), (o.seconds(at) if isinstance(at, str) else float(at))


botto = impact


# --- nel brano ----------------------------------------------------------------------------------------

def _k(x):
    y = lfilter([1.53512485958697, -2.69169618940638, 1.19839281085285], [1, -1.69065929318241, .73248077421585], x, axis=0)
    return lfilter([1, -2, 1], [1, -1.99004745483398, .99007225036621], y, axis=0)


def loudness(x) -> float:
    """Il volume che si percepisce (LUFS): contano solo i momenti in cui suona."""
    if len(x) < SR // 10:
        return -120.0
    e = (_k(np.asarray(x, float)) ** 2).sum(1)
    n = SR // 10
    p = np.array([e[i:i + 4 * n].mean() for i in range(0, max(1, len(e) - 4 * n + 1), n)])
    p = p[p > 1e-7]
    if not len(p):
        return -120.0
    p = p[p > p.mean() / 10]
    return round(float(-.691 + 10 * np.log10(p.mean())), 1)


forte = loudness


@_anche(nome="name", da="start", sotto="below", ruolo="role", voce_libera="duck")
def place(o, name: str, audio, start: str | float = 0.0, below: float = 7.0, role: str = "other", duck: float = 2.0) -> str:
    """Scrive il suono in una traccia nuova, `below` LU sotto a ciò che suona in quel tratto, e dice com'è venuto.
    `duck`: di quanti dB si scansa mentre la voce canta (0 = mai). Una parte in primo piano: 3-4; un accompagnamento: 6-9; un tappeto: 10-12."""
    x = np.asarray(audio, float)
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    inizio = o.seconds(start) if isinstance(start, str) else float(start)
    if not np.isfinite(x).all() or np.abs(x).max() < 1e-6:
        raise ValueError("The sound is empty or broken: check the code before placing it in the song")
    fine = min(inizio + len(x) / SR, float(o.project["duration"]))
    brano = np.asarray(o.audio(None, inizio, fine), float) if fine - inizio > .5 and o.tracks() else np.zeros((0, 2))
    if role not in ("bass", "drums"):
        x = filtra(x, "high", 60)
    if duck and brano.shape[0] and (canta := o.tracks("vocals")):
        v = sum(np.asarray(o.audio(t["id"], inizio, fine), float).mean(1) for t in canta)
        n = SR // 50
        e = 10 * np.log10(np.array([np.mean(v[i:i + n] ** 2) for i in range(0, len(v), n)]) + 1e-9)
        c = gaussian_filter1d(maximum_filter1d(np.clip((e + 38) / 8, 0, 1), 9), 6)
        x[:len(v)] *= 10 ** (-duck * np.interp(np.arange(min(len(x), len(v))) / n, np.arange(len(c)), c) / 20)[:, None]
    sua, resto = forte(x), forte(brano)
    bersaglio = (resto - below) if resto > -60 else -18.0
    x *= 10 ** ((bersaglio - sua) / 20)
    picco = float(np.abs(x).max())
    if picco > .89:
        x *= .89 / picco
    n = SR // 10
    suona_ = np.array([np.abs(x[i:i + n]).max() for i in range(0, len(x), n)]) > .02 * np.abs(x).max()
    dentro = np.flatnonzero(suona_)
    buco = max((int(b - a) for a, b in zip(dentro, dentro[1:])), default=0) / 10
    o.new_track(name, x.astype(np.float32), inizio, role)
    return (f"“{name}” from bar {o.bar(inizio)} to {o.bar(min(fine, inizio + dentro[-1] / 10))}, {forte(x):g} LUFS"
            + (f", {resto - forte(x):.1f} below the rest" if resto > -60 else "")
            + f"; it plays for {100 * suona_.mean():.0f}% of the span, longest silence {buco:.1f} s"
            + (f"; peak {20 * np.log10(np.abs(x).max()):.1f} dB" if picco > .5 else "") + ".")


metti = place
altezza, note, accordi, stonate = pitch, notes, chords, off_key
