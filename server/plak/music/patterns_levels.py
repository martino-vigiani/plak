"""Volumi di partenza (gainDb) per genere e parte, misurati rendendo ogni genere col motore vero.

Gli strumenti del catalogo sono tarati alla stessa loudness, ma note corte, registro, effetti e duck spostano
di molto il livello di una parte. Bersagli (LUFS della traccia prima del master): cassa -18, batteria -20
(-26 senza cassa), basso -23, accordi -27, melodia -27, arpeggio -31, tappeto -32, percussioni -30, vinile -37.
Dopo averlo creato, `mcp.balance` misura il beat e corregge quel che lo strumento scelto dal seme sposta ancora.
"""

TARGETS = {"kick": -18, "drums": -20, "bass": -23, "chords": -27, "melody": -27, "arp": -31, "pad": -32, "perc": -30, "texture": -37}

LEVELS: dict[str, dict[str, float]] = {
    "boombap": {"drums": -1, "bass": -3, "chords": -10, "melody": -7},
    "lofi": {"drums": 0, "bass": 1, "chords": -9, "pad": -12, "melody": -8, "texture": -6},
    "trap": {"kick": 0, "drums": 5, "bass": 4, "chords": -2, "melody": -9},
    "drill": {"kick": 1, "drums": 3, "bass": 4, "chords": -8, "melody": -2},
    "house": {"kick": 0, "drums": 1, "bass": 8, "chords": -2, "pad": -8, "melody": -4},
    "techno": {"kick": 0, "drums": -1, "bass": 9, "chords": -2, "pad": -8, "melody": -8},
    "dnb": {"kick": -2, "drums": -5, "bass": 2, "chords": -8, "pad": -13, "melody": -7},
    "reggaeton": {"kick": -2, "drums": 1, "perc": -12, "bass": 6, "chords": -6, "melody": -8},
    "afrobeat": {"drums": -1, "perc": -13, "bass": 2, "chords": -10, "pad": -13, "melody": -4},
    "pop": {"drums": 0, "bass": 0, "chords": -12, "pad": -13, "melody": -8},
    "rock": {"drums": -2, "bass": 0, "chords": -9, "melody": -6},
    "jazz": {"drums": -3, "bass": -4, "chords": -11, "melody": -4},
    "bossanova": {"drums": -4, "bass": -3, "chords": -10, "melody": -6},
    "funk": {"drums": -3, "bass": 1, "chords": -10, "pad": -8, "melody": -4},
    "disco": {"kick": -1, "drums": -5, "bass": 2, "chords": -7, "pad": -11, "melody": -8},
    "synthwave": {"kick": 1, "drums": -4, "bass": 3, "chords": -8, "pad": -12, "arp": -10, "melody": -9},
    "ambient": {"bass": -3, "chords": -6, "pad": -9, "melody": 4},
}
