"""Does another song fit? Tempo, key, and how many semitones to shift it."""

PARAMETERS = {
    "other": ("", "other song", "song"),
}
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


def confronta(mio, suo, say=lambda testo, **valori: testo.partition("##")[0].format(**valori)):
    """Il confronto fra due progetti (i dizionari dell'API)."""
    detta = lambda k: say("unknown key") if not k else say("{note} minor", note=NOMI[k[0]]) if k[1] else say("{note} major", note=NOMI[k[0]])
    rapporto, piega = min(((mio["bpm"] / (suo["bpm"] * f), f) for f in (0.5, 1.0, 2.0)), key=lambda x: abs(x[0] - 1))
    stiro = (rapporto - 1) * 100
    bpm = lambda v: f"{round(v, 1):g}"
    righe = [say("“{other}”: {bpm} bpm, {key}. Here: {here} bpm, {here_key}.", other=suo["name"], bpm=bpm(suo["bpm"]), key=detta(_tono(suo["key"])),
                 here=bpm(mio["bpm"]), here_key=detta(_tono(mio["key"])))]
    conta = {0.5: " " + say("(counted in half time)"), 2.0: " " + say("(counted in double time)"), 1.0: ""}[piega]
    tempo = say("Tempo: the same") if abs(stiro) < 0.3 else say("Tempo: take it from {old} to {new} bpm ({by:+.1f}%)", old=bpm(suo["bpm"]), new=bpm(mio["bpm"] / piega), by=stiro)
    righe.append(f"{tempo}{conta}.")
    a, b = _tono(mio["key"]), _tono(suo["key"])
    semitoni = None
    if a and b:
        relativa = lambda k: (k[0] + 3) % 12 if k[1] else k[0]          # la maggiore con le stesse note
        salto = lambda meta: (meta - relativa(b) + 6) % 12 - 6
        pari = salto(relativa(a))
        vicini = [(salto((relativa(a) + q) % 12), q) for q in (7, -7)]
        semitoni = pari
        righe.append(say("Key: they already fit.") if pari == 0 else say("Key: shift it by {by:+d} semitones to share the same notes.", by=pari))
        meglio = min(vicini, key=lambda x: abs(x[0]))
        if abs(meglio[0]) < abs(pari) - 1:
            righe.append(say("Or {by:+d} semitones (a neighboring key, almost every note shared).", by=meglio[0]))
            semitoni = meglio[0] if abs(pari) > 3 else pari
    else:
        righe.append(say("No key detected in one of the two: run `analyze_song` on that project."))
    peso = max(abs(stiro) / 6, abs(semitoni or 0) / 2)
    righe.append(say("Verdict: they fit well.") if peso <= 1 else say("Verdict: doable, with a bit of trickery.") if peso <= 2
                 else say("Verdict: forced, the voice would change a lot: better a transition than an overlay."))
    if semitoni is not None:
        righe.append(say("To combine them: remix_songs with second=“{other}”, semitones={by}.", other=suo["name"], by=semitoni))
    return " ".join(righe)


def run(o, other):
    if not other:
        raise ValueError(o.say("Give `other`: the name of the other project"))
    suo = o.other(other).project
    mio = o.project
    if suo["id"] == mio["id"]:
        raise ValueError(o.say("That is this project: give the name of another song"))
    return confronta(mio, suo, o.say)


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
