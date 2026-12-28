"""Un altro brano ci sta? Tempo, tonalità e di quanti semitoni spostarlo."""

PARAMETRI = {"altro": ("", "nome o id dell'altro progetto")}
NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8,
        "A": 9, "A#": 10, "Bb": 10, "B": 11}
NOMI = ("Do", "Do#", "Re", "Mib", "Mi", "Fa", "Fa#", "Sol", "Lab", "La", "Sib", "Si")


def _tono(testo):
    """(tonica, minore?) da «F# minor»; None se non si sa."""
    pezzi = testo.split()
    if not pezzi or pezzi[0] not in NOTE:
        return None
    return NOTE[pezzi[0]], len(pezzi) > 1 and pezzi[1].lower().startswith("min")


def _detta(k):
    return f"{NOMI[k[0]]} {'minore' if k[1] else 'maggiore'}"


def confronta(mio, suo):
    """Il confronto fra due progetti (i dizionari dell'API)."""
    rapporto, piega = min(((mio["bpm"] / (suo["bpm"] * f), f) for f in (0.5, 1.0, 2.0)), key=lambda x: abs(x[0] - 1))
    stiro = (rapporto - 1) * 100
    bpm = lambda v: f"{round(v, 1):g}"
    righe = [f"«{suo['name']}»: {bpm(suo['bpm'])} bpm, {_detta(_tono(suo['key'])) if _tono(suo['key']) else 'tonalità ignota'}. "
             f"Qui: {bpm(mio['bpm'])} bpm, {_detta(_tono(mio['key'])) if _tono(mio['key']) else 'tonalità ignota'}."]
    conta = {0.5: " (contato a metà tempo)", 2.0: " (contato a tempo doppio)", 1.0: ""}[piega]
    righe.append(f"Tempo: {'uguale' if abs(stiro) < 0.3 else f'va portato da {bpm(suo['bpm'])} a {bpm(mio['bpm'] / piega)} bpm ({stiro:+.1f}%)'}{conta}.")
    a, b = _tono(mio["key"]), _tono(suo["key"])
    semitoni = None
    if a and b:
        relativa = lambda k: (k[0] + 3) % 12 if k[1] else k[0]          # la maggiore con le stesse note
        salto = lambda meta: (meta - relativa(b) + 6) % 12 - 6
        pari = salto(relativa(a))
        vicini = [(salto((relativa(a) + q) % 12), q) for q in (7, -7)]
        semitoni = pari
        righe.append(f"Tonalità: {'stanno già insieme' if pari == 0 else f'spostarlo di {pari:+d} semitoni per avere le stesse note'}.")
        meglio = min(vicini, key=lambda x: abs(x[0]))
        if abs(meglio[0]) < abs(pari) - 1:
            righe.append(f"In alternativa {meglio[0]:+d} semitoni (tonalità vicina, quasi tutte le note in comune).")
            semitoni = meglio[0] if abs(pari) > 3 else pari
    else:
        righe.append("Tonalità non rilevata in uno dei due: lancia «analizza» su quel progetto.")
    peso = max(abs(stiro) / 6, abs(semitoni or 0) / 2)
    righe.append("Giudizio: " + ("si incastrano bene." if peso <= 1 else "si può fare, con un po' di artificio." if peso <= 2
                                 else "forzato, la voce cambierebbe molto: meglio un passaggio che una sovrapposizione."))
    if semitoni is not None:
        righe.append(f"Per unirli: remix con secondo=«{suo['name']}», semitoni={semitoni}.")
    return " ".join(righe)


def esegui(o, altro):
    if not altro:
        raise ValueError("Indica «altro»: il nome dell'altro progetto")
    suo = o.altro(altro).progetto
    mio = o.progetto
    if suo["id"] == mio["id"]:
        raise ValueError("È lo stesso progetto: indica il nome di un altro brano")
    return confronta(mio, suo)


def prova(o):
    base = {"id": "a", "name": "Base", "bpm": 70.0, "key": "G minor"}
    uno = confronta(base, {"id": "b", "name": "Pablo", "bpm": 70.0, "key": "F# minor"})
    assert "uguale" in uno and "+1 semitoni" in uno and "bene" in uno, uno
    due = confronta(base, {"id": "c", "name": "Veloce", "bpm": 144.0, "key": "Bb major"})
    assert "metà tempo" in due and "da 144 a 140 bpm" in due and "stanno già insieme" in due, due
    tre = confronta(base, {"id": "d", "name": "Ignoto", "bpm": 100.0, "key": ""})
    assert "analizza" in tre and "forzato" in tre, tre
    try:
        esegui(o, "")
    except ValueError:
        return
    raise AssertionError("senza nome doveva rifiutare")
