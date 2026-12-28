"""Does another song fit? Tempo, key, and how many semitones to shift it."""

PARAMETERS = {"other": ("", "name or id of the other project")}
ALIASES = {"altro": "other"}  # it
NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8,
        "A": 9, "A#": 10, "Bb": 10, "B": 11}
NOMI = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def _tono(testo):
    """(tonica, minore?) da «F# minor»; None se non si sa."""
    pezzi = testo.split()
    if not pezzi or pezzi[0] not in NOTE:
        return None
    return NOTE[pezzi[0]], len(pezzi) > 1 and pezzi[1].lower().startswith("min")


def _detta(k):
    return f"{NOMI[k[0]]} {'minor' if k[1] else 'major'}"


def confronta(mio, suo):
    """Il confronto fra due progetti (i dizionari dell'API)."""
    rapporto, piega = min(((mio["bpm"] / (suo["bpm"] * f), f) for f in (0.5, 1.0, 2.0)), key=lambda x: abs(x[0] - 1))
    stiro = (rapporto - 1) * 100
    bpm = lambda v: f"{round(v, 1):g}"
    righe = [f"“{suo['name']}”: {bpm(suo['bpm'])} bpm, {_detta(_tono(suo['key'])) if _tono(suo['key']) else 'unknown key'}. "
             f"Here: {bpm(mio['bpm'])} bpm, {_detta(_tono(mio['key'])) if _tono(mio['key']) else 'unknown key'}."]
    conta = {0.5: " (counted in half time)", 2.0: " (counted in double time)", 1.0: ""}[piega]
    righe.append(f"Tempo: {'the same' if abs(stiro) < 0.3 else f'take it from {bpm(suo['bpm'])} to {bpm(mio['bpm'] / piega)} bpm ({stiro:+.1f}%)'}{conta}.")
    a, b = _tono(mio["key"]), _tono(suo["key"])
    semitoni = None
    if a and b:
        relativa = lambda k: (k[0] + 3) % 12 if k[1] else k[0]          # la maggiore con le stesse note
        salto = lambda meta: (meta - relativa(b) + 6) % 12 - 6
        pari = salto(relativa(a))
        vicini = [(salto((relativa(a) + q) % 12), q) for q in (7, -7)]
        semitoni = pari
        righe.append(f"Key: {'they already fit' if pari == 0 else f'shift it by {pari:+d} semitones to share the same notes'}.")
        meglio = min(vicini, key=lambda x: abs(x[0]))
        if abs(meglio[0]) < abs(pari) - 1:
            righe.append(f"Or {meglio[0]:+d} semitones (a neighboring key, almost every note shared).")
            semitoni = meglio[0] if abs(pari) > 3 else pari
    else:
        righe.append("No key detected in one of the two: run `analyze_song` on that project.")
    peso = max(abs(stiro) / 6, abs(semitoni or 0) / 2)
    righe.append("Verdict: " + ("they fit well." if peso <= 1 else "doable, with a bit of trickery." if peso <= 2
                                else "forced, the voice would change a lot: better a transition than an overlay."))
    if semitoni is not None:
        righe.append(f"To combine them: remix_songs with second=“{suo['name']}”, semitones={semitoni}.")
    return " ".join(righe)


def run(o, other):
    if not other:
        raise ValueError("Give `other`: the name of the other project")
    suo = o.other(other).project
    mio = o.project
    if suo["id"] == mio["id"]:
        raise ValueError("That is this project: give the name of another song")
    return confronta(mio, suo)


def test(o):
    base = {"id": "a", "name": "Backing", "bpm": 70.0, "key": "G minor"}
    uno = confronta(base, {"id": "b", "name": "Pablo", "bpm": 70.0, "key": "F# minor"})
    assert "the same" in uno and "+1 semitones" in uno and "fit well" in uno, uno
    due = confronta(base, {"id": "c", "name": "Fast", "bpm": 144.0, "key": "Bb major"})
    assert "half time" in due and "from 144 to 140 bpm" in due and "already fit" in due, due
    tre = confronta(base, {"id": "d", "name": "Unknown", "bpm": 100.0, "key": ""})
    assert "analyze_song" in tre and "forced" in tre, tre
    try:
        run(o, "")
    except ValueError:
        return
    raise AssertionError("should have refused without a name")
