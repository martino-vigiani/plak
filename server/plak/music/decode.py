"""Dalle attivazioni dei modelli alle note: segmentazione monofonica, polifonica e di batteria.

Le righe sono (inizio, fine, altezza, forza 0..1), come array (n, 4).
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter, uniform_filter1d

from . import onsets

EMPTY = np.zeros((0, 4))
DRUMS = (36, 38, 47, 42, 49)  # cassa, rullante, tom, hi-hat, piatti (ordine di ADTOF)


def _tuning(midi: np.ndarray, weight: np.ndarray) -> float:
    """Scarto dal temperato, in semitoni, creduto quanto è coerente: uno strumento accordato basso si corregge
    per intero, una voce che oscilla quasi per niente (su vocadito correggere sempre costava 0,04 di F1)."""
    if not len(midi) or weight.sum() <= 0:
        return 0.0
    mean = np.sum(weight * np.exp(2j * np.pi * midi)) / weight.sum()
    return float(abs(mean) ** 2 * np.angle(mean) / (2 * np.pi))


def _runs(values: np.ndarray) -> list[tuple[int, int, int]]:
    edges = np.flatnonzero(np.diff(values)) + 1
    starts = np.r_[0, edges]
    ends = np.r_[edges, len(values)]
    return [(int(a), int(b), int(values[a])) for a, b in zip(starts, ends)]


def _viterbi(midi: np.ndarray, voiced: np.ndarray, stay: float, spread: float, change: np.ndarray) -> np.ndarray:
    """Strada più probabile tra i semitoni (e il silenzio = -1), con costo per ogni cambio."""
    if not voiced.any():
        return np.full(len(midi), -1)
    low, high = int(np.floor(midi[voiced].min())) - 1, int(np.ceil(midi[voiced].max())) + 1
    states = np.arange(low, high + 1)
    cost = np.empty((len(midi), len(states) + 1))
    cost[:, :-1] = np.where(voiced[:, None], np.minimum(np.abs(midi[:, None] - states) / spread, 6.0) ** 1.5, 4.0)
    cost[:, -1] = np.where(voiced, 4.0, 0.0)
    total, back = cost[0].copy(), np.empty((len(midi), len(states) + 1), np.int32)
    here = np.arange(len(states) + 1)
    for t in range(1, len(midi)):
        best = int(total.argmin())
        jump = total[best] + stay * change[t]
        back[t] = np.where(total <= jump, here, best)
        total = np.minimum(total, jump) + cost[t]
    path = np.empty(len(midi), int)
    path[-1] = total.argmin()
    for t in range(len(midi) - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return np.where(path == len(states), -1, path + low)


def mono(audio: np.ndarray, raw: dict[str, np.ndarray], *, low: int, high: int, plucked: bool) -> np.ndarray:
    """Linea a una voce. `plucked`: corda pizzicata (l'attacco comanda); altrimenti canto e fiati."""
    t, hz, conf = raw["times"], raw["hz"], raw["confidence"]
    if len(t) < 3:
        return EMPTY
    db = raw["db"]
    floor = np.percentile(db, 95) - 45
    voiced = (conf > 0.5) & (db > floor) & (hz > 0)
    voiced = median_filter(voiced.astype(np.uint8), 3).astype(bool)
    midi = 69 + 12 * np.log2(np.maximum(hz, 1) / 440)
    voiced &= (midi > low - 1.5) & (midi < high + 1.5)
    if not voiced.any():
        return EMPTY
    smooth = midi.copy()
    smooth[voiced] = median_filter(midi[voiced], 5)
    if not plucked:  # il vibrato oscilla a 5-7 Hz: si guarda la media su un ciclo
        smooth = _voiced_mean(smooth, voiced, 9)
    tuning = _tuning(smooth[voiced], conf[voiced])
    frame = float(np.median(np.diff(t)))

    x = onsets.mono(audio)
    env = onsets.flux(x, 40 if plucked else 80, 5000)
    peaks = onsets.pick(env, 0.05 if plucked else 0.06, 0.06)
    attack = np.zeros(len(t), bool)
    where = np.clip(np.searchsorted(t, peaks * 0.01), 0, len(t) - 1)
    attack[where] = True
    near = maximum_filter1d(attack.astype(np.uint8), 5).astype(bool)
    change = np.where(near, 0.45, 1.0)
    path = _viterbi(smooth - tuning, voiced, 7.0 if plucked else 9.0, 0.45, change)

    rows = []
    strong = np.percentile(env[peaks], 50) if len(peaks) else 0
    power = _level(x)
    for a, b, pitch in _runs(path):
        if pitch < 0:
            continue
        begin, end = t[a] - frame / 2, t[b - 1] + frame / 2
        cuts = [begin]
        for p in peaks:
            at = p * 0.01
            if begin + 0.07 < at < end - 0.05 and _restarts(power, p, 1.5 if plucked else 5.0, env[p] > strong * (0.5 if plucked else 1.1)):
                cuts.append(at)
        for i, (s, e) in enumerate(zip(cuts, cuts[1:] + [end])):
            # l'attacco vero è il picco di flusso vicino, non il primo fotogramma intonato
            close = peaks[np.abs(peaks * 0.01 - s) < (0.07 if plucked else 0.05)] if len(peaks) else []
            start = s if not len(close) else 0.01 * close[np.argmax(env[close])]
            rows.append([max(0.0, start), e, pitch, 0.0])
    rows.sort()
    for x1, x2 in zip(rows, rows[1:]):
        x1[1] = min(x1[1], x2[0])
    rows = [r for r in rows if r[1] - r[0] >= (0.05 if plucked else 0.07)]
    return loudness(audio, np.array(rows).reshape(-1, 4))


def _voiced_mean(midi: np.ndarray, voiced: np.ndarray, size: int) -> np.ndarray:
    weight = uniform_filter1d(voiced.astype(float), size)
    mean = uniform_filter1d(np.where(voiced, midi, 0.0), size) / np.maximum(weight, 1e-6)
    # vicino a un salto la media mescola due note: lì resta il valore vero
    return np.where(voiced & (np.abs(mean - midi) < 0.8), mean, midi)


def _level(x: np.ndarray) -> np.ndarray:
    """Livello in dB ogni 10 ms su 20 ms."""
    n = len(x) // onsets.HOP + 1
    padded = np.pad(x, (onsets.HOP, 2 * onsets.HOP))
    csum = np.r_[0, np.cumsum(padded.astype(np.float64) ** 2)]
    at = np.arange(n) * onsets.HOP
    return 10 * np.log10((csum[at + 2 * onsets.HOP] - csum[at]) / (2 * onsets.HOP) + 1e-10)


def _restarts(power: np.ndarray, p: int, rise: float, strong: bool) -> bool:
    """Vero se lì la nota riparte: il livello risale dopo un avvallamento."""
    before = power[max(0, p - 5):p + 1].min()
    after = power[p:p + 6].max()
    return bool(after - before > rise and (strong or after - before > 2.5 * rise))


def loudness(audio: np.ndarray, rows: np.ndarray, low: float = 0.35, high: float = 0.98) -> np.ndarray:
    """Forza dal livello all'attacco, relativa al resto della traccia: 24 dB coprono la scala."""
    if not len(rows):
        return rows
    power = _level(onsets.mono(audio))
    peak = np.array([power[int(r[0] * 100):int(r[0] * 100) + 12].max(initial=-90) for r in rows])
    top = np.percentile(peak, 90)
    rows[:, 3] = np.clip(low + (high - 0.1 - low) * (1 + (peak - top) / 24), low, high)
    return rows


def poly(raw: dict[str, np.ndarray], *, onset: float = 0.5, frame: float = 0.3, low: int = 21, high: int = 108,
         shortest: float = 0.06) -> np.ndarray:
    """basic-pitch → note: si parte dagli attacchi e si segue la nota finché resta accesa."""
    t, note, on = raw["times"], raw["note"].copy(), raw["onset"].copy()
    if len(t) < 5:
        return EMPTY
    keep = np.arange(21, 109)
    outside = (keep < low) | (keep > high)
    note[:, outside] = on[:, outside] = 0
    rise = np.minimum(note[2:] - note[1:-1], note[2:] - note[:-2]).clip(0)
    if rise.max() > 0:
        on[2:] = np.maximum(on[2:], rise * on.max() / rise.max())
    peak = (on > np.roll(on, 1, 0)) & (on >= np.roll(on, -1, 0)) & (on >= onset)
    peak[[0, -1]] = False
    frames, keys = np.nonzero(peak)
    left, rows, patience = note.copy(), [], 11
    for s, k in zip(frames[::-1], keys[::-1]):
        quiet = left[s + 1:, k] < frame
        # fine: primo punto da cui resta spenta per `patience` fotogrammi
        held = np.convolve(quiet, np.ones(patience), "valid") >= patience if len(quiet) >= patience else np.zeros(0, bool)
        e = s + 1 + (int(held.argmax()) if held.any() else len(quiet) - 1)
        if t[min(e, len(t) - 1)] - t[s] < shortest:
            continue
        left[s:e, max(0, k - 1):k + 2] = 0
        rows.append((t[s], t[min(e, len(t) - 1)], k + 21, float(note[s:e, k].mean())))
    return np.array(sorted(rows)).reshape(-1, 4)


def drums(audio: np.ndarray, raw: dict[str, np.ndarray], thresholds=(0.22, 0.24, 0.32, 0.22, 0.30)) -> np.ndarray:
    """Colpi dalle attivazioni, poi forza e tipo (chiuso/aperto, crash/ride, tom alto/medio/basso) dall'audio."""
    from .drumkit import refine

    act, t = raw["activation"], raw["times"]
    rows = []
    for column, pitch in enumerate(DRUMS):
        a = act[:, column]
        average = uniform_filter1d(np.pad(a, (10, 1), "edge"), 12, origin=5)[10:-1]
        over = np.maximum(0, a - average)
        peaks = np.flatnonzero((over >= maximum_filter1d(over, 5)) & (over >= thresholds[column]))
        last = -9
        for p in peaks:
            if p - last > 3:
                rows.append((t[p], t[p] + 0.1, pitch, float(a[p])))
                last = p
    return refine(audio, np.array(sorted(rows)).reshape(-1, 4))


def _match(notes: np.ndarray, row: np.ndarray, tolerance: float = 0.12) -> int:
    near = np.flatnonzero((notes[:, 2] == row[2]) & (np.abs(notes[:, 0] - row[0]) < tolerance))
    return int(near[np.argmin(np.abs(notes[near, 0] - row[0]))]) if len(near) else -1


def fuse(plucked: np.ndarray, multi: np.ndarray, wide: np.ndarray, raw: dict[str, np.ndarray]) -> np.ndarray:
    """Tre trascrittori con difetti diversi: passa la nota che almeno due hanno sentito.

    `plucked` (transkun) ha gli attacchi più precisi ma accorcia i suoni tenuti; `multi` (YourMT3) regge
    archi e ottoni; `wide` (basic-pitch, con le attivazioni `raw`) dice fin dove la nota resta accesa."""
    t, lit = raw["times"], raw["note"]
    sources = [np.asarray(s, float).reshape(-1, 4) for s in (plucked, multi, wide)]
    used = [np.zeros(len(s), bool) for s in sources]
    rows = []
    for i, source in enumerate(sources):
        for j, row in enumerate(source):
            if used[i][j]:
                continue
            ends, votes = [row[1]], 1
            for k in range(i + 1, 3):
                q = _match(sources[k], row)
                if q >= 0 and not used[k][q]:
                    used[k][q] = True
                    votes += 1
                    ends.append(sources[k][q, 1])
            if votes >= 2:
                rows.append([row[0], max(ends), row[2], row[3]])
    rows.sort(key=lambda r: (r[2], r[0]))
    out: list[list[float]] = []
    for row in rows:
        last = out[-1] if out and out[-1][2] == row[2] else None
        if last is not None and row[0] < last[1] + 0.03:
            if not _retouched(t, lit, raw["onset"], row, multi):
                last[1] = max(last[1], row[1])
                continue
            last[1] = min(last[1], row[0])
        out.append(row)
    return np.array(sorted(out)).reshape(-1, 4)


def _retouched(t: np.ndarray, lit: np.ndarray, onset: np.ndarray, row: list[float], multi: np.ndarray) -> bool:
    """La stessa nota è stata ripresa o è solo un frammento di una nota tenuta?"""
    if _match(multi, np.array(row)) >= 0:
        return True
    a = int(np.searchsorted(t, row[0]))
    key = int(row[2]) - 21
    if not 0 <= key < lit.shape[1]:
        return True
    zone = slice(max(0, a - 5), a + 6)
    dip = lit[a:a + 12, key].max(initial=0) - lit[max(0, a - 8):a + 3, key].min(initial=1)
    return bool(onset[zone, key].max(initial=0) > 0.5 and dip > 0.25)
