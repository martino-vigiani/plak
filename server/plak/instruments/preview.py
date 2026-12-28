"""Anteprime: una nota o una frase che mostra bene lo strumento, scelta per famiglia. Il wav che se ne fa resta in `cache/previews`."""
from __future__ import annotations

import numpy as np

from plak.core.models import Note

from . import catalog
from .nucleo import SR
from .render import render_notes

Riga = tuple[float, float, float, float]  # nota, inizio, durata in quarti, forza


def _corale(voci: list[tuple[int, ...]], durate: list[float], v: float = .78) -> list[Riga]:
    """Accordi a quattro parti; una nota tenuta fra due accordi non si ribatte."""
    t, inizi = 0.0, []
    for d in durate:
        inizi.append(t)
        t += d
    out = []
    for parte in range(len(voci[0])):
        i = 0
        while i < len(voci):
            j = i + 1
            while j < len(voci) and voci[j][parte] == voci[i][parte] and parte != len(voci[0]) - 1:
                j += 1
            out.append((voci[i][parte], inizi[i], sum(durate[i:j]) - .06, v))
            i = j
    return out


# basso, tenore, contralto, soprano, in Sol: un piccolo corale con cadenza
CORALE = _corale([(43, 59, 62, 67), (43, 59, 62, 67), (50, 57, 62, 66), (52, 55, 59, 67), (48, 55, 64, 69), (47, 55, 62, 71), (45, 57, 64, 72), (50, 57, 62, 71), (50, 54, 60, 69), (43, 55, 59, 67)],
                 [1, 1, 1, 1, 1, 1, 1, .5, .5, 3])
ACCORDI = _corale([(45, 57, 60, 64, 67), (41, 57, 60, 65, 69), (48, 55, 60, 64, 67), (43, 55, 59, 62, 67)], [2, 2, 2, 3], .7)
ARPEGGIO = [(n, i * .5, 1.2 if i < 14 else 3, .62 + .1 * (i % 4 == 0) + .02 * (i % 8)) for i, n in enumerate(
    (45, 52, 57, 60, 64, 60, 57, 52, 41, 48, 53, 57, 60, 57, 53, 48))] + [(48, 8, 3, .72), (55, 8, 3, .6), (64, 8, 3, .66), (72, 8, 3, .74)]
MELODIA = [(62, 0, .95, .7), (65, 1, .5, .72), (67, 1.5, .5, .74), (69, 2, 1.45, .82), (67, 3.5, .5, .72), (65, 4, .95, .74), (64, 5, .5, .68), (60, 5.5, .5, .66), (62, 6, 2.4, .76)]
STRIMPELLO = [(n, t + i * .035, d, f) for t, d, f, acc in ((0, 1.4, .75, (40, 47, 52, 55, 59, 64)), (1.5, .5, .6, (52, 55, 59, 64)), (2, 1.9, .72, (45, 52, 57, 60, 64)),
                                                           (4, 1.4, .75, (43, 50, 55, 59, 62, 67)), (5.5, .5, .6, (55, 59, 62, 67)), (6, 3, .74, (40, 47, 52, 55, 59, 64))) for i, n in enumerate(acc)]
RIFF_POTENTE = [(n, t, d, v) for t, d, v in ((0, .45, .9), (.5, .2, .7), (.75, .2, .7), (1, .9, .85)) for n in (40, 47, 52)] + [(n, t, d, .88) for t, d, b in ((2, .9, 43), (3, .9, 45), (4, 2.6, 40)) for n in (b, b + 7, b + 12)]
GIRO = [(33, 0, .7, .85), (33, .75, .2, .6), (40, 1, .45, .75), (43, 1.5, .4, .7), (45, 2, .9, .82), (43, 3, .4, .7), (40, 3.5, .4, .66), (29, 4, .7, .85), (36, 5, .45, .74), (41, 5.5, .4, .72), (31, 6, .7, .84), (35, 7, .4, .7), (33, 7.5, 1.8, .85)]
GIRO_808 = [(33, 0, 1.4, .95), (33, 1.75, .6, .8), (36, 2.5, 1, .85), (31, 4, 1.4, .95), (29, 5.5, 1.2, .85), (33, 7, 1.9, .95)]
ORIENTE = [(62, 0, .45, .78), (63, .5, .45, .66), (66, 1, .7, .8), (67, 1.75, .25, .62), (69, 2, .95, .84), (67, 3, .3, .66), (66, 3.33, .3, .64), (63, 3.66, .33, .62), (62, 4, .5, .74), (57, 4.5, .5, .66), (62, 5, 2.6, .8)]
PENTA = [(57, 0, .5, .74), (62, .5, .5, .7), (64, 1, .5, .72), (69, 1.5, 1, .84), (67, 2.5, .5, .7), (64, 3, .5, .7), (62, 3.5, .5, .68), (57, 4, 1, .74), (69, 5, 3, .8), (62, 5, 3, .66), (50, 5, 3, .7)]


def _groove(piatti: list[tuple[float, int, float]], cassa: list[float], rullante: list[float], extra: list[tuple[float, int, float]] = (), rull: int = 38) -> list[Riga]:
    return [(p, t, .2, v) for t, p, v in piatti] + [(36, t, .3, .92) for t in cassa] + [(rull, t, .3, .86) for t in rullante] + [(p, t, .4, v) for t, p, v in extra]


OTTAVI = [(i * .5, 42 if i % 8 != 7 else 46, .72 if i % 2 == 0 else .5) for i in range(16)]
GROOVE = {
    "drums.trap": _groove([(i * .25, 42, .68 if i % 2 == 0 else .48) for i in range(28)] + [(7 + i / 12, 42, .4 + .04 * i) for i in range(11)], [0, 1.75, 2.5, 4, 5.25, 5.75], [2, 6], [(7.5, 46, .6)]),
    "drums.808": _groove([(i * .25, 42, .66 if i % 2 == 0 else .44) for i in range(32)], [0, 1.5, 2.5, 4, 5.75, 6.5], [1, 3, 5, 7], [(3.5, 46, .6), (7, 39, .7), (2.75, 56, .5)]),
    "drums.909": _groove([(i + .5, 46, .7) for i in range(8)] + [(i * .25, 42, .42) for i in range(32) if i % 4 != 2], list(range(8)), [1, 3, 5, 7], [(7.75, 38, .5)]),
    "drums.house": _groove([(i + .5, 46, .72) for i in range(8)] + [(i * .25, 70, .4) for i in range(32)], list(range(8)), [1, 3, 5, 7], [(3.75, 37, .5), (6.75, 64, .6)], rull=39),
    "drums.lofi": _groove([(i * .5 + (.09 if i % 2 else 0), 42, .62 if i % 2 == 0 else .42) for i in range(16)], [0, 2.59, 4, 5.59, 6.5], [1, 3, 5, 7]),
    "drums.jazz": _groove([(i + s, 51, v) for i in range(0, 8) for s, v in (((0, .66),) if i % 2 == 0 else ((0, .74), (.67, .5)))], [0, 5.67], [3.67], [(1, 44, .6), (3, 44, .6), (5, 44, .6), (7, 44, .6), (6.67, 38, .4)]),
    "drums.brush": _groove([(i + s, 51, v) for i in range(0, 8) for s, v in (((0, .6),) if i % 2 == 0 else ((0, .68), (.67, .45)))], [0, 4], [1, 3, 5, 7]),
    "drums.percussion": [(p, t, .3, v) for t, p, v in [(i * .5, 70, .55 if i % 2 else .7) for i in range(16)] + [(0, 64, .85), (.75, 63, .6), (1, 62, .7), (1.5, 63, .8), (2, 64, .8), (3, 63, .85), (3.5, 63, .7), (4, 64, .85), (4.75, 60, .7),
                                                                             (5, 60, .8), (5.5, 61, .8), (6, 64, .85), (7, 63, .85), (7.5, 60, .7), (0, 36, .6), (4, 36, .6), (1, 75, .6), (3.5, 75, .6), (6, 54, .6), (7, 80, .5), (8, 81, .7)]],
    "drums.orchestra": [(36, 0, 1, .9), (57, 0, 2, .7), (38, 1, .2, .6), (38, 1.5, .2, .6), (38, 2, .2, .7), (38, 2.25, .2, .5), (38, 2.5, .2, .6), (36, 4, 1, .95), (49, 4, 3, .85)],
    "world.tabla": [(p, t, .4, v) for t, p, v in ((0, 72, .85), (.5, 65, .6), (.75, 67, .55), (1, 74, .8), (1.5, 74, .7), (2, 72, .85), (2.5, 60, .7), (3, 62, .7), (3.5, 60, .75), (4, 64, .85), (4.5, 65, .55), (4.75, 67, .5), (5, 50, .85), (5.5, 74, .75), (6, 72, .9))],
    "world.taiko": [(p, t, .6, v) for t, p, v in ((0, 36, .95), (.75, 36, .5), (1, 40, .7), (1.5, 40, .6), (2, 36, .9), (3, 43, .7), (3.25, 43, .55), (3.5, 43, .75), (4, 36, 1), (4, 31, .9))],
}
ROCK = _groove(OTTAVI, [0, 1.5, 2.5, 4, 5.5, 6.5], [1, 3, 5, 7], [(0, 49, .75), (7.5, 47, .75), (7.75, 45, .8), (8, 36, .95), (8, 49, .85)])


def _scegli(i) -> tuple[list[Riga], float]:
    """Frase in quarti e tempo in battiti al minuto."""
    sid, fam = i.id, i.family
    if sid.startswith("fx."):
        return [(60, 0, 8, .8)], 90
    if sid in GROOVE:
        return GROOVE[sid], {"drums.trap": 142, "drums.lofi": 82, "drums.jazz": 132, "drums.brush": 96, "drums.909": 128, "drums.house": 122, "world.taiko": 96}.get(sid, 100)
    if fam == "Batterie":
        return ROCK, 108
    if sid.startswith("organ.church") or fam == "Voci" or sid == "organ.reed" or sid.startswith("organ.ren"):  # it
        return (CORALE if i.polyphonic else MELODIA), 72 if fam == "Organi" else 66
    if fam == "Bassi":
        return (GIRO_808 if "808" in sid or sid == "bass.sub" else GIRO), 104 if "808" not in sid else 140
    if sid in ("guitar.electric.distortion", "guitar.electric.overdrive"):
        return RIFF_POTENTE, 116
    if fam == "Chitarre":
        return STRIMPELLO, 100
    if fam == "Dal mondo":  # it
        occidente = sid.split(".")[1] in ("hang", "kalimba", "mbira", "koto", "dantranh", "guzheng", "pipa", "erhu", "shakuhachi", "kora", "lyre", "glass", "wineglass", "charango", "ukulele", "mandolin", "banjo", "ocarina", "bagpipe", "shamisen", "balafon")
        return (PENTA if occidente and i.polyphonic else MELODIA if occidente else ORIENTE), 92
    if not i.polyphonic:
        return MELODIA, 88
    if sid.startswith("pad.") or sid in ("strings.ensemble", "strings.ensemble.slow", "strings.synth", "strings.tremolo", "brass.ensemble", "brass.horns", "winds.ensemble", "synth.supersaw", "synth.poly"):
        return ACCORDI, 80
    if fam in ("Archi", "Ottoni", "Fiati") and sid not in ("strings.harp", "strings.harp.concert", "strings.pizzicato"):  # it
        return MELODIA, 92
    return ARPEGGIO, 100


def frase(instrument_id: str, pitch: int = 60) -> tuple[list[Note], float]:
    """Note e durata della frase d'esempio, portata nell'ottava comoda più vicina a `pitch`."""
    i = catalog.get(instrument_id)
    righe, bpm = _scegli(i)
    kit = i.family == "Batterie" or instrument_id in GROOVE or instrument_id == "drums.percussion"
    sposta = 0
    if not kit:
        basso, alto = min(r[0] for r in righe), max(r[0] for r in righe)
        centro = (basso + alto) / 2
        quarto = (i.high - i.low) * .28  # il registro dove lo strumento canta, non i suoi estremi
        mira = min(max(pitch if i.family != "Bassi" else 38, i.low + quarto), i.high - quarto)
        candidati = [o for o in range(-60, 61, 12) if basso + o >= i.low and alto + o <= i.high]
        if candidati:
            sposta = min(candidati, key=lambda o: (abs(centro + o - mira), abs(o)))
        else:  # estensione corta: si centra di semitoni, il resto lo sistema la resa
            sposta = round((i.low + i.high) / 2 - centro)
    q = 60 / bpm
    note = [Note(pitch=int(min(127, max(0, n + sposta))), start=t * q, duration=max(.03, d * q), velocity=min(1.0, v)) for n, t, d, v in righe]
    return note, max(n.start + n.duration for n in note)


def preview(instrument_id: str, pitch: int = 60, phrase: bool = False) -> np.ndarray:
    """Audio stereo 48 kHz float32 pronto da ascoltare: volume uguale per tutti, mai oltre -1 dBFS."""
    i = catalog.get(instrument_id)
    if phrase:
        note, durata = frase(instrument_id, pitch)
    else:
        note, durata = [Note(pitch=int(pitch), start=0, duration=1.6, velocity=.8)], 1.6
    x = render_notes(instrument_id, note, durata)
    tetto = round((durata + (6 if i.family == "Organi" else 3.5)) * SR)
    if len(x) > tetto:
        x = x[:tetto].copy()
        x[-SR:] *= np.linspace(1, 0, SR, dtype=np.float32)[:, None] ** 2
    picco = float(np.abs(x).max()) if len(x) else 0.0
    if picco > .89:
        x = x * np.float32(.89 / picco)
    return x
