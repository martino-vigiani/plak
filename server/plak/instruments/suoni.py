"""Suoni sintetici: ricette del sintetizzatore e delle corde pizzicate, e la loro resa."""
from __future__ import annotations

import zlib

import numpy as np

from plak.core.models import Note

from . import nucleo as N
from .nucleo import SR

SENO, SEGA, QUADRA, TRIANGOLO, RUMORE = range(5)


def o(onda, livello=0.3, semi=0, cent=0, voci=1, largo=0, stereo=0.0, pw=0.5, pwm=0.0) -> tuple:
    return (onda, livello, semi, cent, voci, largo, stereo, pw, pwm)


def f(port, mod, indice, dec_i, livello, dec=0.0, sost_i=0.0, vel=1.0) -> tuple:
    return (port, mod, indice, dec_i, sost_i, livello, dec, vel)


BASE = dict(a=0.003, d=0.3, s=0.8, r=0.12, taglio=0, ris=0.0, env=0, fa=0.002, fd=0.3, fs=0.2, fr=0.2, key=0.4, velf=1.2, poli=24,
            drive=0, lfo_hz=5, vib=0, lfo_filtro=0, trem=0, lfo_ritardo=0.3, glide=0, p_semi=0, p_dec=0.03, click=0, passa_alto=18, velamp=0.7, sfasa=0)

# chorus: profondità del chorus finale (0 = niente). mono: una nota alla volta, con legato.
PATCH: dict[str, dict] = {
    # bassi
    "bass.808": dict(osc=[o(SENO, .62)], a=.001, d=2.6, s=0, r=.09, p_semi=14, p_dec=.018, drive=.22, taglio=2600, velf=.6, key=0, click=.12, glide=.09, mono=1, passa_alto=20),
    "bass.808.dist": dict(osc=[o(SENO, .75), o(TRIANGOLO, .15)], a=.001, d=2.2, s=.1, r=.08, p_semi=12, p_dec=.02, drive=.85, taglio=3800, velf=.8, key=0, click=.2, glide=.09, mono=1, passa_alto=22),
    "bass.sub": dict(osc=[o(SENO, .6), o(TRIANGOLO, .1)], a=.006, d=.5, s=.95, r=.07, mono=1, glide=0),
    "bass.analog": dict(osc=[o(SEGA, .3, 0, -2.5), o(QUADRA, .22, 0, 2.5, pw=.45), o(SENO, .24)], d=.5, s=.65, r=.09, taglio=260, ris=.28, env=2.6, fd=.32, fs=.18, drive=.18, mono=1),
    "bass.acid": dict(osc=[o(SEGA, .42)], a=.002, d=.5, s=.6, r=.04, taglio=240, ris=.86, env=3.3, fd=.2, fs=.05, velf=2, drive=.35, mono=1, glide=.07, poli=24),
    "bass.reese": dict(osc=[o(SEGA, .3, 0, 0, 3, 34, .5), o(SEGA, .2, 0, 0, 2, 22, .25), o(SENO, .24)], a=.01, d=.5, s=.9, r=.12, taglio=620, ris=.2, lfo_hz=.35, lfo_filtro=.7, lfo_ritardo=0, drive=.25, mono=1, glide=.06, sfasa=1),
    "bass.house": dict(osc=[o(QUADRA, .3, pw=.5), o(SENO, .3)], a=.001, d=.28, s=.25, r=.06, taglio=420, ris=.2, env=2.4, fd=.13, fs=0, drive=.12, mono=1),
    "bass.fm": dict(fm=[f(1, 1, 2.8, .28, .42, 0, .25), f(1, 3, .9, .08, .14, .5)], osc=[o(SENO, .16)], d=.8, s=.55, r=.08, taglio=5200, velf=1.6, mono=1),
    "bass.growl": dict(osc=[o(SEGA, .3, 0, -5), o(QUADRA, .24, 0, 5, pw=.3, pwm=.6), o(SENO, .22)], a=.004, d=.4, s=.9, r=.06, taglio=520, ris=.62, lfo_hz=6, lfo_filtro=1.6, lfo_ritardo=0, drive=.6, mono=1),
    # solisti
    "lead.saw": dict(osc=[o(SEGA, .32, 0, 0, 2, 14, .3), o(SEGA, .16, -12)], d=.4, s=.85, r=.14, taglio=3200, ris=.15, env=1.2, vib=9, mono=1, glide=.06, chorus=.15),
    "lead.square": dict(osc=[o(QUADRA, .3, pw=.5, pwm=.1), o(QUADRA, .14, 12, 6, pw=.4)], d=.3, s=.85, r=.12, taglio=4200, ris=.1, env=.8, vib=10, mono=1, glide=.05),
    "lead.supersaw": dict(osc=[o(SEGA, .42, 0, 0, 7, 46, .85), o(SEGA, .2, 12, 0, 5, 38, .85)], a=.004, d=.5, s=.85, r=.22, taglio=9500, ris=.05, env=.6, sfasa=1, passa_alto=110),
    "lead.moog": dict(osc=[o(SEGA, .28, 0, -4), o(SEGA, .24, 0, 4.5), o(QUADRA, .16, -12, 0, pw=.35)], d=.5, s=.8, r=.12, taglio=900, ris=.42, env=2, fd=.5, fs=.4, drive=.22, vib=12, mono=1, glide=.09),
    "lead.sine": dict(osc=[o(SENO, .45), o(TRIANGOLO, .06, 12)], a=.02, d=.4, s=.9, r=.12, vib=16, mono=1, glide=.09),
    "lead.theremin": dict(osc=[o(SENO, .42), o(SENO, .07, 12), o(SENO, .03, 19)], a=.09, d=.4, s=1, r=.2, vib=34, lfo_hz=5.8, lfo_ritardo=.25, mono=1, glide=.22),
    "lead.chip": dict(osc=[o(QUADRA, .3, pw=.25)], a=.001, d=.3, s=.7, r=.02, velamp=.5, vib=8, mono=1),
    "lead.chip.tri": dict(osc=[o(TRIANGOLO, .5)], a=.001, d=.3, s=.9, r=.02, velamp=.4),
    "lead.hoover": dict(osc=[o(SEGA, .26, 0, 0, 5, 60, .7), o(QUADRA, .22, -12, 0, 2, 30, .4, .4, .8), o(SEGA, .16, 7)], a=.012, d=.5, s=.9, r=.18, p_semi=-7, p_dec=.06, taglio=5200, ris=.2, lfo_hz=4.4, vib=8, drive=.2, mono=1, glide=.06, sfasa=1),
    # accordi e pizzicati
    "synth.supersaw": dict(osc=[o(SEGA, .42, 0, 0, 9, 42, .95), o(SEGA, .16, -12, 0, 3, 18, .5)], a=.01, d=.6, s=.85, r=.35, taglio=7600, env=.5, sfasa=1, passa_alto=90, chorus=.15),
    "synth.stab": dict(osc=[o(SEGA, .32, 0, -1.5, 5, 26, .7), o(QUADRA, .16, 0, 3, pw=.4)], a=.002, d=.22, s=.1, r=.16, taglio=900, ris=.3, env=3.2, fd=.18, fs=0, sfasa=1, passa_alto=80),
    "synth.brass": dict(osc=[o(SEGA, .3, 0, 3, 3, 14, .5), o(SEGA, .22, 0, -4)], a=.035, d=.5, s=.8, r=.18, taglio=700, ris=.12, env=2.6, fa=.06, fd=.5, fs=.55, chorus=.3, sfasa=1),
    "synth.poly": dict(osc=[o(SEGA, .26, 0, 5), o(QUADRA, .22, 0, -5, pw=.5, pwm=.5)], a=.004, d=.7, s=.6, r=.3, taglio=1700, ris=.2, env=1.8, fd=.6, fs=.3, lfo_hz=.6, lfo_ritardo=0, chorus=.45, sfasa=1),
    "pluck.supersaw": dict(osc=[o(SEGA, .42, 0, 0, 7, 32, .9), o(SEGA, .14, 12, 0, 3, 20, .8)], a=.001, d=.42, s=0, r=.3, taglio=500, env=4.4, fd=.18, fs=0, sfasa=1, passa_alto=110),
    "pluck.soft": dict(osc=[o(TRIANGOLO, .42), o(SENO, .18, 12)], a=.002, d=.5, s=0, r=.35, taglio=1800, env=1.8, fd=.16, fs=0, chorus=.2),
    "pluck.square": dict(osc=[o(QUADRA, .3, pw=.5), o(QUADRA, .14, 12, 4, pw=.3)], a=.001, d=.35, s=0, r=.2, taglio=700, ris=.3, env=3.4, fd=.13, fs=0),
    "pluck.glass": dict(fm=[f(1, 3.5, 1.4, .12, .3, .8), f(2, 5.01, .8, .05, .1, .35)], a=.001, d=2, s=0, r=.5, chorus=.2),
    "synth.arp": dict(osc=[o(SEGA, .3, 0, 2), o(QUADRA, .12, -12, -2, pw=.4)], a=.001, d=.2, s=.15, r=.09, taglio=1100, ris=.45, env=2.4, fd=.12, fs=0, chorus=.2),
    # tappeti
    "pad.warm": dict(osc=[o(SEGA, .26, 0, 0, 4, 18, .8), o(TRIANGOLO, .13, -12, 0)], a=.55, d=1, s=.9, r=1.4, taglio=950, env=.9, fa=1.2, fd=2, fs=.7, lfo_hz=.18, lfo_filtro=.35, lfo_ritardo=0, chorus=.5, sfasa=1),
    "pad.strings": dict(osc=[o(SEGA, .3, 0, 0, 5, 20, .9), o(SEGA, .18, 12, 0, 3, 16, .8)], a=.28, d=.8, s=.92, r=.8, taglio=3600, env=.4, fa=.4, passa_alto=140, chorus=.7, sfasa=1),
    "pad.glass": dict(fm=[f(1, 2, .5, 3, .2, 0, .5), f(2, 3.005, .4, 4, .1, 0, .5), f(4, 1.003, .3, 2, .05, 0, .3)], osc=[o(TRIANGOLO, .12, 0, 5, 3, 14, .9)], a=.6, d=1, s=.9, r=1.8, trem=.12, lfo_hz=3.1, chorus=.5, sfasa=1),
    "pad.dark": dict(osc=[o(SEGA, .28, 0, 0, 5, 24, .9), o(QUADRA, .11, -12, 0, 2, 12, .5, .4, .5), o(SENO, .16)], a=.8, d=1, s=.95, r=1.8, taglio=380, ris=.18, env=.7, fa=2, fs=.8, lfo_hz=.13, lfo_filtro=.6, lfo_ritardo=0, chorus=.4, sfasa=1),
    "pad.sweep": dict(osc=[o(SEGA, .32, 0, 0, 7, 30, .95), o(SEGA, .14, 7, 0, 3, 18, .8)], a=.4, d=1, s=.95, r=1.5, taglio=300, ris=.35, env=4, fa=3.5, fd=4, fs=.4, chorus=.3, sfasa=1),
    "pad.air": dict(osc=[o(TRIANGOLO, .26, 0, 0, 5, 22, .9), o(RUMORE, .05, stereo=1), o(SENO, .1, 12, 0, 3, 18, .9)], a=.7, d=1, s=.95, r=2, taglio=2800, lfo_hz=.2, lfo_filtro=.5, lfo_ritardo=0, chorus=.6, passa_alto=150, sfasa=1),
    "pad.lofi": dict(osc=[o(SEGA, .24, 0, 0, 3, 16, .5), o(TRIANGOLO, .24)], a=.12, d=1, s=.8, r=.7, taglio=900, env=.5, vib=14, lfo_hz=.9, lfo_ritardo=0, chorus=.5, drive=.12, sfasa=1),
    # tastiere FM e campane
    "keys.dx": dict(fm=[f(1, 1, 1.15, 1.1, .32, 2.6, .12, 1.3), f(1, 14, .62, .07, .12, .5, 0, 1.6), f(1.003, 1, .7, .8, .16, 1.9, .1)], a=.001, d=6, s=0, r=.18, velamp=.75, chorus=.35),
    "keys.fm.soft": dict(fm=[f(1, 1, .8, 1.4, .36, 3, .1), f(1, 7, .25, .1, .1, .7, 0, 1.6)], a=.002, d=6, s=0, r=.25, chorus=.4),
    "keys.house.organ": dict(fm=[f(1, 2, 1.1, .12, .3, 0, .45), f(2, 1, .4, .1, .12, 0, .3), f(.5, 1, .3, .1, .16, 0, .3)], a=.001, d=.4, s=.75, r=.06),
    "bell.fm": dict(fm=[f(1, 1.4, 3.2, 1.8, .22, 2.6, .05), f(2, 2.76, 1.4, .8, .09, 1.2), f(1.002, 3.51, 1, .3, .1, 1.8)], a=.001, d=9, s=0, r=1.6, chorus=.15),
    "bell.church": dict(fm=[f(.5, 1.2, .5, 4, .14, 7, .3), f(1, 1.51, 1.3, 1.6, .15, 4, .1), f(2.4, 1.5, .8, .6, .07, 1.4), f(1.2, 2.67, .7, 1, .09, 2.6)], a=.001, d=14, s=0, r=5, velamp=.8),
    # fiati che nessuna libreria libera copre: canna con anima di soffio. Vibrato e attacco del duduk vengono da due registrazioni vere (±35 cent, 5 Hz, si parte quasi intonati)
    "world.duduk": dict(osc=[o(QUADRA, .30, pw=.44, pwm=.06), o(SENO, .20), o(RUMORE, .012, stereo=.2)], a=.075, d=.35, s=.9, r=.13, taglio=1150, ris=.12, env=.55, fa=.12, fd=.4, fs=.75,
                        key=.55, velf=1.1, vib=34, lfo_hz=5, lfo_ritardo=.4, trem=.06, p_semi=-.2, p_dec=.05, mono=1, glide=.055, passa_alto=120, drive=.12),
    "world.ney": dict(osc=[o(TRIANGOLO, .34), o(SENO, .14, 12), o(RUMORE, .055, stereo=.25)], fm=[f(1, 1, .35, .5, .05, 0, .5)], a=.09, d=.3, s=.92, r=.16, taglio=2600, ris=.1, env=.5, fa=.1,
                      fs=.7, vib=28, lfo_hz=4.7, lfo_ritardo=.35, trem=.1, p_semi=-.3, p_dec=.06, mono=1, glide=.07, passa_alto=160),
    "bell.crystal": dict(fm=[f(2, 5.02, 1.3, .3, .17, 1.4), f(4, 3.01, .7, .15, .08, .7), f(1, 7.01, .35, .4, .15, 2)], a=.001, d=6, s=0, r=1.3, chorus=.3),
}

CORPO_LIUTO = ([105, 210, 330, 520, 900, 1900], [9, 11, 9, 7, 4, 2.2], [.9, .8, .6, .5, .35, .22])
# misurato su registrazioni vere a corde libere: il guscio dà poco sotto i 150 Hz e molto fra 400 e 1500
CORPO_OUD = ([150, 240, 380, 620, 1150, 2300], [7, 8, 7, 6, 4, 2.5], [.6, .9, .8, .8, .7, .5])
CORPO_CHITARRA = ([98, 200, 280, 410, 760, 2300], [14, 14, 12, 9, 5, 2], [1, .9, .5, .45, .3, .18])
CORPO_PELLE = ([260, 380, 620, 1050, 1900, 3100], [6, 6, 5, 4, 3, 2], [.8, .9, .8, .6, .4, .25])
CORPO_ZUCCA = ([120, 240, 420, 800, 1600, 3000], [8, 8, 7, 5, 3, 2], [.7, .8, .6, .5, .5, .3])

CORDE: dict[str, dict] = {
    "world.oud": dict(t60=4.8, t60_alto=.8, punto=.1, morbido=13000, corde=2, scorda=5, corpo=CORPO_OUD, secco=.45, pizz_rumore=.6, ril=.35, larghezza=.35),
    "world.bouzouki": dict(t60=3.4, t60_alto=.5, punto=.12, morbido=7500, corde=2, scorda=7, ottava=.35, corpo=CORPO_CHITARRA, secco=.45, pizz_rumore=.5, ril=.3, larghezza=.5),
    "world.saz": dict(t60=3, t60_alto=.42, punto=.08, morbido=8500, corde=3, scorda=9, ottava=.25, corpo=CORPO_ZUCCA, secco=.5, pizz_rumore=.6, ril=.3, larghezza=.5),
    "world.pipa": dict(t60=1.7, t60_alto=.3, punto=.09, morbido=9000, corde=1, scorda=0, corpo=CORPO_LIUTO, secco=.55, pizz_rumore=.8, ril=.2, larghezza=.2),
    "world.guzheng": dict(t60=5.2, t60_alto=.7, punto=.1, morbido=8000, corde=1, scorda=0, corpo=CORPO_ZUCCA, secco=.5, pizz_rumore=.35, ril=1.2, larghezza=.3, simp=.6),
    "world.santur": dict(t60=4.6, t60_alto=.8, punto=.18, morbido=6500, corde=3, scorda=7, corpo=CORPO_CHITARRA, secco=.5, pizz_rumore=.25, ril=2.5, larghezza=.7, simp=.4),
    "world.kora": dict(t60=2.8, t60_alto=.3, punto=.22, morbido=5000, corde=1, scorda=0, corpo=CORPO_ZUCCA, secco=.4, pizz_rumore=.3, ril=.9, larghezza=.3, simp=.35),
    "world.sarod": dict(t60=3.2, t60_alto=.4, punto=.1, morbido=7000, corde=1, scorda=0, ronzio=.25, corpo=CORPO_PELLE, secco=.4, pizz_rumore=.5, ril=.6, larghezza=.4, simp=1),
    "world.tanpura": dict(t60=9, t60_alto=1.6, punto=.4, morbido=3500, corde=2, scorda=3, ronzio=.85, corpo=CORPO_ZUCCA, secco=.7, pizz_rumore=.1, ril=4, larghezza=.6, simp=.5),
    "world.charango": dict(t60=1.5, t60_alto=.24, punto=.15, morbido=6500, corde=2, scorda=5, ottava=.15, corpo=([220, 390, 560, 830, 1500, 2800], [12, 12, 10, 7, 4, 2], [.8, .8, .5, .4, .3, .2]), secco=.45, pizz_rumore=.3, ril=.2, larghezza=.5),
}


def _patch(nome: str, brill: float, att: float, ril: float, glide: float | None, drive: float | None) -> tuple[np.ndarray, dict]:
    d = {**BASE, **PATCH[nome]}
    p = np.zeros(1, N.PATCH)
    for i, x in enumerate(d.get("osc", [])):
        p["osc"][0, i] = x
    for i, x in enumerate(d.get("fm", [])):
        x = list(x)
        x[2] *= 2 ** (brill * 1.2)
        p["fm"][0, i] = tuple(x)
    for k in N.PATCH.names[2:]:
        p[k] = d[k]
    p["a"], p["r"] = max(0.0008, d["a"] * att), max(0.01, d["r"] * ril)
    if d["taglio"]:
        p["taglio"] = min(20000, d["taglio"] * 2 ** (brill * 2.2))
    if glide is not None:
        p["glide"] = glide
    if drive is not None:
        p["drive"] = drive
    return p, d


def _seme(n: Note, i: int) -> int:
    return zlib.crc32(f"{n.pitch}:{round(n.start * 1000)}:{i}".encode()) | 1


def _note(note: list[Note], mono: bool, glide: float, trasponi: float) -> np.ndarray:
    ord_ = sorted(note, key=lambda n: (n.start, n.pitch))
    out = np.zeros(len(ord_), N.NOTA)
    for i, n in enumerate(ord_):
        fine, lega, da = n.start + n.duration, 0, n.pitch
        if mono and i:
            p = ord_[i - 1]
            if p.start + p.duration >= n.start - 0.03 and n.start - p.start > 0.02:
                lega, da = 1, p.pitch
        if mono:  # una voce alla volta: la nota nuova spegne la vecchia
            dopo = next((q.start for q in ord_[i + 1:i + 6] if q.start > n.start + 0.02), None)
            if dopo is not None:
                fine = min(fine, dopo)
        out[i] = (max(0, round(n.start * SR)), max(48, round((fine - n.start) * SR)), n.pitch + trasponi, da + trasponi, n.velocity, 0, _seme(n, i), lega)
    return out


def chorus(x: np.ndarray, prof: float) -> np.ndarray:
    """Ensemble a tre linee modulate, stereo. Ritardi interpolati con un cubico."""
    if prof <= 0:
        return x
    n = len(x)
    t = np.arange(n, dtype=np.float64)
    pad = np.concatenate([np.zeros((1600, 2), np.float32), x, np.zeros((4, 2), np.float32)])
    out = x * (1 - 0.25 * prof)
    for i, (hz, ms, fase) in enumerate(((.53, 9.0, 0.0), (.71, 13.0, 2.1), (.37, 17.0, 4.2))):
        for c in (0, 1):
            d = (ms + 1.9 * np.sin(2 * np.pi * hz * t / SR + fase + c * 1.7)) * SR / 1000
            pos = t + 1600 - d
            k = pos.astype(np.int64)
            fr = (pos - k).astype(np.float32)
            y = pad[:, c if i else 1 - c]
            a, b, cc, e = y[k - 1], y[k], y[k + 1], y[k + 2]
            out[:, c] += 0.38 * prof * (b + 0.5 * fr * (cc - a + fr * (2 * a - 5 * b + 4 * cc - e + fr * (3 * (b - cc) + e - a))))
    return out


def synth(nome: str, note: list[Note], minimo: int, massimo: int | None = None, *, brillantezza=0.0, attacco=1.0, rilascio=1.0,
          glide: float | None = None, drive: float | None = None, trasponi: float = 0.0) -> np.ndarray:
    p, d = _patch(nome, brillantezza, attacco, rilascio, glide, drive)
    if not note:
        return np.zeros((minimo, 2), np.float32)
    x = N.sintetizzatore(p, _note(note, bool(d.get("mono")), float(p["glide"][0]), trasponi), minimo, massimo)
    return chorus(x, d.get("chorus", 0.0))


def corda(nome: str, note: list[Note], minimo: int, massimo: int | None = None, *, brillantezza=0.0, attacco=1.0, rilascio=1.0, trasponi: float = 0.0) -> np.ndarray:
    d = CORDE[nome]
    m = np.zeros(1, N.CORDA)
    for k in N.CORDA.names:
        if k in d:
            m[k] = d[k]
    m["corpo_f"][0], m["corpo_q"][0], m["corpo_g"][0] = d["corpo"]
    m["morbido"] *= 2 ** (brillantezza * 1.3) / max(0.3, attacco) ** 0.5
    m["ril"] *= rilascio
    if not note:
        return np.zeros((minimo, 2), np.float32)
    return N.corda(m, _note(note, False, 0, trasponi), minimo, massimo)
