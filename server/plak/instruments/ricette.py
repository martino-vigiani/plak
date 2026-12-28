"""Quali strumenti nascono da quale libreria. «trasponi» rimette a posto le mappe scritte un'ottava sotto o sopra il suono reale. PACCHI: nome -> (fonti, funzione(pacco, cartella_sorgenti))."""
from __future__ import annotations

from pathlib import Path


def _sfz(*a, **k):
    from .build import da_sfz
    return da_sfz(*a, **k)


def _organo(p, src: Path):
    from .organo import converti
    converti(p, src / "organo-burea")


def _elettroniche(p, src: Path):
    from . import batterie, pelli
    batterie.costruisci(p)
    pelli.costruisci(p)


def _salamander(p, src: Path):
    _sfz(p, "piano.grand", "SalamanderGrandPianoV3.sfz", src / "salamander/SalamanderGrandPianoV3_48khz24bit", ril=0.25, coda_db=-60, max_s=15, accorda="pianoforte")  # it


def _tastiere(p, src: Path):
    v = src / "vcsl"
    _sfz(p, "piano.upright", "Chordophones/Zithers/Upright Piano, Knight.sfz", v, ril=.22, coda_db=-52, max_s=9, accorda="pianoforte")  # it
    _sfz(p, "harpsichord.french", "Chordophones/Zithers/Harpsichord, French.sfz", v, ril=.12, coda_db=-60, max_s=9)
    _sfz(p, "harpsichord.flemish", "Chordophones/Zithers/Harpsichord, Flemish - Full.sfz", v, ril=.12, coda_db=-58, max_s=7)
    _sfz(p, "organ.renaissance", "Aerophones/Edge-blown Aerophones/Renaissance Organ - 4'+8'.sfz", v, ril=.22, ciclo_auto=True)
    _sfz(p, "organ.renaissance.full", "Aerophones/Edge-blown Aerophones/Renaissance Organ - Full.sfz", v, ril=.22, ciclo_auto=True)
    _sfz(p, "keys.rhodes", "jRhodes3d-st-no-xfade.sfz", src / "rhodes", ril=.16, coda_db=-56, max_s=11)
    _sfz(p, "keys.wurlitzer", "Wurlitzer EP200/Wurlitzer EP200.sfz", src / "epiani", ril=.14, vt=.75, accorda="singolo")
    _sfz(p, "keys.cp80", "CP80/CP80.sfz", src / "epiani", ril=.2, vt=.75, max_s=9, coda_db=-56)
    _sfz(p, "keys.pianet", "Pianet T/Pianet T.sfz", src / "epiani", ril=.1, vt=.7, max_s=10, coda_db=-55)
    _sfz(p, "accordion.button", "PRESET Button Accordion HN tuned.sfz", src / "fp-button-accordion-HN", vt=.5)
    _sfz(p, "winds.harmonica", "Aerophones/Free Aerophones/Harmonica-Hohner-Super64 - Normal.sfz", v, ril=.08, ciclo_auto=True, vt=.7)


SSO = "Sonatina Symphonic Orchestra/"


def _archi(p, src: Path):
    r = src / "sso"
    n = SSO + "Strings - Notation/"
    for sid, nome in {"strings.ensemble": "All Strings", "strings.violins": "1st Violins", "strings.violas": "Violas", "strings.cellos": "Celli", "strings.basses": "Basses"}.items():
        _sfz(p, sid, n + nome + " Sustain.sfz", r, vt=.8, ciclo_auto=True, xf_file=.03)
    for sid, nome in {"strings.violin": "Violin Solo 2", "strings.viola": "Viola Solo", "strings.cello": "Cello Solo", "strings.contrabass": "Bass Solo"}.items():
        _sfz(p, sid, n + nome + " Sustain.sfz", r, vt=.8, xf_file=.03, accorda="singolo", ril=.3)
    _sfz(p, "strings.violin.expressive", n + "Violin Solo 1 Sustain (looped).sfz", r, vt=.8, xf_file=.03, accorda="singolo", ril=.3)
    _sfz(p, "strings.pizzicato", n + "All Strings Pizzicato.sfz", r, accorda="singolo")
    _sfz(p, "strings.tremolo", n + "All Strings Tremolo.sfz", r, vt=.8, accorda="singolo")
    _sfz(p, "strings.staccato", n + "All Strings Staccato.sfz", r, vt=.8, accorda="singolo")
    _sfz(p, "strings.collegno", n + "All Strings Col Legno.sfz", r)


def _fiati(p, src: Path):
    r, v = src / "sso", src / "vcsl"
    w, b = SSO + "Woodwinds - Notation/", SSO + "Brass - Notation/"
    for sid, nome in {"winds.flute": "Flute Solo 1", "winds.flute.alto": "Alto Flute Solo", "winds.piccolo": "Piccolo Solo", "winds.oboe": "Oboe Solo", "winds.english.horn": "Cor Anglais Solo",
                      "winds.clarinet": "Clarinet Solo", "winds.clarinet.bass": "Bass Clarinet Solo", "winds.bassoon": "Bassoon Solo", "winds.contrabassoon": "Contrabassoon Solo",
                      "winds.flutes": "Flutes", "winds.clarinets": "Clarinets"}.items():
        _sfz(p, sid, w + nome + " Sustain (looped).sfz", r, vt=.8, xf_file=.02, accorda="singolo", ril=.22)
    _sfz(p, "winds.ensemble", w + "All Woodwinds Sustain.sfz", r, vt=.8, xf_file=.02, ciclo_auto=True)
    for sid, nome in {"brass.trumpet": "Trumpet Solo", "brass.trumpets": "Trumpets", "brass.horn": "Horn Solo", "brass.trombone": "Tenor Trombone Solo", "brass.trombones": "Trombones",
                      "brass.trombone.bass": "Bass Trombone Solo", "brass.tuba": "Tuba"}.items():
        _sfz(p, sid, b + nome + " Sustain (looped).sfz", r, vt=.8, xf_file=.02, accorda="singolo", ril=.25)
    _sfz(p, "brass.horns", b + "Horns Sustain.sfz", r, vt=.8, xf_file=.03, ciclo_auto=True, ril=.4)
    _sfz(p, "brass.ensemble", b + "All Brass Sustain.sfz", r, vt=.8, xf_file=.02, ciclo_auto=True)
    _sfz(p, "brass.staccato", b + "All Brass Staccato.sfz", r, vt=.8, accorda="singolo")
    for sid, nome in {"winds.sax.soprano": "Soprano", "winds.sax.alto": "Alto", "winds.sax.tenor": "Tenor", "winds.sax.baritone": "Baritone"}.items():
        _sfz(p, sid, f"MTG Solo Saxophones/MTG {nome} Sax.sfz", src / "sax", vt=.7, ril=.12, ciclo_auto=True, xf_file=.02, accorda="singolo")
    f = "Aerophones/Edge-blown Aerophones/"
    for sid, nome in {"winds.recorder": "Baroque Alto Recorder - SusVib", "winds.recorder.soprano": "Baroque Soprano Recorder - Sustain", "winds.recorder.tenor": "Baroque Tenor Recorder - SusVib",
                      "winds.recorder.bass": "Baroque Bass Recorder - SusVib", "world.ocarina": "Ocarina, Typical - SusVib"}.items():
        _sfz(p, sid, f + nome + ".sfz", v, vt=.6, ril=.14, ciclo_auto=True, accorda="singolo")


def _voci(p, src: Path):
    for voc, sid in (("ah", "choir.ah"), ("oo", "choir.oo"), ("oh", "choir.oh"), ("ee", "choir.ee")):
        el = []
        # quattro sezioni che si danno il cambio: il confine sta dove finisce la voce più comoda
        for parte, lo, hi in (("B", 36, 52), ("T", 53, 59), ("A", 60, 67), ("S", 68, 88)):
            for cc, vel in ((25, (0, 55)), (80, (56, 100)), (122, (101, 127))):
                el.append((f"coro-{parte.lower()}/{parte}_{voc}.sfz", {"lo": lo, "hi": hi, "cc": {1: cc}, "vel": vel, "allarga": True}))
        _sfz(p, sid, el, src, vt=.45, att=.03, ril=.5, ciclo_auto=True, taglia=False, accorda="singolo")
    _sfz(p, "choir.mixed", SSO + "Chorus - Notation/Mixed Chorus.sfz", src / "sso", vt=.8, xf_file=.03, ril=.7, accorda="singolo")


def _corde(p, src: Path):
    _sfz(p, "guitar.classical", "SpanishClassicalGuitar-20190618.sfz", src / "fp-spanish-classical-guitar", ril=.25)
    _sfz(p, "guitar.acoustic", "Programs/acoustic.sfz", src / "shiny", base="Samples", cc={100: 64}, ril=.2, coda_db=-55, max_s=6.5)
    _sfz(p, "guitar.electric.clean", "EGuitarFSBS-clean bridge 20260807.sfz", src / "fp-electric-guitar-FSBS-clean", ril=.18, coda_db=-55, max_s=6.5, accorda="singolo")
    _sfz(p, "guitar.electric.jazz", "EGuitarFSBS-jazz bridge 20260807.sfz", src / "fp-electric-guitar-FSBS-jazz", ril=.18, coda_db=-55, max_s=6.5, accorda="singolo")
    _sfz(p, "guitar.electric.overdrive", "EGuitarFSBS-dist2 bridge 20220911.sfz", src / "fp-electric-guitar-FSBS-dist2", ril=.12, coda_db=-45, max_s=6.5, passa_alto=25, accorda="singolo")
    _sfz(p, "guitar.electric.distortion", "EGuitarFSBS-dist1 bridge 20220911.sfz", src / "fp-electric-guitar-FSBS-dist1", ril=.12, coda_db=-40, max_s=6.5, passa_alto=25, accorda="singolo")
    _sfz(p, "guitar.electric.emily", "emily_clean.sfz", src / "emily", ril=.15, coda_db=-52, max_s=7)
    _sfz(p, "world.ukulele", "Ukulele 20260811.sfz", src / "fp-ukulele1", ril=.25)
    _sfz(p, "world.mandolin", "G-Town Church Sampling Project/Mandolin.sfz", src / "gtown", ril=.25)
    _sfz(p, "world.banjo", "ganjo.sfz", src / "ganjo", ril=.15, accorda="singolo")
    _sfz(p, "bass.electric.finger", [("growlybass_clean.sfz", {"trasponi": -12})], src / "growlybass", ril=.12, coda_db=-50, max_s=7, accorda="singolo")
    _sfz(p, "bass.electric.picked", "PickedBassYR 20190930.sfz", src / "fp-electric-bass-YR", ril=.12, coda_db=-50, max_s=7)
    _sfz(p, "bass.upright", "Programs/04_pizz.sfz", src / "meatbass", ril=.18, coda_db=-52, max_s=6)
    _sfz(p, "bass.upright.soft", [("Programs/02-sneakybass_pluck.sfz", {"trasponi": -12})], src / "sneakybass", ril=.18, coda_db=-50, max_s=6)
    _sfz(p, "strings.harp", "Chordophones/Composite Chordophones/Folk Harp.sfz", src / "vcsl", ril=1.6, coda_db=-60, max_s=6.5)


def _intonate(p, src: Path):
    r, v = SSO + "Percussion/", src / "vcsl"
    i = "Idiophones/Struck Idiophones/"
    _sfz(p, "perc.marimba", i + "Marimba.sfz", v, ril=.8)
    _sfz(p, "perc.vibraphone", i + "Vibraphone - Soft Mallets.sfz", v, ril=.7, max_s=12, coda_db=-55)
    _sfz(p, "perc.vibraphone.bowed", i + "Vibraphone - Bowed.sfz", v, ril=1.2, max_s=14)
    _sfz(p, "perc.xylophone", [(i + "Xylophone - Medium Mallets.sfz", {"trasponi": 12})], v, ril=.8)
    _sfz(p, "perc.glockenspiel", [(i + "Glockenspiel.sfz", {"trasponi": 12})], v, ril=1.5)
    _sfz(p, "perc.tubular", i + "Tubular Bells 1.sfz", v, ril=2.5, max_s=12, coda_db=-55, accorda=False)
    _sfz(p, "perc.handchimes", i + "Hand Chimes.sfz", v, ril=1.2)
    _sfz(p, "perc.crotales", r + "Crotales.sfz", src / "sso", ril=2, max_s=9, coda_db=-55)
    _sfz(p, "keys.celesta", r + "Celeste.sfz", src / "sso", ril=.6)
    _sfz(p, "perc.timpani", "Membranophones/Struck Membranophones/Timpani 1 - Hit.sfz", v, ril=1.2, max_s=7, coda_db=-55, cerca=45)
    _sfz(p, "perc.steeldrum", "jSteelDrum-noxfade.sfz", src / "steeldrum", ril=1.0)


def _mondo(p, src: Path):
    v = src / "vcsl"
    z, pl = "Chordophones/Zithers/", "Idiophones/Plucked Idiophones/"
    _sfz(p, "world.erhu", [("Programs/02-erhu_long.sfz", {"trasponi": 12})], src / "erhu", vt=.6, ril=.18, ciclo_auto=True, accorda="singolo")
    _sfz(p, "world.dantranh", z + "Dan Tranh - Normal.sfz", v, ril=.8, coda_db=-55, accorda="singolo")
    sal = src / "vcsl-salterio"  # nella libreria la cartella dei campioni è finita dentro un'altra
    _sfz(p, "world.psaltery", z + "Psaltery, Bowed and Plucked - Pluck.sfz", sal, base=z + "Harpsichord, Italian", ril=1.0)
    _sfz(p, "world.psaltery.bowed", z + "Psaltery, Bowed and Plucked - LongBow.sfz", sal, base=z + "Harpsichord, Italian", ril=.5, ciclo_auto=True)
    _sfz(p, "world.strumstick", "Chordophones/Composite Chordophones/Strumstick.sfz", v, ril=.4, coda_db=-55)
    _sfz(p, "world.lyre", [("Programs/02-cithara_barbarica_finger.sfz", {"trasponi": 12})], src / "cetra", ril=.6, coda_db=-55)
    _sfz(p, "world.zither", [("Programs/hungarian_zither_mel_strings_poly.sfz", {"trasponi": 24})], src / "zither", ril=.6, coda_db=-55, accorda="singolo")
    _sfz(p, "world.tagelharpa", "Programs/03-pluck.sfz", src / "tagelharpa", ril=.25, hi=68, filtro=lambda r: r["hi"] <= 68, accorda="singolo")
    _sfz(p, "world.kalimba", pl + "Kalimba, Tanzania.sfz", v, ril=1.0, accorda="singolo")
    _sfz(p, "world.kalimba.kenya", pl + "Kalimba, Kenya.sfz", v, ril=1.0, accorda="singolo")
    _sfz(p, "world.mbira", pl + "Mbira dzaVadzimu Nyamaropa, Zimbabwe, Low B.sfz", v, ril=1.0, accorda="singolo")
    _sfz(p, "world.balafon", "Idiophones/Struck Idiophones/Balafon - Traditional Mallet.sfz", v, ril=.8)
    _sfz(p, "world.didgeridoo", "Aerophones/Lip Aerophones/Didgeridoo.sfz", v, ril=.4, percussione=True)
    _sfz(p, "world.bagpipe", "Bagpipe 20260806.sfz", src / "fp-bagpipe", ril=.12, vt=.2, accorda="singolo")
    _sfz(p, "world.hang", "Hang-D-minor 20220330.sfz", src / "fp-hang-D-minor", ril=1.5, accorda="singolo")
    _sfz(p, "world.glass", "Glass-20191227.sfz", src / "fp-glass", ril=.8)
    _sfz(p, "world.wineglass", "Idiophones/Friction Idiophones/Wine Glasses - Slow.sfz", v, ril=.8, ciclo_auto=True, rilasci=False)
    m = "Membranophones/Struck Membranophones/"
    perc = dict(percussione=True, coda_db=-58, ril=1.0, colpo=True)
    _sfz(p, "world.darbuka", m + "Darbuka.sfz", v, **perc)
    _sfz(p, "world.framedrum", m + "Frame Drum.sfz", v, **perc)
    _sfz(p, "world.gong", ["Idiophones/Struck Idiophones/Gong 1.sfz"], v, percussione=True, coda_db=-52, max_s=14, ril=2.0, colpo=True)


def _percussioni(p, src: Path):
    v = src / "vcsl"
    i, m = "Idiophones/Struck Idiophones/", "Membranophones/Struck Membranophones/"
    el = [
        (m + "Bass Drum 1.sfz", [(60, 35), (60, 36)]), (m + "Snare Drum, Modern 1.sfz", [(60, 38)]), (i + "Claps.sfz", [(60, 39)]), (i + "Tambourine 1.sfz", [(60, 54)]),
        (i + "Cowbells.sfz", [(62, 56), (65, 58)]), (m + "Bongos.sfz", [(60, 60), (63, 61)]), (m + "Conga.sfz", [(62, 62), (63, 63), (65, 64)]), (i + "Agogo Bells.sfz", [(60, 67), (61, 68)]),
        (i + "Cabasa.sfz", [(60, 69)]), (i + "Shaker, Large.sfz", [(60, 70)]), (i + "Guiro.sfz", [(60, 73), (63, 74)]), (i + "Claves.sfz", [(60, 75)]), (i + "Woodblock.sfz", [(60, 76), (62, 77)]),
        (i + "Triangles.sfz", [(62, 80), (60, 81)]), (i + "Shaker, Small.sfz", [(62, 82)]), (i + "Sleigh Bells.sfz", [(60, 83)]), (i + "Cajon.sfz", [(60, 41), (61, 43), (62, 45)]),
        (i + "Suspended Cymbal 1.sfz", [(60, 49)]), (i + "Finger Cymbals.sfz", [(60, 53)]), (i + "Clash Cymbals 1.sfz", [(60, 57)]),
    ]
    _sfz(p, "drums.percussion", [(f, {"mappa": q}) for f, q in el], v, percussione=True, coda_db=-55, max_s=6, ril=.5, colpo=True)


def _jazz(p, src: Path):
    from .build import da_kit
    da_kit(p, "drums.jazz", "Programs/02-full-kit.sfz", src / "batteria-jazz", tasti={35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 46, 48, 49, 50, 51, 53, 54, 55, 56, 57, 59, 63, 64, 70, 75}, vt=.75, cc={4: 127},  # it
           aggiunte=[({4: 0}, {42: 46})])


def _rock(p, src: Path):
    from .build import da_kit
    da_kit(p, "drums.rock", "Wilkinson Audio/Naked Drums/Stereo/Naked Drums CR.sfz", src / "batteria-rock", velocita=(18, 44, 66, 86, 104, 122), giri=5)  # it


# The order keeps few sources on the disk at once: whoever shares a library sits next to the others, the big ones do not meet.
PACCHI = {
    "pianoforte": (["salamander"], _salamander),  # it
    "percussioni": (["vcsl"], _percussioni),
    "tastiere": (["vcsl", "rhodes", "epiani", "fp-button-accordion-HN"], _tastiere),
    "mondo": (["vcsl", "vcsl-salterio", "erhu", "cetra", "zither", "tagelharpa", "fp-bagpipe", "fp-hang-D-minor", "fp-glass"], _mondo),
    "corde": (["fp-spanish-classical-guitar", "shiny", "fp-electric-guitar-FSBS-clean", "fp-electric-guitar-FSBS-jazz", "fp-electric-guitar-FSBS-dist1", "fp-electric-guitar-FSBS-dist2",
               "emily", "fp-ukulele1", "gtown", "ganjo", "growlybass", "fp-electric-bass-YR", "meatbass", "sneakybass", "vcsl"], _corde),
    "intonate": (["sso", "vcsl", "steeldrum"], _intonate),
    "fiati": (["sso", "vcsl", "sax"], _fiati),
    "archi": (["sso"], _archi),  # it
    "voci": (["coro-s", "coro-a", "coro-t", "coro-b", "sso"], _voci),  # it
    "batteria-rock": (["batteria-rock"], _rock),  # it
    "batteria-jazz": (["batteria-jazz"], _jazz),  # it
    "elettroniche": ([], _elettroniche),
    "organo": (["organo-burea"], _organo),
}
