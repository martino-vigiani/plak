"""I generi, come dati. Le griglie sono di sedicesimi (16 per battuta, «|» separa le battute di una frase):

batteria  x colpo · X accento · o medio · g fantasma · ? colpo che a volte c'è · 2 3 4 6 8 rullatina · . pausa
accordi   x attacco · - tiene · ^ attacco che anticipa l'accordo dopo · . pausa      («hold» = tenuto per tutto l'accordo)
basso     r fondamentale · f quinta · o ottava sopra · p nota di passaggio verso il prossimo accordo · - tiene · . pausa

I giri sono in gradi: minuscolo = minore, «b»/«#» abbassano o alzano il grado della scala maggiore, «_» separa.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Hit:
    """Una nota prima di diventare secondi: tempi in movimenti dall'inizio del brano."""
    beat: float
    dur: float
    pitch: int
    vel: float
    ms: float = 0.0       # microtiming: positivo = in ritardo
    slide: bool = False   # basso: scivola nella nota successiva


@dataclass(frozen=True)
class Genre:
    id: str
    name: str
    aliases: str
    bpm: tuple[int, int]
    keys: tuple[str, ...]
    minor: tuple[str, ...]                 # giri in minore
    major: tuple[str, ...]                 # giri in maggiore
    instruments: dict[str, tuple[str, ...]]
    drums: dict[str, tuple[str, ...]] = field(default_factory=dict)
    b_drums: dict[str, tuple[str, ...]] = field(default_factory=dict)   # in più (o al posto) nella parte B
    fills: tuple[dict[str, str], ...] = ()     # ultimi movimenti della frase di 8: la lunghezza dice quanti
    ghosts: tuple[tuple[int, ...], float] = ((), 0.0)   # sedicesimi del rullante e probabilità
    swing: tuple[float, float] = (50, 50)      # swing sui sedicesimi: intervallo da cui pesca il seme
    swing8: tuple[float, float] = (50, 50)     # swing sugli ottavi (jazz)
    timing: dict[str, tuple[float, float]] = field(default_factory=dict)  # pezzo → (ritardo ms, dispersione ms)
    hat_accent: tuple[float, ...] = (1.0, 0.55, 0.8, 0.6)
    chord_bars: int = 1
    comp: tuple[str, ...] = ("hold",)
    voicing: tuple[int, int, int, bool] = (52, 76, 4, False)   # basso, alto, voci, senza fondamentale
    strum_ms: float = 0.0
    power: bool = False                        # chitarre: accordi di quinta
    bass: tuple[str, ...] = ("kick",)          # «kick» = segue la cassa; «walk», «808» o una griglia
    bass_link: str = "on"                      # "on" sulla cassa · "off" a incastro · "free"
    bass_range: tuple[int, int] = (31, 45)     # dove sta la fondamentale
    melody: tuple[str, ...] = ("x-----x-x---x---",)  # ritmi di una battuta per il motivo
    melody_range: tuple[int, int] = (67, 84)
    arp: str = ""                              # "16" o "8": c'è un arpeggio
    pad: bool = False
    split_kick: bool = False                   # cassa su traccia sua
    duck: float = 0.0                          # dB di pompaggio dalla cassa
    intro: tuple[str, ...] = ("hat", "rim", "shaker", "ride", "pedal")   # pezzi di batteria nell'intro
    crash: bool = True
    fx: dict[str, tuple[dict, ...]] = field(default_factory=dict)


def _fx(kind: str, **params) -> dict:
    return {"type": kind, "params": params}


_HOUSE_KEYS = ("A minor", "C minor", "F minor", "G minor", "D minor")

GENRES: dict[str, Genre] = {g.id: g for g in (
    Genre(
        "boombap", "Boom bap", "boom bap|boombap|boom-bap|hip hop|hiphop|golden era|anni 90", (84, 96),  # it
        ("C minor", "D minor", "F minor", "G minor", "A minor"),
        minor=("i7_iv7", "i7_bVImaj7_bVII_i7", "iv7_bIIImaj7_bVImaj7_V7", "i9_iv9", "i7_bVII_bVImaj7_V7"),
        major=("Imaj7_vi7_ii7_V7", "IVmaj7_iii7_ii7_Imaj7", "ii7_V7_Imaj7_vi7"),
        instruments={"drums": ("drums.lofi", "drums.room", "drums.standard"), "bass": ("bass.upright", "bass.electric.finger", "bass.sub"),
                     "chords": ("keys.rhodes", "piano.upright", "keys.wurlitzer"),
                     "melody": ("winds.sax.alto", "perc.vibraphone", "winds.flute", "brass.trumpet.muted")},
        drums={"kick": ("x.......x.x.....", "x......x..x.....", "x.........x...x.", "x..x......x.....|x.x.....x..x....", "x.x.......xx....|..x.......x....."),
               "snare": ("....X.......X...",),
               "hat": ("x.x.x.x.x.x.x.x.", "x.x.x.x.x.x.x.xx", "x.xxx.x.x.xxx.x.", "x.x.x.x.x.x?x.x.")},
        b_drums={"openhat": ("..............x.",), "tamb": ("....g.......g...",)},
        fills=({"snare": "g.gx"}, {"snare": "x.ggx.xx", "kick": "...x...."}, {"kick": "x..x"}, {"snare": "..3."}),
        ghosts=((7, 9, 15), 0.35), swing=(57, 63),
        timing={"kick": (0, 3), "snare": (9, 3), "hat": (-2, 5), "bass": (4, 4), "chords": (6, 5), "melody": (10, 7)},
        comp=("x-----..x---....", "x--...x--.x-....", "x---------..x-..", "x-.x-.....x-----"), voicing=(52, 72, 4, False), strum_ms=9,
        bass=("kick",), bass_range=(31, 45),
        melody=("x--x..x-....x---", "..x-x-..x-------", "x-....x-x.x-----"), melody_range=(65, 81),
        fx={"drums": (_fx("saturation", drive=0.22, mix=0.6), _fx("eq", highFreq=10000, highGain=-3)),
            "chords": (_fx("filter", mode="lp", freq=6500),)},
    ),
    Genre(
        "lofi", "Lo-fi hip hop", "lofi|lo-fi|lo fi|chillhop|chill|studio beat", (70, 86),
        ("C major", "F major", "Eb major", "A minor", "D minor"),
        minor=("iv7_bVII7_bIIImaj7_bVImaj7", "i9_iv9", "i7_v7_bVImaj7_iv7", "iv9_i9"),
        major=("ii9_V13_Imaj9_vi7", "Imaj7_iii7_vi7_ii7", "IVmaj7_iii7_ii7_Imaj7", "Imaj9_vi9_IVmaj7_V9"),
        instruments={"drums": ("drums.lofi",), "bass": ("bass.electric.finger", "bass.sub", "bass.upright.soft"),
                     "chords": ("keys.rhodes", "keys.fm.soft", "piano.upright"), "pad": ("pad.lofi", "pad.warm"), "texture": ("fx.vinyl",),
                     "melody": ("perc.vibraphone", "piano.upright", "guitar.electric.jazz", "keys.musicbox")},
        drums={"kick": ("x.........x.....", "x......x.x......", "x.....x...x.....", "x.........xx....|x.......x.....x.", "x..x......x.....|x.x.......x....."),
               "snare": ("....x.......x...",),
               "hat": ("x.x.x.x.x.x.x.x.", "x.x.x.x.x.x.x?x.", "x.x.x?x.x.x.x.xx")},
        b_drums={"shaker": ("ggoggggoggoggggo",)},
        fills=({"snare": "..g?"}, {"kick": "x.x."}, {"snare": "g.gg", "kick": "...."}),
        ghosts=((9, 15), 0.25), swing=(59, 66),
        timing={"kick": (3, 6), "snare": (17, 5), "hat": (-4, 8), "bass": (8, 7), "chords": (10, 9), "melody": (16, 10)},
        hat_accent=(0.8, 0.5, 0.65, 0.5),
        comp=("x---------------", "x-------..x-----", "x-----x-----x---"), voicing=(52, 74, 4, True), strum_ms=18,
        bass=("kick",), bass_range=(31, 45),
        melody=("..x---x-x-------", "x---x---..x-----", "....x-x-x---x---"), melody_range=(69, 84), pad=True,
        fx={"drums": (_fx("crush", bits=11, rateHz=22000, mix=0.3), _fx("filter", mode="lp", freq=11000)),
            "chords": (_fx("tremolo", rate=3.6, depth=0.16), _fx("filter", mode="lp", freq=5200), _fx("saturation", drive=0.18, mix=0.5)),
            "melody": (_fx("filter", mode="lp", freq=6000),)},
    ),
    Genre(
        "trap", "Trap", "trap|trap soul|808", (130, 150), ("C# minor", "F minor", "G minor", "A minor", "D# minor"),
        minor=("i_bVI", "i_bVI_i_bVII", "i_iv", "i_bVI_bIII_bVII", "i_bII"),
        major=("I_vi_IV_V", "vi_IV_I_V", "IVmaj7_iii7_vi7_vi7"),
        instruments={"drums": ("drums.trap", "drums.808"), "bass": ("bass.808", "bass.808.dist"),
                     "chords": ("pad.dark", "piano.grand", "strings.ensemble", "choir.oo"),
                     "melody": ("bell.fm", "bell.crystal", "pluck.glass", "winds.flute")},
        drums={"kick": ("x......x..x.....|x..x......x.....", "x.........x...x.|..x.....x.x.....", "x..x....x.......|x.....x...x..x..", "x......x.x......|.x........x..x.."),
               "clap": ("........X.......",),
               "hat": ("x.x.x.x.x.x.x.x.|x.x.x.x.x.x.3.x.", "x.x.x.x.x.xxx.x.|x.x.x.x.x.x.x.6.", "x.x.x.3.x.x.x.x.|x.x.x.x.x.x.x.44", "x.x.x.x.3.x.x.x.|x.x.6.x.x.x.3.3.")},
        b_drums={"openhat": ("..........x.....",), "rim": ("..............x.|...x............",)},
        fills=({"snare": "x.3."}, {"clap": "..x.x.xx"}, {"hat": "4488"}, {"snare": "..x.", "kick": "...."}),
        timing={"hat": (0, 1.5), "clap": (2, 1), "melody": (4, 3)},
        hat_accent=(1.0, 0.6, 0.8, 0.6), chord_bars=2, comp=("hold",), voicing=(52, 72, 3, False),
        bass=("808",), bass_range=(29, 41),
        melody=("x--x--x-....x-x-", "x-x-..x-x---x...", "x---..x-x-..x-x-"), melody_range=(70, 87), split_kick=True, duck=3, intro=(),
        fx={"drums": (_fx("eq", lowFreq=60, lowGain=-4, highFreq=10000, highGain=-3),),
            "bass": (_fx("saturation", drive=0.2, mix=0.5),), "chords": (_fx("filter", mode="lp", freq=4500),)},
    ),
    Genre(
        "drill", "Drill", "drill|uk drill|ny drill", (138, 146), ("C minor", "F# minor", "G minor", "E minor"),
        minor=("i_bVI_iv_v", "i_bVII_bVI_V", "i_i_bVI_bVII", "i_bVI_bVII_V"),
        major=("vi_IV_I_V", "vi_V_IV_iii"),
        instruments={"drums": ("drums.trap", "drums.808"), "bass": ("bass.808.dist", "bass.808"),
                     "chords": ("piano.grand", "strings.ensemble", "choir.oo"), "melody": ("bell.church", "strings.violins", "piano.grand", "winds.flute")},
        drums={"kick": ("x.......x.x.....|.x.....x..x.....", "x..x......x.....|......x.x.....x.", "x.........x..x..|x..x......x....."),
               "snare": ("........X.......|............X...",),
               "hat": ("x..x..x.x..x..x.|x..x..x.x..x..x.", "x..x..x.x..x..x.|x..x..x.x..x.3x.", "x..x..x.x..x..x.|x..x..x.x..3..x3")},
        b_drums={"openhat": ("..............x.",), "rim": (".....x.....x....",)},
        fills=({"snare": "..xx"}, {"hat": "3.3."}, {"snare": "x..x..x.", "kick": "........"}),
        timing={"hat": (0, 2), "snare": (3, 1.5), "melody": (3, 3)},
        hat_accent=(1.0, 0.7, 0.85, 0.7), comp=("hold", "x-------x-------"), voicing=(50, 72, 3, False),
        bass=("808",), bass_range=(29, 41),
        melody=("x--x--x-x--x--x-", "x-..x-x-..x-x---", "x-----x-----x-x-"), melody_range=(65, 82), split_kick=True, duck=3, intro=(),
        fx={"drums": (_fx("eq", lowFreq=60, lowGain=-4, highFreq=10000, highGain=-3),)},
    ),
    Genre(
        "house", "House", "house|deep house|tech house|club|dance", (120, 127), _HOUSE_KEYS,
        minor=("i7_bVII_bVImaj7_bVII", "i9_iv9", "bVImaj7_bVII_i7_i7", "i7_v7_bVImaj7_iv7"),
        major=("ii7_V7_Imaj7_vi7", "IVmaj7_iii7_ii7_iii7", "Imaj7_IVmaj7"),
        instruments={"drums": ("drums.house", "drums.909"), "bass": ("bass.house", "bass.analog"),
                     "chords": ("synth.stab", "organ.house", "keys.rhodes"), "pad": ("pad.warm", "pad.strings", "pad.air"),
                     "melody": ("pluck.soft", "keys.dx", "lead.square", "pluck.supersaw")},
        drums={"kick": ("x...x...x...x...",), "clap": ("....x.......x...",), "openhat": ("..x...x...x...x.",),
               "hat": ("xg.gxg.gxg.gxg.g", "gg.ggg.ggg.ggg.g", "x...x...x...x..o", ".g.g.g.g.g.g.g.g")},
        b_drums={"shaker": ("gogogogogogogogo", "ggoxggoxggoxggox"), "rim": ("...x......x.....", ".......x.......x", "......?..x......")},
        fills=({"clap": "x.xx"}, {"snare": "x.x.xxxx", "kick": "x...x..."}, {"kick": "x.x.", "openhat": "...."}),
        swing=(53, 58), timing={"kick": (0, 1), "clap": (6, 2), "hat": (0, 4), "openhat": (2, 3), "shaker": (-3, 4), "chords": (4, 3)},
        comp=("..x...x...x...x.", "x..x..x...x..x..", "...x..x....x..x.", "..x-.....x-..x-."), voicing=(55, 76, 4, False),
        bass=("..r...r...r...r.", "..rr..r...rr..r.", "..r...o...r..r.p", ".rr..r.r.rr..r.o"), bass_link="off", bass_range=(33, 45),
        melody=("..x-..x-x-......", "x..x..x...x-x-..", "......x-x-..x---"), pad=True, split_kick=True, duck=7,
        intro=("kick", "hat", "shaker"),
        fx={"chords": (_fx("chorus", rate=0.5, depth=0.35, mix=0.3),)},
    ),
    Genre(
        "techno", "Techno", "techno|minimal|peak time|warehouse", (128, 136), ("A minor", "F minor", "E minor", "G minor"),
        minor=("i_i_i_i", "i_i_bVI_bVII", "i_bII", "i7_i7_iv7_i7"),
        major=("I_I_IV_I", "I_IV"),
        instruments={"drums": ("drums.909",), "bass": ("bass.analog", "bass.acid", "bass.sub"),
                     "chords": ("synth.stab", "synth.poly"), "pad": ("pad.dark", "pad.sweep"), "melody": ("synth.arp", "pluck.square", "lead.chip")},
        drums={"kick": ("x...x...x...x...",), "clap": ("....x.......x...", "............x..."), "openhat": ("..x...x...x...x.",),
               "hat": ("xogoxogoxogoxogo", "gg.ggg.ggg.ggg.g", "xg.gxg.gxg.gxg.g")},
        b_drums={"ride": ("..x...x...x...x.", "x.x.x.x.x.x.x.x."), "rim": ("...x......x.....", "......x.......x.|..x.......x..x..")},
        fills=({"snare": "2244"}, {"kick": "....", "clap": "x.x."}, {"snare": "g.g.x.xx"}),
        swing=(50, 54), timing={"kick": (0, 0.5), "clap": (3, 1), "hat": (0, 2), "openhat": (1, 2)},
        chord_bars=2, comp=("...x....x..x....", ".......x.......x", "x..x..x.........", "..x.....x.x....."), voicing=(52, 72, 3, False),
        bass=(".rrr.rrr.rrr.rrr", ".rr..rr..rr..rr.", "..rr..ro..rr..rf", ".r.r.r.r.r.o.r.r"), bass_link="off", bass_range=(31, 43),
        melody=("x.xx.x.x.xx.x.x.", "x..x..x.x..x..x.", "x.x..xx.x.x..x.x"), melody_range=(60, 79), pad=True, split_kick=True, duck=9,
        intro=("kick", "hat"),
        fx={"melody": (_fx("filter", mode="lp", freq=3500, q=1.6),)},
    ),
    Genre(
        "dnb", "Drum and bass", "dnb|d&b|drum and bass|drum & bass|drum n bass|drumnbass|jungle|liquid", (170, 176),
        ("F minor", "E minor", "A minor", "D minor"),
        minor=("i9_bVImaj7", "i7_bIIImaj7_bVImaj7_iv7", "iv9_v7_bVImaj7_i7"),
        major=("Imaj7_vi7", "IVmaj7_iii7_vi7_ii7"),
        instruments={"drums": ("drums.standard", "drums.rock", "drums.909"), "bass": ("bass.reese", "bass.sub"),
                     "chords": ("keys.rhodes", "keys.dx"), "pad": ("pad.air", "pad.warm"), "melody": ("pluck.glass", "keys.dx", "lead.sine")},
        drums={"kick": ("x.........x.....", "x.........xx....", "x.x.......x.....|..x.......x.....", "x.........x.....|x.x.......x....."),
               "snare": ("....X.......X...",), "hat": ("x.x.x.x.x.x.x.x.", "x.x.x.xxx.x.x.xx", "x.xxx.x.x.xxx.x.")},
        b_drums={"ride": ("x.x.x.x.x.x.x.x.",), "openhat": ("..............x.",)},
        fills=({"snare": "x.xx"}, {"snare": ".g.gx.xx", "kick": "x......."}, {"snare": "x..x..x.", "kick": "..x..x.."}),
        ghosts=((7, 9, 15), 0.55), swing=(50, 53),
        timing={"snare": (2, 1.5), "hat": (-2, 3), "melody": (5, 4)},
        chord_bars=2, comp=("x---------------", "x-----x---------"), voicing=(55, 76, 4, True),
        bass=("kick",), bass_range=(29, 41),
        melody=("x-----x-....x---", "....x---x-x-----", "x-x---......x-x-"), pad=True, split_kick=True, duck=4,
        intro=("hat", "ride"),
    ),
    Genre(
        "reggaeton", "Reggaeton", "reggaeton|reggaetón|reggeton|dembow|latin urban|urbano", (88, 98),  # it
        ("A minor", "D minor", "G minor", "E minor", "B minor"),
        minor=("i_bVI_bIII_bVII", "iv_i_v_i", "i_iv_bVII_bIII", "i_bVII_bVI_V"),
        major=("I_V_vi_IV", "vi_IV_I_V"),
        instruments={"drums": ("drums.808", "drums.trap"), "perc": ("drums.percussion",), "bass": ("bass.sub", "bass.808"),
                     "chords": ("pluck.square", "pluck.supersaw", "synth.poly"), "melody": ("pluck.soft", "perc.marimba", "lead.square")},
        drums={"kick": ("x...x...x...x...",), "snare": ("...x..x....x..x.",),
               "hat": ("x.x.x.x.x.x.x.x.", "..x...x...x...x.", "x.x.x.x.x.x.x.xx")},
        b_drums={"clap": ("............x...",), "shaker": ("ggogggogggogggog",), "conga": ("..............x.|.....x........x.",)},
        fills=({"snare": "x.xx"}, {"timbale": "x.xxx.x.", "kick": "x..."}, {"kick": "....", "snare": "x.x."}),
        timing={"snare": (3, 2), "hat": (-1, 3), "conga": (5, 5), "melody": (5, 4)},
        comp=("x..x..x.x..x..x.", "...x..x....x..x.", "x-.x-.x-x-.x-.x-"), voicing=(55, 76, 3, False),
        bass=("r--r..r.r--r..r.", "r.....r.r.....r.", "r--r..f.r--r..o."), bass_range=(33, 45),
        melody=("x..x..x-x..x..x-", "x-x-..x-....x-x-", "..x-x-x-..x-x---"), split_kick=True, duck=5, intro=("hat", "shaker"),
    ),
    Genre(
        "afrobeat", "Afrobeat", "afrobeat|afrobeats|afro|afro pop|amapiano", (100, 112),
        ("F# minor", "C major", "Bb major", "G minor", "A major"),
        minor=("i7_iv7_bVII_bIII", "i_bVI_bVII_i", "iv7_v7_i7_bVImaj7"),
        major=("I_IV_vi_V", "IVmaj7_iii7_vi7_V", "vi7_IVmaj7_I_V"),
        instruments={"drums": ("drums.808", "drums.standard"), "perc": ("drums.percussion",), "bass": ("bass.electric.finger", "bass.sub"),
                     "chords": ("guitar.electric.clean", "keys.rhodes", "guitar.acoustic"), "pad": ("pad.warm",),
                     "melody": ("perc.marimba", "world.kalimba", "winds.flute", "perc.steeldrum")},
        drums={"kick": ("x..x....x..x....", "x.....x.x.......|x.....x...x.....", "x...x.....x.x...|x..x....x......."),
               "rim": ("...x..x....x..x.", "......x.......x.|...x..x...x.....", "..x..x....x..x.."),
               "hat": ("x.x.x.x.x.x.x.x.", "xgxgxgxgxgxgxgxg")},
        b_drums={"shaker": ("ogxgogxgogxgogxg",), "conga": ("..x..x..o...x.x.", "...x...x..x...xx"), "clap": ("............x...",)},
        fills=({"rim": "x.xx"}, {"timbale": "x.x.xxx.", "kick": "x......."}, {"kick": "x..x", "openhat": "..x."}),
        ghosts=((), 0.0), swing=(54, 59),
        timing={"kick": (0, 3), "rim": (6, 4), "hat": (-3, 4), "conga": (4, 5), "bass": (3, 4), "chords": (5, 5)},
        comp=("x..x..x...x..x..", ".x..x..x.x..x...", "x.x..x.x..x.x..."), voicing=(55, 76, 3, False), strum_ms=6,
        bass=("r.....r.r.....r.", "r..r....r.f...o.", "r.....r...r..f.p"), bass_range=(33, 47),
        melody=("x..x..x...x..x..", "..x.x..x..x.x...", "x.x...x.x..x...."), split_kick=False, pad=True, intro=("hat", "shaker", "rim"),
    ),
    Genre(
        "pop", "Pop", "pop|synth pop|synthpop|canzone|indie pop", (96, 120),  # it
        ("C major", "G major", "D major", "F major", "A minor", "E minor"),
        minor=("i_bVI_bIII_bVII", "i_bVII_bVI_bVII", "bVI_bVII_i_i", "i_iv_bVI_bVII"),
        major=("I_V_vi_IV", "vi_IV_I_V", "I_vi_IV_V", "I_iii_IV_iv", "IV_V_iii_vi"),
        instruments={"drums": ("drums.standard", "drums.80s", "drums.room"), "bass": ("bass.electric.finger", "bass.electric.picked", "bass.analog"),
                     "chords": ("piano.grand", "guitar.acoustic", "synth.poly"), "pad": ("pad.warm", "strings.ensemble"),
                     "melody": ("keys.dx", "pluck.soft", "lead.sine", "winds.flute")},
        drums={"kick": ("x.......x.x.....", "x.......x.......", "x.....x.x.......|x.......x.x.....", "x..x....x.x....."),
               "snare": ("....X.......X...",), "hat": ("x.x.x.x.x.x.x.x.",)},
        b_drums={"tamb": ("x.o.x.o.x.o.x.o.", "....x.......x..."), "openhat": ("..............x.",)},
        fills=({"snare": "x.xx"}, {"tomhigh": "xx......", "tom": "..xx....", "floortom": "....xxx.", "kick": "......x.", "hat": "........"}, {"snare": "..x.", "openhat": "...x"}),
        timing={"snare": (4, 2), "hat": (0, 3), "chords": (3, 5), "melody": (6, 6)},
        comp=("x---x---x---x---", "x-x-x-x-x-x-x-x-", "x-----x-....x---", "x--x--x-x--x--x-"), voicing=(55, 76, 4, False),
        bass=("kick", "r.r.r.r.r.r.r.r.", "r-----r-r-------"), bass_range=(33, 47),
        melody=("x-x-x---..x-x---", "..x-x-x-x-----..", "x-----x-x-x-x---"), melody_range=(65, 81), pad=True, intro=("hat",),
    ),
    Genre(
        "rock", "Rock", "rock|indie rock|hard rock|garage|punk", (108, 140), ("E minor", "A major", "E major", "D major", "A minor"),
        minor=("i_bVII_bVI_bVII", "i_bIII_bVII_iv", "i_bVI_bVII_i", "i_iv_bVII_bIII"),
        major=("I_bVII_IV_I", "I_IV_V_IV", "vi_IV_I_V", "I_V_IV_IV"),
        instruments={"drums": ("drums.rock",), "bass": ("bass.electric.picked", "bass.electric.finger"),
                     "chords": ("guitar.electric.overdrive", "guitar.electric.distortion"),
                     "melody": ("guitar.electric.clean", "organ.hammond.rock", "guitar.electric.overdrive")},
        drums={"kick": ("x.......x.x.....", "x.......xx......", "x.x.....x.x.....", "x......x.x......"),
               "snare": ("....X.......X...",), "hat": ("x.x.x.x.x.x.x.x.",)},
        b_drums={"ride": ("x.x.x.x.x.x.x.x.",)},
        fills=({"snare": "xxxx", "hat": "...."}, {"tomhigh": "xxx.....", "tom": "...xx...", "floortom": ".....xxx", "hat": "........", "ride": "........"},
               {"snare": "x.x.", "kick": ".x.x"}),
        timing={"kick": (0, 4), "snare": (3, 4), "hat": (-2, 5), "bass": (0, 5), "chords": (-2, 6), "melody": (4, 7)},
        hat_accent=(1.0, 0.6, 0.75, 0.6),
        comp=("x-x-x-x-x-x-x-x-", "x-------x-----x-", "x--x--x-x-x-x-x-", "x-----x-....x-x-"), voicing=(40, 60, 3, False), strum_ms=7, power=True,
        bass=("r.r.r.r.r.r.r.r.", "r.r.r.r.r.r.r.p.", "r--r--r.r.r.r.r."), bass_range=(28, 40),
        melody=("x---x-x-x-------", "x-x---x-....x-x-", "x-----..x-x-x---"), melody_range=(64, 79), intro=("hat",),
        fx={"chords": (_fx("eq", lowGain=-3, midGain=-2, midFreq=600),)},
    ),
    Genre(
        "jazz", "Jazz (swing)", "jazz|swing|bebop|quartet|quartetto", (112, 170), ("F major", "Bb major", "C major", "Eb major", "D minor", "G minor"),  # it
        minor=("ii7b5_V7_i7_i7", "i7_iv7_ii7b5_V7", "i7_bVImaj7_ii7b5_V7b9"),
        major=("ii7_V7_Imaj7_vi7", "Imaj7_vi7_ii7_V7", "IVmaj7_iv7_iii7_VI7", "iii7_VI7_ii7_V7"),
        instruments={"drums": ("drums.jazz", "drums.brush"), "bass": ("bass.upright",), "chords": ("piano.grand", "piano.upright", "keys.rhodes"),
                     "melody": ("winds.sax.tenor", "brass.trumpet.muted", "perc.vibraphone", "winds.clarinet")},
        drums={"ride": ("x...x.o.x...x.o.",), "pedal": ("....x.......x...",), "kick": ("g...g...g...g...",),
               "snare": (".......g.....g..|..g....?....g.?.", "......g?......g.|.?....g.......g.", "...........?..g.|......g.....?...")},
        b_drums={"rim": ("............x...",)},
        fills=({"snare": "g.gx"}, {"snare": "x.g.gx.x", "kick": "......x."}, {"tom": "..x.....", "floortom": "....x.x."}),
        swing8=(61, 66), timing={"ride": (-5, 3), "pedal": (3, 3), "kick": (0, 5), "snare": (5, 9), "bass": (-4, 6), "chords": (8, 12), "melody": (14, 12)},
        hat_accent=(1.0, 0.75, 0.9, 0.75),
        comp=("x-....x-........", "......x-....x-..", "..x-........x-..", "x---.....x-.....", "....x-....^-...."), voicing=(52, 72, 4, True),
        bass=("walk",), bass_link="free", bass_range=(31, 46),
        melody=("x-x-x-x-x---....", "..x-x-x-..x-x---", "x--x..x-x-x-....", "....x-x-x-x-x-x-"), melody_range=(62, 81),
        intro=("ride", "pedal"), crash=False,
    ),
    Genre(
        "bossanova", "Bossa nova", "bossa|bossa nova|bossanova|brazil|brazilian|brasile", (122, 144), ("C major", "F major", "A minor", "D minor", "G major"),  # it
        minor=("i7_iv7_ii7b5_V7", "i9_i9_iv9_iv9", "i7_bVImaj7_ii7b5_V7b9"),
        major=("Imaj7_Imaj7_II7_II7_ii7_V7_Imaj7_Imaj7", "Imaj7_vi7_ii7_V7", "ii7_V7_Imaj7_VI7", "Imaj9_ii9_iii7_VI7b9"),
        instruments={"drums": ("drums.brush", "drums.jazz"), "bass": ("bass.upright.soft", "bass.upright"),
                     "chords": ("guitar.classical",), "pad": ("strings.ensemble",), "melody": ("winds.flute", "winds.sax.tenor", "piano.grand")},
        drums={"kick": ("x..ox..ox..ox..o",), "rim": ("x..x..x...x..x..|..x..x...x..x...", "..x..x....x..x..|x..x..x...x..x.."),
               "hat": ("x.x.x.x.x.x.x.x.", "xgogxgogxgogxgog")},
        b_drums={"shaker": ("gogxgogxgogxgogx",)},
        fills=({"rim": "x.xx"}, {"kick": "x..x", "snare": "..g."}),
        swing=(50, 53), timing={"kick": (0, 4), "rim": (4, 5), "hat": (-2, 4), "bass": (2, 4), "chords": (3, 8), "melody": (14, 10)},
        hat_accent=(0.7, 0.5, 0.65, 0.5),
        comp=("x..x..x...x..x..|..x..x...x..x...", "x.x..x.x..x..x..|.x..x..x.x..x..^", "x..x..x.x..x..x."), voicing=(52, 71, 4, True), strum_ms=12,
        bass=("r-----f-f-----r-", "r-----f-r-----f-"), bass_range=(33, 45),
        melody=("x--x--x---------", "..x-x--x--x-----", "x-----x-x--x--x-"), melody_range=(65, 81), intro=("hat",), crash=False,
    ),
    Genre(
        "funk", "Funk", "funk|funky|p-funk|soul funk", (96, 114), ("E minor", "A minor", "D minor", "G minor", "E major"),
        minor=("i9_iv9", "i7_i7_iv7_iv7", "i7_bIII_iv7_i7", "i9_i9_bVII_IV9"),
        major=("I7_IV7", "I9_I9_IV9_I9", "ii7_V9"),
        instruments={"drums": ("drums.room", "drums.standard", "drums.rock"), "bass": ("bass.electric.slap", "bass.electric.finger"),
                     "chords": ("guitar.funk", "keys.clavinet"), "pad": ("organ.hammond.percussive", "keys.rhodes"),
                     "melody": ("brass.section", "winds.sax.tenor", "lead.moog")},
        drums={"kick": ("x.x.......x..x..", "x......x..x....x", "x..x....x.x.....|x.x.......x..x.."),
               "snare": ("....X.......X...",), "hat": ("xxxxxxxxxxxxxxxx", "x.xxx.xxx.xxx.xx")},
        b_drums={"openhat": ("......x.........", "..............x."), "tamb": ("....x.......x...",)},
        fills=({"snare": "g.xx", "hat": "...."}, {"snare": ".x.xg.xx", "kick": "x.x....."}, {"tom": "x.x.....", "floortom": "....x.x.", "hat": "........"}),
        ghosts=((6, 7, 9, 11, 14, 15), 0.45), swing=(54, 59),
        timing={"kick": (-2, 3), "snare": (5, 3), "hat": (0, 4), "bass": (0, 5), "chords": (-3, 4)},
        hat_accent=(1.0, 0.4, 0.7, 0.45),
        comp=("..x..x.x..x..x.x", "x..x..x..x.x....", ".x.x..x..x.x..x.", "..xx..x...xx..x."), voicing=(57, 76, 4, True), strum_ms=5,
        bass=("r..r..o...r.o..p", "r.o...r..r.o.f.p", "rr.o..r...r.r.o."), bass_range=(28, 40),
        melody=("x.x...x-........", "........x.x.x-..", "..x-..x-..x.x..."), melody_range=(62, 79), pad=True, intro=("hat",),
    ),
    Genre(
        "disco", "Disco", "disco|nu disco|disco music|anni 70", (112, 124), ("A minor", "F major", "C major", "G minor", "D minor"),  # it
        minor=("i7_iv7_bVII_bIII", "iv7_bVII7_bIIImaj7_bVImaj7", "i9_iv9"),
        major=("Imaj7_vi7_ii7_V7", "ii7_V7_iii7_vi7", "IVmaj7_iii7_ii7_V7"),
        instruments={"drums": ("drums.standard", "drums.80s"), "bass": ("bass.electric.finger", "bass.electric.picked"),
                     "chords": ("guitar.funk", "keys.rhodes", "guitar.electric.clean"), "pad": ("strings.ensemble", "strings.synth"),
                     "melody": ("strings.violins", "brass.section", "lead.sine")},
        drums={"kick": ("x...x...x...x...",), "snare": ("....x.......x...",), "openhat": ("..x...x...x...x.",),
               "hat": ("xg.gxg.gxg.gxg.g", "x...x...x...x...")},
        b_drums={"clap": ("....x.......x...",), "tamb": ("ggxgggxgggxgggxg",)},
        fills=({"snare": "xxxx", "openhat": "...."}, {"tomhigh": "x.x.....", "tom": "....x.x.", "kick": "x...x...", "openhat": "........"}),
        swing=(50, 53), timing={"kick": (0, 2), "snare": (4, 2), "hat": (0, 3), "chords": (0, 5), "melody": (4, 5)},
        comp=("..x...x...x...x.", "..x..xx...x..xx.", "..xx..x...xx..x."), voicing=(57, 76, 4, False), strum_ms=5,
        bass=("r.o.r.o.r.o.r.o.", "r.o.r.o.r.o.f.p.", "r..or.o.r..or.o."), bass_range=(33, 45),
        melody=("x-------..x-x---", "..x-x-x-x-------", "x-----x-x---x---"), melody_range=(67, 84), pad=True, split_kick=True, duck=3,
        intro=("kick", "hat"),
    ),
    Genre(
        "synthwave", "Synthwave", "synthwave|retrowave|outrun|anni 80|80s", (86, 112), ("A minor", "F# minor", "E minor", "C minor", "D minor"),  # it
        minor=("i_bVI_bIII_bVII", "bVI_bVII_i_i", "i_bVII_bVI_bVII", "iv_bVI_i_bVII"),
        major=("I_V_vi_IV", "IV_V_vi_vi"),
        instruments={"drums": ("drums.80s",), "bass": ("bass.analog", "bass.fm"), "chords": ("synth.poly", "strings.synth"),
                     "pad": ("pad.warm", "pad.sweep"), "arp": ("synth.arp",), "melody": ("lead.saw", "lead.supersaw", "lead.square")},
        drums={"kick": ("x.......x.......", "x...x...x...x...", "x.......x.x....."), "snare": ("....X.......X...",),
               "hat": ("x.x.x.x.x.x.x.x.", "x.xxx.xxx.xxx.xx")},
        b_drums={"openhat": ("..x...x...x...x.",), "clap": ("....x.......x...",)},
        fills=({"tomhigh": "xx......", "tom": "..xx....", "floortom": "....xxxx", "hat": "........"}, {"snare": "x.xx"}),
        timing={"hat": (0, 1.5), "snare": (2, 1)},
        chord_bars=1, comp=("hold", "x-------x-------"), voicing=(55, 76, 4, False),
        bass=("r.r.r.r.r.r.r.r.", "r.r.r.o.r.r.r.o.", "rrr.rrr.rrr.rrr."), bass_range=(31, 43),
        melody=("x-----x-x-------", "x---x-x-x---x---", "..x-x---x-----x-"), arp="16", pad=True, split_kick=True, duck=6,
        intro=(),
        fx={"drums": (_fx("reverb", space="plate", mix=0.14, decay=1.2),), "chords": (_fx("chorus", rate=0.6, depth=0.5, mix=0.4),)},
    ),
    Genre(
        "ambient", "Ambient", "ambient|atmosphere|drone|meditation|relaxing|cinematic|atmosfera|meditazione|rilassante|cinematico", (60, 78),  # it
        ("D major", "C major", "A minor", "E minor", "F major"),
        minor=("i9_bVImaj7_bIIImaj7_bVIIadd9", "i9_iv9", "bVImaj7_bVII_i9_i9"),
        major=("Imaj9_IVmaj7_vi9_IVmaj9", "Iadd9_iii7_IVmaj7_ii9", "Imaj7_IVmaj7"),
        instruments={"bass": ("bass.sub",), "chords": ("pad.warm", "pad.glass", "choir.oo"), "pad": ("pad.air", "pad.glass"),
                     "melody": ("bell.crystal", "keys.celesta", "pluck.glass", "piano.upright")},
        chord_bars=2, comp=("hold",), voicing=(52, 76, 4, False), bass=("drone",), bass_link="free", bass_range=(33, 45),
        melody=("x-------........", "......x-----....", "....x---..x-----"), melody_range=(72, 91), pad=True, crash=False, intro=(),
        fx={"melody": (_fx("delay", timeMs=640, feedback=0.45, mix=0.3, pingpong=1), _fx("reverb", space="cathedral", mix=0.4, decay=6)),
            "chords": (_fx("reverb", space="cathedral", mix=0.3, decay=5),)},
    ),
)}
