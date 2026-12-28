"""The sung notes furthest from the right pitch, phrase by phrase."""
import numpy as np
from scipy.signal import resample_poly

PARAMETERS = {
    "track": ("vocals", "voice to check", "track"),
    "threshold": (35.0, "cents off beyond which a note is wrong (100 = one semitone)", [5, 100]),
    "start": ("", "start", "moment"),
    "end": ("", "end", "moment"),
}
ALIASES = {"traccia": "track", "soglia": "threshold", "da": "start", "a": "end"}  # it
SR = 48_000
NOMI = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def _altezze(x):
    """Ogni 10 ms (x a 16 kHz): altezza in semitoni MIDI, oppure NaN se non è una nota chiara e forte."""
    w, finestra = 1024, np.hanning(1024)
    if len(x) < w:
        return np.zeros(0)
    propria = np.fft.irfft(np.abs(np.fft.rfft(finestra, 2048)) ** 2)[:232]
    viste = np.lib.stride_tricks.sliding_window_view(x, w)[::160]
    midi, forza = np.full(len(viste), np.nan), np.zeros(len(viste))
    for i in range(0, len(viste), 1000):
        pezzi = viste[i: i + 1000]
        ac = np.fft.irfft(np.abs(np.fft.rfft(pezzi * finestra, 2048)) ** 2)[:, :232]
        r = ac / (ac[:, :1] + 1e-12) / (propria / propria[0])
        zona = r[:, 20:230]                                     # da 800 a 70 Hz
        cima = zona.max(1)
        picco = (zona >= r[:, 19:229]) & (zona >= r[:, 21:231]) & (zona > 0.9 * cima[:, None])
        k = 20 + picco.argmax(1)                                # il primo picco quasi massimo: non l'ottava sotto
        riga = np.arange(len(pezzi))
        y0, y1, y2 = r[riga, k - 1], r[riga, k], r[riga, k + 1]
        lag = k + 0.5 * (y0 - y2) / np.where(np.abs(y0 - 2 * y1 + y2) < 1e-9, 1e-9, y0 - 2 * y1 + y2)
        buone = (cima > 0.8) & picco.any(1)
        midi[i: i + 1000] = np.where(buone, 69 + 12 * np.log2(16000 / lag / 440), np.nan)
        forza[i: i + 1000] = np.sqrt((pezzi ** 2).mean(1))
    midi[forza < max(0.008, 0.08 * np.percentile(forza, 95))] = np.nan
    return midi


def _note(midi):
    """Le note tenute: (inizio in s, durata, altezza)."""
    out, corrente = [], []
    for i, m in enumerate(np.r_[midi, np.nan]):
        if corrente and (np.isnan(m) or abs(m - np.median(corrente[-12:])) > 0.6):
            if len(corrente) >= 16:
                cuore = np.array(corrente[len(corrente) // 5: -len(corrente) // 5])
                if cuore.std() < 0.45:
                    out.append(((i - len(corrente)) * 0.01 + 0.032, len(corrente) * 0.01, float(np.median(cuore))))
            corrente = []
        if not np.isnan(m):
            corrente.append(m)
    return out


def _accordatura(o, dur):
    """Di quanti cent sono scostati gli strumenti dal La a 440."""
    somma = 0j
    for t in o.tracks("other", "piano", "guitar", "keys", "synth", "pad", "strings", "bass")[:3]:
        x = o.audio(t["id"], 0.0, min(dur, 60.0), dry=True).mean(1)
        n = len(x) // 16384
        if not n:
            continue
        spettri = np.abs(np.fft.rfft(x[: n * 16384].reshape(n, 16384) * np.hanning(16384)))
        k = np.arange(int(150 / SR * 16384), int(2000 / SR * 16384))
        a, b, c = (np.log(spettri[:, k + s] + 1e-9) for s in (-1, 0, 1))
        picco = (b > a) & (b > c) & (spettri[:, k] > 0.1 * spettri[:, k].max())
        hz = (k + 0.5 * (a - c) / np.where(np.abs(a - 2 * b + c) < 1e-9, 1e-9, a - 2 * b + c)) * SR / 16384
        cent = 1200 * np.log2(hz / 440)
        somma += np.sum(spettri[:, k] * picco * np.exp(2j * np.pi * cent / 100))
    return float(np.angle(somma) / (2 * np.pi) * 100) if abs(somma) > 0 else 0.0


def run(o, track, threshold, start, end):
    t = o.track(track)
    dur = o.project["duration"]
    primo = o.seconds(start) if start else 0.0
    ultimo = min(dur, o.seconds(end)) if end else dur
    if ultimo - primo < 0.5:
        raise ValueError(o.say("The span is too short or outside the song: check `start` and `end`"))
    pezzi = [o.audio(t["id"], s, min(ultimo, s + 30), dry=True).mean(1) for s in np.arange(primo, ultimo - 0.01, 30.0)]
    x = resample_poly(np.concatenate(pezzi), 1, 3)
    if np.abs(x).max(initial=0) < 0.005:
        raise ValueError(o.say("“{name}” is silent there: pick the separated vocals or another span", name=t["name"]))
    midi = _altezze(x)
    note = [(primo + s, d, m) for s, d, m in _note(midi)]
    tenuto = sum(d for _, d, _ in note)
    if len(note) < 4:
        return o.say("“{name}” has only {n} notes held long enough to judge: it sounds spoken or rapped, pitch doesn’t count here.", name=t["name"], n=len(note))
    base = _accordatura(o, dur)
    errori = [((m * 100 - base + 50) % 100) - 50 for _, _, m in note]
    male = [(s, d, m, e) for (s, d, m), e in zip(note, errori) if abs(e) > threshold]
    testo = o.say("“{name}”: {n} held notes ({long:.0f} s), typical error {typical:.0f} cents, over {threshold:g} cents: {wrong}.",
                  name=t["name"], n=len(note), long=tenuto, typical=np.median(np.abs(errori)), threshold=threshold, wrong=len(male))
    if abs(base) > 8:
        testo += " " + o.say("The song is tuned at {base:+.0f} cents: I measured against that.", base=base)
    versi = o.lyrics(t["id"])
    gruppi = []
    for s, d, m, e in male:
        verso = next((v for v in versi if v["start"] - 0.2 <= s <= v["end"]), None)
        chiave = verso["start"] if verso else (gruppi[-1][0] if gruppi and s - gruppi[-1][2][-1][0] < 1.0 else s)
        if gruppi and gruppi[-1][0] == chiave:
            gruppi[-1][2].append((s, d, m, e))
        else:
            gruppi.append([chiave, verso["text"] if verso else "", [(s, d, m, e)]])
    for _, frase, dentro in sorted(gruppi, key=lambda g: -sum(abs(e) * d for _, d, _, e in g[2]))[:8]:
        s, _, m, e = max(dentro, key=lambda n: abs(n[3]))
        nota = NOMI[int(round(m - e / 100 - base / 100)) % 12]
        dove = o.say("bar {bar}", bar=o.bar(s)) + f" ({s:.2f} s)" + (f" “{frase[:40]}”" if frase else "")
        peggio = o.say("{note} flat by {cents:.0f} cents", note=nota, cents=abs(e)) if e < 0 else o.say("{note} sharp by {cents:.0f} cents", note=nota, cents=abs(e))
        testo += f"\n{dove}: " + (o.say("1 note, {worst}", worst=peggio) if len(dentro) == 1 else o.say("{n} notes, the worst is {worst}", n=len(dentro), worst=peggio))
    if not male:
        testo += " " + o.say("In tune.")
    return testo


def test(o):
    x = np.zeros(int(10 * SR))
    for k, (semi, cent) in enumerate(((57, 0), (60, 0), (62, -42), (64, 0), (60, 0), (57, 3))):
        n = int(0.6 * SR)
        t = np.arange(n) / SR
        f = 440 * 2 ** ((semi + cent / 100 - 69) / 12)
        onda = sum(np.sin(2 * np.pi * f * h * t) / h for h in (1, 2, 3)) * np.minimum(1, np.minimum(t, t[::-1]) / 0.02)
        x[int((1 + k) * SR): int((1 + k) * SR) + n] = 0.2 * onda
    o.new_track("Vocals", np.stack([x, x], 1).astype(np.float32), role="vocals")
    testo = run(o, "vocals", 35.0, "", "")
    assert "6 held notes" in testo and "over 35 cents: 1." in testo, testo
    assert "D flat by 4" in testo and "bar 2.3" in testo, testo
    assert "spoken" in run(o, "vocals", 35.0, "0", "2.5")
