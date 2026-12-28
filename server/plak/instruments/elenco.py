"""The instrument table. One row per instrument: the name people read, then the other fields separated by «|»:

id | engine | fallback GM | quality | range | search words (Italian and English, with synonyms) | initial values and options

Engines: p:<pack>[/<instrument>] samples, o:<registration> organ, g:<bank>:<program> FluidSynth, s:<patch> synth, c:<string> string, t:<texture> ambient noise.
Empty range = the pack's one. Options: mono, kit, or name=value to change the initial value of a parameter.
A «# Family» line holds for the rows that follow; it is the family id, stored and compared as it is (the labels are in `catalog.FAMILIES`).
"""
from __future__ import annotations

from plak.core.lang import mark

TABELLA: tuple[str | tuple[str, str], ...] = (
    "# Organi",  # it
    (mark("Pipe organ, full"), "organ.church.plenum | o:pieno | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, organo a canne, plenum, ripieno, cattedrale, cathedral, bach, liturgico, messa |"),  # it
    (mark("Pipe organ, tutti with reeds"), "organ.church.tutti | o:tutti | 8:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, full organ, grand'organo, maestoso, toccata, matrimonio, marcia nuziale |"),  # it
    (mark("Pipe organ, principals"), "organ.church.principals | o:principali | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, principals, diapason, corale, inno, hymn |"),  # it
    (mark("Pipe organ, 8' principal"), "organ.church.principal8 | o:principale8 | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, open diapason, solo |"),  # it
    (mark("Pipe organ, flutes"), "organ.church.flutes | o:flauti | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, flutes, bordone, gedackt, stopped flute, dolce, meditazione |"),  # it
    (mark("Pipe organ, soft 8' flute"), "organ.church.flute8 | o:flauto dolce | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, flute stop, soffice, soft, preghiera |"),  # it
    (mark("Pipe organ, strings and celeste"), "organ.church.strings | o:archi | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, salicional, gamba, voix celeste, string stops, romantico |"),  # it
    (mark("Pipe organ, reeds"), "organ.church.reeds | o:ance | 8:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, reeds, trumpet stop, tromba d'organo, fanfara |"),  # it
    (mark("Pipe organ, cornet"), "organ.church.cornet | o:cornetto | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, cornet, solo, barocco, baroque |"),  # it
    (mark("Pipe organ, cromorne"), "organ.church.cromorne | o:cromorno | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, krummhorn, cromorne, solo, barocco |"),  # it
    (mark("Pipe organ, oboe"), "organ.church.oboe | o:oboe | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, hautbois, oboe stop, solo |"),  # it
    (mark("Positive organ"), "organ.church.positive | o:positivo | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, chamber organ, positiv, basso continuo, cappella |"),  # it
    (mark("Pipe organ, pedals only"), "organ.church.pedal | o:pedale | 0:19 | 3 | 36-67 | organo da chiesa, church organ, pipe organ, pedal, bourdon 16, subbasso, bassi d'organo |"),  # it
    (mark("Renaissance portative organ"), "organ.renaissance | p:tastiere | 0:19 | 2 | | portative organ, organo medievale, regale, renaissance organ, organetto | spazio=0.25"),  # it
    (mark("Renaissance organ, all stops"), "organ.renaissance.full | p:tastiere | 0:19 | 2 | | portative organ, medievale, renaissance organ | spazio=0.25"),  # it
    (mark("Hammond organ"), "organ.hammond | g:0:16 | | 2 | 36-96 | organo elettrico, drawbar organ, electric organ, tonewheel, leslie, gospel, b3 | spazio=0.1"),  # it
    (mark("Percussive Hammond organ"), "organ.hammond.percussive | g:0:17 | | 2 | 36-96 | percussive organ, jazz organ, b3, organo jazz | spazio=0.1"),  # it
    (mark("Rock organ"), "organ.hammond.rock | g:0:18 | | 2 | 36-96 | rock organ, organo distorto, deep purple, overdrive organ | spazio=0.1"),  # it
    (mark("Harmonium"), "organ.reed | g:0:20 | | 2 | 36-96 | reed organ, harmonium, pump organ, organo ad ancia, organo a mantice | spazio=0.2"),  # it
    (mark("House organ"), "organ.house | s:keys.house.organ | | 2 | 36-96 | house organ, m1 organ, dance, garage, organo elettronico |"),  # it
    "# Tastiere",  # it
    (mark("Grand piano"), "piano.grand | p:pianoforte | 0:0 | 3 | 21-108 | piano, grand piano, pianoforte, steinway, yamaha c5, acustico, concerto, classico | spazio=0.12"),  # it
    (mark("Upright piano"), "piano.upright | p:tastiere | 0:0 | 3 | | upright piano, piano da casa, intimo, felt, vintage, knight | spazio=0.12"),  # it
    (mark("Bright piano"), "piano.bright | g:0:1 | | 1 | 21-108 | bright piano, pop piano, rock piano |"),  # it
    (mark("Honky-tonk piano"), "piano.honkytonk | g:0:3 | | 2 | 21-108 | honky tonk, saloon, scordato, ragtime, western, detuned piano |"),  # it
    (mark("Rhodes electric piano"), "keys.rhodes | p:tastiere | 0:4 | 3 | | rhodes, electric piano, e-piano, piano elettrico, neo soul, jazz, tine | spazio=0.1"),  # it
    (mark("Wurlitzer electric piano"), "keys.wurlitzer | p:tastiere | 0:4 | 3 | | wurlitzer, wurli, electric piano, piano elettrico, soul, supertramp | spazio=0.1"),  # it
    (mark("CP-80 electric grand"), "keys.cp80 | p:tastiere | 0:2 | 3 | | electric grand, cp80, yamaha, anni 80, 80s piano | spazio=0.1"),  # it
    (mark("Pianet"), "keys.pianet | p:tastiere | 0:4 | 2 | | hohner pianet, electric piano, piano elettrico, vintage | spazio=0.1"),  # it
    (mark("FM electric piano"), "keys.dx | s:keys.dx | 0:5 | 2 | 28-100 | dx7, fm piano, electric piano, ballad, anni 80, 80s |"),  # it
    (mark("Soft FM electric piano"), "keys.fm.soft | s:keys.fm.soft | 0:5 | 2 | 28-100 | soft electric piano, lofi keys, dolce, fm |"),  # it
    (mark("Clavinet"), "keys.clavinet | g:0:7 | | 2 | 36-96 | clavinet, funk, superstition, stevie wonder, clav |"),  # it
    (mark("French harpsichord"), "harpsichord.french | p:tastiere | 0:6 | 3 | | harpsichord, cembalo, barocco, baroque, bach, clavicembalo | spazio=0.18"),  # it
    (mark("Flemish harpsichord"), "harpsichord.flemish | p:tastiere | 8:6 | 3 | | harpsichord, cembalo, barocco, baroque, clavicembalo | spazio=0.18"),  # it
    (mark("Celesta"), "keys.celesta | p:intonate | 0:8 | 2 | | celesta, celeste, fata confetto, nutcracker, magico, natale | spazio=0.15"),  # it
    (mark("Music box"), "keys.musicbox | g:0:10 | | 2 | 48-103 | music box, carillon, scatola musicale, ninna nanna, lullaby | spazio=0.2"),  # it
    (mark("Accordion"), "accordion.button | p:tastiere | 0:21 | 3 | 45-86 | accordion, fisarmonica a bottoni, organetto, musette, valzer, folk, liscio | spazio=0.12"),  # it
    (mark("Bandoneon"), "accordion.bandoneon | g:0:23 | | 2 | 36-96 | bandoneon, tango, piazzolla, concertina | spazio=0.15"),  # it
    (mark("Musette accordion"), "accordion.italian | g:8:21 | | 2 | 41-96 | italian accordion, musette, liscio, valzer, parigi | spazio=0.12"),  # it
    "# Archi",  # it
    (mark("String orchestra"), "strings.ensemble | p:archi | 0:48 | 3 | | strings, string ensemble, archi, orchestra, sezione d'archi, cinematic, violini | spazio=0.1"),  # it
    (mark("Slow strings"), "strings.ensemble.slow | g:0:49 | | 2 | 36-96 | slow strings, string pad, archi morbidi, legato | spazio=0.15"),  # it
    (mark("First violins"), "strings.violins | p:archi | 20:48 | 3 | | violins, violin section, sezione di violini | spazio=0.1"),  # it
    (mark("Violas"), "strings.violas | p:archi | 30:48 | 3 | | violas, viola section, sezione di viole | spazio=0.1"),  # it
    (mark("Cellos"), "strings.cellos | p:archi | 40:48 | 3 | | cellos, celli, cello section, sezione di violoncelli | spazio=0.1"),  # it
    (mark("Bowed double basses"), "strings.basses | p:archi | 50:48 | 3 | | double basses, orchestral basses, contrabbassi, sezione | spazio=0.1"),  # it
    (mark("Solo violin"), "strings.violin | p:archi | 0:40 | 3 | | violin, solo violin, violino | mono spazio=0.15"),  # it
    (mark("Expressive solo violin"), "strings.violin.expressive | p:archi | 0:40 | 2 | | violin, solo violin, violino, vibrato, romantico | mono spazio=0.15"),  # it
    (mark("Solo viola"), "strings.viola | p:archi | 0:41 | 3 | | viola, solo viola | mono spazio=0.15"),  # it
    (mark("Solo cello"), "strings.cello | p:archi | 0:42 | 3 | | cello, solo cello, violoncello, bach suite | mono spazio=0.15"),  # it
    (mark("Solo bowed double bass"), "strings.contrabass | p:archi | 0:43 | 2 | | contrabass, double bass arco, bowed bass, contrabbasso | mono spazio=0.15"),  # it
    (mark("Fiddle"), "strings.fiddle | g:0:110 | | 2 | 55-96 | fiddle, irish, irlandese, country, bluegrass, folk violin | mono spazio=0.12"),  # it
    (mark("Pizzicato strings"), "strings.pizzicato | p:archi | 0:45 | 3 | | pizzicato, plucked strings, archi pizzicato | spazio=0.1"),  # it
    (mark("Tremolo strings"), "strings.tremolo | p:archi | 0:44 | 3 | | tremolo strings, suspense, tensione, thriller | spazio=0.1"),  # it
    (mark("Staccato strings"), "strings.staccato | p:archi | 0:48 | 3 | | staccato strings, spiccato, short strings, ritmico, epic | spazio=0.1"),  # it
    (mark("Col legno strings"), "strings.collegno | p:archi | 0:45 | 2 | | col legno, marte, percussivo, wood | spazio=0.1"),  # it
    (mark("Folk harp"), "strings.harp | p:corde | 0:46 | 3 | | harp, arpa, folk harp, celtic harp, arpa celtica, angelico | spazio=0.2"),  # it
    (mark("Concert harp"), "strings.harp.concert | g:0:46 | | 2 | 24-103 | concert harp, arpa classica, orchestral harp, glissando | spazio=0.15"),  # it
    (mark("Synth strings"), "strings.synth | s:pad.strings | 0:50 | 2 | 36-96 | synth strings, string machine, solina, disco strings, anni 70 |"),  # it
    (mark("Orchestra hit"), "strings.orchestrahit | g:0:55 | | 1 | 36-84 | orchestra hit, colpo d'orchestra, stab, anni 80 |"),  # it
    "# Fiati",  # it
    (mark("Flute"), "winds.flute | p:fiati | 0:73 | 3 | | flute, concert flute, flauto | mono spazio=0.12"),  # it
    (mark("Alto flute"), "winds.flute.alto | p:fiati | 0:73 | 2 | | alto flute, flauto in sol | mono spazio=0.12"),  # it
    (mark("Piccolo"), "winds.piccolo | p:fiati | 0:72 | 3 | | piccolo, ottavino, marcia, banda | mono spazio=0.12"),  # it
    (mark("Flute section"), "winds.flutes | p:fiati | 0:73 | 2 | | flutes, flute section, sezione | spazio=0.12"),  # it
    (mark("Oboe"), "winds.oboe | p:fiati | 0:68 | 3 | | oboe | mono spazio=0.12"),  # it
    (mark("English horn"), "winds.english.horn | p:fiati | 0:69 | 3 | | english horn, cor anglais | mono spazio=0.12"),  # it
    (mark("Clarinet"), "winds.clarinet | p:fiati | 0:71 | 3 | | clarinet, clarino, klezmer | mono spazio=0.12"),  # it
    (mark("Bass clarinet"), "winds.clarinet.bass | p:fiati | 0:71 | 2 | | bass clarinet, clarone | mono spazio=0.12"),  # it
    (mark("Clarinet section"), "winds.clarinets | p:fiati | 0:71 | 2 | | clarinets, section, sezione | spazio=0.12"),  # it
    (mark("Bassoon"), "winds.bassoon | p:fiati | 0:70 | 3 | | bassoon, fagotto | mono spazio=0.12"),  # it
    (mark("Contrabassoon"), "winds.contrabassoon | p:fiati | 0:70 | 2 | | contrabassoon, double bassoon | mono spazio=0.12"),  # it
    (mark("Woodwind section"), "winds.ensemble | p:fiati | 0:73 | 2 | | woodwinds, woodwind section, legni, sezione legni | spazio=0.12"),  # it
    (mark("Soprano sax"), "winds.sax.soprano | p:fiati | 0:64 | 2 | 56-88 | soprano sax, saxophone, sassofono | mono spazio=0.12"),  # it
    (mark("Alto sax"), "winds.sax.alto | p:fiati | 0:65 | 3 | 49-81 | alto sax, saxophone, sassofono, sax, jazz | mono spazio=0.12"),  # it
    (mark("Tenor sax"), "winds.sax.tenor | p:fiati | 0:66 | 3 | 44-76 | tenor sax, saxophone, sassofono, sax, jazz | mono spazio=0.12"),  # it
    (mark("Baritone sax"), "winds.sax.baritone | p:fiati | 0:67 | 2 | 36-69 | baritone sax, saxophone, sassofono, funk | mono spazio=0.12"),  # it
    (mark("Alto recorder"), "winds.recorder | p:fiati | 0:74 | 3 | | alto recorder, flauto dolce, flauto a becco, barocco, baroque | mono spazio=0.15"),  # it
    (mark("Soprano recorder"), "winds.recorder.soprano | p:fiati | 0:74 | 3 | | soprano recorder, flauto dolce, flauto a becco, scuola | mono spazio=0.15"),  # it
    (mark("Tenor recorder"), "winds.recorder.tenor | p:fiati | 0:74 | 3 | | tenor recorder, flauto dolce, flauto a becco | mono spazio=0.15"),  # it
    (mark("Bass recorder"), "winds.recorder.bass | p:fiati | 0:74 | 3 | | bass recorder, flauto dolce, flauto a becco | mono spazio=0.15"),  # it
    (mark("Harmonica"), "winds.harmonica | p:tastiere | 0:22 | 3 | | harmonica, blues harp, armonica, western, bob dylan | spazio=0.12"),  # it
    (mark("Pan flute"), "winds.panflute | g:0:75 | | 2 | 60-96 | pan flute, siringa, zampoña, ande, andes, peru | mono spazio=0.2"),  # it
    (mark("Whistle"), "winds.whistle | g:0:78 | | 2 | 60-96 | whistle, fischiettare, spaghetti western, morricone | mono spazio=0.2"),  # it
    (mark("Blown bottle"), "winds.bottle | g:0:76 | | 1 | 48-96 | blown bottle, bottiglia | mono spazio=0.15"),  # it
    "# Ottoni",  # it
    (mark("Trumpet"), "brass.trumpet | p:fiati | 0:56 | 3 | | trumpet, solo trumpet, tromba, jazz | mono spazio=0.12"),  # it
    (mark("Muted trumpet"), "brass.trumpet.muted | g:0:59 | | 2 | 54-86 | muted trumpet, harmon mute, sordina, miles davis, jazz | mono spazio=0.12"),  # it
    (mark("Trumpet section"), "brass.trumpets | p:fiati | 0:56 | 2 | | trumpets, trumpet section, squilli, fanfara | spazio=0.12"),  # it
    (mark("French horn"), "brass.horn | p:fiati | 0:60 | 3 | | french horn, horn, corno | mono spazio=0.12"),  # it
    (mark("French horn section"), "brass.horns | p:fiati | 0:60 | 3 | | french horns, horn section, epico, epic | spazio=0.12"),  # it
    (mark("Trombone"), "brass.trombone | p:fiati | 0:57 | 3 | | trombone, tenor trombone | mono spazio=0.12"),  # it
    (mark("Bass trombone"), "brass.trombone.bass | p:fiati | 0:57 | 2 | | bass trombone | mono spazio=0.12"),  # it
    (mark("Trombone section"), "brass.trombones | p:fiati | 0:57 | 2 | | trombones, trombone section | spazio=0.12"),  # it
    (mark("Tuba"), "brass.tuba | p:fiati | 0:58 | 3 | | tuba, bassotuba, banda | mono spazio=0.12"),  # it
    (mark("Orchestral brass"), "brass.ensemble | p:fiati | 0:61 | 3 | | brass, brass ensemble, ottoni, epic, cinematic, orchestra | spazio=0.12"),  # it
    (mark("Staccato brass"), "brass.staccato | p:fiati | 0:61 | 2 | | staccato brass, brass stabs, corti | spazio=0.12"),  # it
    (mark("Pop brass section"), "brass.section | g:0:61 | | 2 | 40-91 | brass section, horn section, funk, soul, big band, fiati pop | spazio=0.1"),  # it
    (mark("Synth brass"), "brass.synth | s:synth.brass | 0:62 | 2 | 36-91 | synth brass, jump, oberheim, anni 80, 80s |"),  # it
    "# Chitarre",  # it
    (mark("Classical guitar"), "guitar.classical | p:corde | 0:24 | 3 | | classical guitar, nylon guitar, spanish guitar, chitarra spagnola, flamenco, nylon | spazio=0.12"),  # it
    (mark("Acoustic guitar"), "guitar.acoustic | p:corde | 0:25 | 3 | | acoustic guitar, steel string, folk guitar, chitarra folk, corde di metallo | spazio=0.1"),  # it
    (mark("12-string guitar"), "guitar.acoustic.12 | g:8:25 | | 2 | 40-88 | 12 string guitar, twelve string, dodici corde | spazio=0.1"),  # it
    (mark("Clean electric guitar"), "guitar.electric.clean | p:corde | 0:27 | 3 | | clean electric guitar, stratocaster, chitarra pulita | spazio=0.1"),  # it
    (mark("Jazz guitar"), "guitar.electric.jazz | p:corde | 0:26 | 3 | | jazz guitar, semiacustica, archtop, wes montgomery | spazio=0.1"),  # it
    (mark("Mellow electric guitar"), "guitar.electric.emily | p:corde | 0:27 | 2 | 36-88 | electric guitar, dolce, indie, dream pop | spazio=0.1"),  # it
    (mark("Overdrive electric guitar"), "guitar.electric.overdrive | p:corde | 0:29 | 3 | | overdrive guitar, crunch, blues rock, chitarra distorta | spazio=0.08"),  # it
    (mark("Distorted electric guitar"), "guitar.electric.distortion | p:corde | 0:30 | 3 | | distortion guitar, metal, rock, heavy, chitarra distorta, power chord | spazio=0.08"),  # it
    (mark("Muted electric guitar"), "guitar.electric.muted | g:0:28 | | 2 | 40-88 | palm mute, muted guitar, funk, stoppata |"),  # it
    (mark("Funk guitar"), "guitar.funk | g:8:28 | | 1 | 40-88 | funk guitar, wah, disco, nile rodgers |"),  # it
    (mark("Hawaiian guitar"), "guitar.hawaiian | g:8:26 | | 2 | 40-88 | hawaiian guitar, lap steel, slide, pedal steel, hawaii | spazio=0.15"),  # it
    (mark("Guitar harmonics"), "guitar.harmonics | g:0:31 | | 1 | 48-84 | guitar harmonics, armonici | spazio=0.15"),  # it
    "# Bassi",  # it
    (mark("Fingered electric bass"), "bass.electric.finger | p:corde | 0:33 | 3 | | electric bass, finger bass, bass guitar, basso, fender | mono"),  # it
    (mark("Picked electric bass"), "bass.electric.picked | p:corde | 0:34 | 2 | | picked bass, pick bass, bass guitar, basso, punk, rock | mono"),  # it
    (mark("Fretless bass"), "bass.electric.fretless | g:0:35 | | 2 | 24-67 | fretless bass, jaco pastorius, senza tasti | mono"),  # it
    (mark("Slap bass"), "bass.electric.slap | g:0:36 | | 2 | 24-67 | slap bass, funk, pop | mono"),  # it
    (mark("Upright bass"), "bass.upright | p:corde | 0:32 | 3 | | upright bass, double bass, acoustic bass, walking bass, contrabbasso, jazz | mono spazio=0.06"),  # it
    (mark("Soft upright bass"), "bass.upright.soft | p:corde | 0:32 | 3 | 24-52 | upright bass, double bass, acoustic bass, contrabbasso, dolce | mono spazio=0.06"),  # it
    (mark("808 bass"), "bass.808 | s:bass.808 | 0:38 | 3 | 24-60 | 808, sub bass, trap, hip hop, drill, tr-808, sub | mono"),  # it
    (mark("Distorted 808 bass"), "bass.808.dist | s:bass.808.dist | 0:38 | 3 | 24-60 | distorted 808, phonk, trap, drill, saturato | mono"),  # it
    (mark("Sub bass"), "bass.sub | s:bass.sub | 0:38 | 3 | 24-60 | sub bass, sine bass, sinusoide, dub | mono"),  # it
    (mark("Analog bass"), "bass.analog | s:bass.analog | 0:38 | 3 | 24-67 | analog bass, moog bass, synth bass, basso sintetico | mono"),  # it
    (mark("303 acid bass"), "bass.acid | s:bass.acid | 0:39 | 3 | 24-72 | acid bass, tb-303, 303, acid house, techno | mono"),  # it
    (mark("Reese bass"), "bass.reese | s:bass.reese | 0:39 | 3 | 24-60 | reese, drum and bass, dnb, jungle, neurofunk | mono"),  # it
    (mark("House bass"), "bass.house | s:bass.house | 0:39 | 2 | 24-67 | house bass, deep house, garage, dance | mono"),  # it
    (mark("FM bass"), "bass.fm | s:bass.fm | 0:39 | 2 | 24-67 | fm bass, dx bass, anni 80, 80s, lately | mono"),  # it
    (mark("Growl bass"), "bass.growl | s:bass.growl | 0:39 | 2 | 24-60 | growl, wobble, dubstep, brostep | mono"),  # it
    "# Percussioni",  # it
    (mark("Timpani"), "perc.timpani | p:intonate | 0:47 | 3 | | timpani, kettledrums, orchestra, epico | spazio=0.15"),  # it
    (mark("Marimba"), "perc.marimba | p:intonate | 0:12 | 3 | | marimba, legno, mallets | spazio=0.15"),  # it
    (mark("Vibraphone"), "perc.vibraphone | p:intonate | 0:11 | 3 | | vibraphone, vibes, vibrafono, jazz, mallets | spazio=0.15"),  # it
    (mark("Bowed vibraphone"), "perc.vibraphone.bowed | p:intonate | 0:11 | 2 | | bowed vibraphone, etereo, ambient | spazio=0.25"),  # it
    (mark("Xylophone"), "perc.xylophone | p:intonate | 0:13 | 3 | | xylophone, silofono, xilofono, mallets | spazio=0.15"),  # it
    (mark("Glockenspiel"), "perc.glockenspiel | p:intonate | 0:9 | 3 | | glockenspiel, campanelli, orchestra bells, mallets | spazio=0.15"),  # it
    (mark("Tubular bells"), "perc.tubular | p:intonate | 0:14 | 3 | | tubular bells, chimes, campane, exorcist, oldfield | spazio=0.2"),  # it
    (mark("Hand chimes"), "perc.handchimes | p:intonate | 0:14 | 2 | | hand chimes, handbells, campanelle, natale, christmas | spazio=0.2"),  # it
    (mark("Crotales"), "perc.crotales | p:intonate | 0:9 | 2 | | crotales, antique cymbals, cimbali antichi | spazio=0.2"),  # it
    (mark("Steel drum"), "perc.steeldrum | p:intonate | 0:114 | 3 | | steel drum, steelpan, steel pan, caraibi, caribbean, trinidad, calypso | spazio=0.12"),  # it
    (mark("Church bell"), "perc.churchbell | g:8:14 | | 2 | 36-84 | church bell, campanile, rintocco | spazio=0.35"),  # it
    (mark("Pitched agogo"), "perc.agogo | g:0:113 | | 1 | 48-96 | agogo, samba, brasile |"),  # it
    (mark("Pitched wood block"), "perc.woodblock | g:0:115 | | 1 | 48-96 | woodblock, legnetto, temple blocks |"),  # it
    (mark("Reverse cymbal"), "perc.reversecymbal | g:0:119 | | 1 | 48-72 | reverse cymbal, riser, swell |"),  # it
    (mark("Percussion set"), "drums.percussion | p:percussioni | 128:0 | 3 | 35-83 | percussion, percussioni, congas, bongos, conga, bongo, shaker, tamburello, cajon, latin, orchestra | kit"),  # it
    "# Batterie",  # it
    (mark("Acoustic rock drums"), "drums.rock | p:batteria-rock | 128:16 | 3 | 35-81 | drums, drum kit, acoustic drums, batteria, rock, pop, vera | kit"),  # it
    (mark("Acoustic jazz drums"), "drums.jazz | p:batteria-jazz | 128:32 | 3 | 35-81 | jazz drums, jazz kit, batteria, swing, bebop, acoustic drums | kit"),  # it
    (mark("Standard drums"), "drums.standard | g:128:0 | | 2 | 35-81 | standard kit, general midi drums, batteria, pop, drums | kit"),  # it
    (mark("Room drums"), "drums.room | g:128:8 | | 2 | 35-81 | room kit, drums, batteria, ambiente | kit"),  # it
    (mark("Brushed drums"), "drums.brush | g:128:40 | | 2 | 35-81 | brush kit, brushes, spazzole, ballad, jazz, batteria | kit"),  # it
    (mark("Orchestral percussion"), "drums.orchestra | g:128:48 | | 2 | 27-88 | orchestra kit, cinematic percussion, gran cassa, bass drum, piatti | kit"),  # it
    (mark("808 electronic drums"), "drums.808 | p:elettroniche | 128:25 | 3 | 35-81 | tr-808, 808, drum machine, hip hop, electro, elettronica | kit"),  # it
    (mark("909 electronic drums"), "drums.909 | p:elettroniche | 128:24 | 3 | 35-81 | tr-909, 909, drum machine, techno, elettronica | kit"),  # it
    (mark("Trap drums"), "drums.trap | p:elettroniche | 128:25 | 3 | 35-81 | trap drums, drill, hip hop, hi-hat roll, elettronica | kit"),  # it
    (mark("House drums"), "drums.house | p:elettroniche | 128:24 | 3 | 35-81 | house drums, dance, edm, club, elettronica | kit"),  # it
    (mark("80s drums"), "drums.80s | p:elettroniche | 128:24 | 2 | 35-81 | 80s drums, gated snare, linndrum, synthwave, elettronica, anni 80 | kit"),  # it
    (mark("Lo-fi drums"), "drums.lofi | p:elettroniche | 128:25 | 3 | 35-81 | lofi drums, lo-fi, boom bap, chill, vinyl, hip hop | kit"),  # it
    "# Voci",  # it
    (mark("Choir, “ah”"), "choir.ah | p:voci | 0:52 | 3 | 40-86 | choir, coro, voci, aah, epic choir, cori, vocals, chiesa | spazio=0.3"),  # it
    (mark("Choir, “oo”"), "choir.oo | p:voci | 0:53 | 3 | 40-86 | choir, coro, voci, ooh, dolce, vocals | spazio=0.3"),  # it
    (mark("Choir, “oh”"), "choir.oh | p:voci | 0:52 | 3 | 40-86 | choir, coro, voci, epic choir, vocals | spazio=0.3"),  # it
    (mark("Choir, “ee”"), "choir.ee | p:voci | 0:52 | 2 | 40-86 | choir, coro, voci, vocals | spazio=0.3"),  # it
    (mark("Mixed chamber choir"), "choir.mixed | p:voci | 0:52 | 2 | | mixed choir, chorus, coro misto, chamber choir | spazio=0.2"),  # it
    (mark("Synth voice"), "choir.synth | g:0:54 | | 2 | 36-96 | synth voice, vocoder, voce elettronica | spazio=0.15"),  # it
    (mark("Solo vocalise"), "choir.solo | g:0:85 | | 1 | 48-84 | solo vox, voce sola, vocalise | mono spazio=0.2"),  # it
    (mark("Space voices"), "choir.space | g:0:91 | | 1 | 36-96 | space voice, etereo, ambient, fantascienza | spazio=0.2"),  # it
    "# Dal mondo",  # it
    (mark("Sitar"), "world.sitar | g:0:104 | | 2 | 41-84 | sitar, india, indiano, raga, ravi shankar | spazio=0.12"),  # it
    (mark("Tanpura"), "world.tanpura | c:world.tanpura | | 2 | 33-67 | tanpura, tambura, drone, bordone, india, indiano | spazio=0.12"),  # it
    (mark("Sarod"), "world.sarod | c:world.sarod | | 2 | 36-79 | sarod, india, indiano, raga | spazio=0.12"),  # it
    (mark("Santur"), "world.santur | c:world.santur | 0:15 | 2 | 40-88 | santur, santoor, persia, iran, india, hammered dulcimer | spazio=0.15"),  # it
    (mark("Hammered dulcimer"), "world.dulcimer | g:0:15 | | 2 | 48-88 | hammered dulcimer, cimbalom, dulcimer, ungheria | spazio=0.15"),  # it
    (mark("Koto"), "world.koto | g:0:107 | | 2 | 43-88 | koto, giappone, giapponese, japan, japanese | spazio=0.15"),  # it
    (mark("Shamisen"), "world.shamisen | g:0:106 | | 2 | 48-84 | shamisen, giappone, giapponese, japan, geisha | spazio=0.12"),  # it
    (mark("Guzheng"), "world.guzheng | c:world.guzheng | 0:107 | 2 | 38-88 | guzheng, gu zheng, zither, cina, cinese, china | spazio=0.15"),  # it
    (mark("Pipa"), "world.pipa | c:world.pipa | 0:106 | 2 | 45-91 | pipa, liuto cinese, cina, cinese, china | spazio=0.12"),  # it
    (mark("Dan tranh"), "world.dantranh | p:mondo | 0:107 | 3 | | dan tranh, vietnam, vietnamita, zither, cetra | spazio=0.15"),  # it
    (mark("Erhu"), "world.erhu | p:mondo | 0:110 | 3 | | erhu, violino cinese, chinese violin, cina, cinese, china | mono spazio=0.18"),  # it
    (mark("Shakuhachi"), "world.shakuhachi | g:0:77 | | 2 | 55-88 | shakuhachi, flauto di bambu, bamboo flute, giappone, zen, japan | mono spazio=0.25"),  # it
    (mark("Shenai"), "world.shenai | g:0:111 | | 1 | 55-88 | shenai, shehnai, zurna, oboe indiano, india | mono spazio=0.15"),  # it
    (mark("Oud"), "world.oud | c:world.oud | 0:24 | 2 | 36-74 | oud, ud, liuto arabo, arabo, arabic, medio oriente, turco | spazio=0.12"),  # it
    (mark("Saz"), "world.saz | c:world.saz | 0:104 | 2 | 45-84 | saz, baglama, turchia, turco, turkish, anatolia | spazio=0.12"),  # it
    (mark("Bouzouki"), "world.bouzouki | c:world.bouzouki | 16:25 | 2 | 45-86 | bouzouki, buzuki, grecia, greco, greek, sirtaki, zorba | spazio=0.12"),  # it
    (mark("Mandolin"), "world.mandolin | p:corde | 16:25 | 3 | | mandolin, mandolino, napoli, napoletano, tarantella, folk | spazio=0.12"),  # it
    (mark("Ukulele"), "world.ukulele | p:corde | 8:24 | 3 | | ukulele, hawaii, uke | spazio=0.1"),  # it
    (mark("Banjo"), "world.banjo | p:corde | 0:105 | 3 | | banjo, bluegrass, country, dixieland | spazio=0.1"),  # it
    (mark("Charango"), "world.charango | c:world.charango | 8:24 | 2 | 55-93 | charango, ande, andino, bolivia, peru | spazio=0.12"),  # it
    (mark("Strumstick"), "world.strumstick | p:mondo | 0:105 | 2 | | strumstick, dulcimer, folk, appalachi | spazio=0.12"),  # it
    (mark("Ancient lyre"), "world.lyre | p:mondo | 0:46 | 2 | | lyre, lira, cetra, cithara, antica grecia, roma antica, medievale | spazio=0.18"),  # it
    (mark("Hungarian zither"), "world.zither | p:mondo | 0:15 | 2 | | zither, cetra, citera, ungheria, hungarian, alpi | spazio=0.15"),  # it
    (mark("Plucked psaltery"), "world.psaltery | p:mondo | 0:15 | 2 | | psaltery, salterio, medievale, medieval | spazio=0.18"),  # it
    (mark("Bowed psaltery"), "world.psaltery.bowed | p:mondo | 0:110 | 2 | | bowed psaltery, salterio, medievale | spazio=0.2"),  # it
    (mark("Tagelharpa"), "world.tagelharpa | p:mondo | 0:46 | 2 | | tagelharpa, talharpa, vichinghi, viking, nordico, nordic | spazio=0.18"),  # it
    (mark("Kora"), "world.kora | c:world.kora | 0:46 | 2 | 41-84 | kora, arpa africana, africa, mali, griot | spazio=0.15"),  # it
    (mark("Kalimba"), "world.kalimba | p:mondo | 0:108 | 3 | | kalimba, thumb piano, africa, tanzania, sansula | spazio=0.18"),  # it
    (mark("Kenyan kalimba"), "world.kalimba.kenya | p:mondo | 0:108 | 2 | | kalimba, thumb piano, africa, kenya | spazio=0.18"),  # it
    (mark("Mbira"), "world.mbira | p:mondo | 0:108 | 3 | | mbira, thumb piano, africa, zimbabwe | spazio=0.18"),  # it
    (mark("Balafon"), "world.balafon | p:mondo | 0:12 | 3 | | balafon, xilofono africano, africa, mali | spazio=0.12"),  # it
    (mark("Handpan"), "world.hang | p:mondo | 0:114 | 3 | | handpan, hang, hang drum, hung, meditazione, relax, re minore | spazio=0.22"),  # it
    (mark("Struck glasses"), "world.glass | p:mondo | 0:98 | 2 | | glass, bicchieri, vetro | spazio=0.18"),  # it
    (mark("Wine glasses"), "world.wineglass | p:mondo | 0:92 | 2 | | wine glasses, glass harmonica, armonica a bicchieri, etereo | spazio=0.2"),  # it
    (mark("Duduk"), "world.duduk | s:world.duduk | 0:69 | 1 | 53-79 | duduk, armenia, armeno, oboe armeno, gladiatore, lamento | mono spazio=0.35"),  # it
    (mark("Ney"), "world.ney | s:world.ney | 0:77 | 1 | 57-88 | ney, nay, flauto arabo, arabo, turco, persiano, sufi | mono spazio=0.35"),  # it
    (mark("Ocarina"), "world.ocarina | p:fiati | 0:79 | 3 | | ocarina, zelda, argilla | mono spazio=0.18"),  # it
    (mark("Didgeridoo"), "world.didgeridoo | p:mondo | | 2 | | didgeridoo, australia, aborigeni, drone | mono spazio=0.12"),  # it
    (mark("Bagpipes"), "world.bagpipe | p:mondo | 0:109 | 3 | | bagpipe, zampogna, cornamusa, scozia, scottish, scotland | spazio=0.12"),  # it
    (mark("Taiko"), "world.taiko | p:elettroniche | 0:116 | 2 | 24-72 | taiko, tamburo giapponese, giappone, japan, epic drums, cinematic, tamburi | spazio=0.2"),  # it
    (mark("Tabla"), "world.tabla | p:elettroniche | 0:117 | 2 | 48-74 | tabla, india, indiano, tamburi indiani, dayan, bayan | spazio=0.12"),  # it
    (mark("Darbuka"), "world.darbuka | p:mondo | 0:117 | 3 | | darbuka, doumbek, tamburo arabo, arabo, medio oriente | spazio=0.1"),  # it
    (mark("Frame drum"), "world.framedrum | p:mondo | 0:117 | 3 | | frame drum, bendir, daf, tammorra, tamburo sciamanico, shaman | spazio=0.12"),  # it
    (mark("Gong"), "world.gong | p:mondo | 0:119 | 3 | | gong, tam tam, cina, cinese, meditazione | spazio=0.15"),  # it
    "# Synth",  # it
    (mark("Supersaw"), "synth.supersaw | s:synth.supersaw | 0:81 | 3 | 36-96 | supersaw, trance, edm, future bass, jp-8000, accordi | spazio=0.12"),  # it
    (mark("Analog poly synth"), "synth.poly | s:synth.poly | 0:90 | 3 | 36-96 | poly synth, juno, prophet, analog, accordi, synth pop |"),  # it
    (mark("House stab"), "synth.stab | s:synth.stab | 0:90 | 2 | 36-96 | stab, chord stab, rave, house, accordi |"),  # it
    (mark("Arp synth"), "synth.arp | s:synth.arp | 0:90 | 2 | 36-96 | arp, arpeggio, arpeggiator, sequencer, synthwave |"),  # it
    (mark("Saw lead"), "lead.saw | s:lead.saw | 0:81 | 3 | 36-96 | saw lead, synth lead, solista | mono"),  # it
    (mark("Square lead"), "lead.square | s:lead.square | 0:80 | 3 | 36-96 | square lead, synth lead, solista | mono"),  # it
    (mark("Supersaw lead"), "lead.supersaw | s:lead.supersaw | 0:81 | 3 | 48-96 | supersaw lead, trance lead, edm, festival | spazio=0.12"),  # it
    (mark("Moog-style lead"), "lead.moog | s:lead.moog | 0:87 | 3 | 36-96 | moog lead, minimoog, prog, analog lead, solista | mono"),  # it
    (mark("Sine lead"), "lead.sine | s:lead.sine | 8:80 | 2 | 48-96 | sine lead, g-funk, west coast, fischio, whistle lead | mono"),  # it
    (mark("Theremin"), "lead.theremin | s:lead.theremin | 8:80 | 2 | 48-91 | theremin, fantascienza, sci-fi, ufo, star trek | mono spazio=0.25"),  # it
    (mark("Chiptune"), "lead.chip | s:lead.chip | 0:80 | 2 | 36-96 | chiptune, 8 bit, 8-bit, nintendo, game boy, videogioco, retro | mono"),  # it
    (mark("Chiptune, triangle"), "lead.chip.tri | s:lead.chip.tri | 0:80 | 2 | 28-96 | chiptune, 8 bit, nintendo, basso 8 bit, triangle |"),  # it
    (mark("Hoover"), "lead.hoover | s:lead.hoover | 0:86 | 2 | 36-84 | hoover, rave, mentasm, hardcore, gabber | mono"),  # it
    (mark("Supersaw pluck"), "pluck.supersaw | s:pluck.supersaw | 0:90 | 3 | 48-96 | pluck, edm pluck, progressive house, tropical | spazio=0.15"),  # it
    (mark("Soft pluck"), "pluck.soft | s:pluck.soft | 0:90 | 2 | 48-96 | soft pluck, lofi, chill, dolce | spazio=0.15"),  # it
    (mark("Square pluck"), "pluck.square | s:pluck.square | 0:90 | 2 | 36-96 | square pluck, techno, plucky | spazio=0.1"),  # it
    (mark("Glass pluck"), "pluck.glass | s:pluck.glass | 0:98 | 2 | 48-96 | glass pluck, fm pluck, cristallo | spazio=0.18"),  # it
    (mark("Warm pad"), "pad.warm | s:pad.warm | 0:89 | 3 | 36-91 | warm pad, tappeto, tappeto caldo, analog pad, ambient | spazio=0.2"),  # it
    (mark("Glass pad"), "pad.glass | s:pad.glass | 0:98 | 2 | 36-96 | glass pad, tappeto, cristallino, new age | spazio=0.2"),  # it
    (mark("Dark pad"), "pad.dark | s:pad.dark | 0:95 | 3 | 28-84 | dark pad, tappeto, cupo, cinematic, drone | spazio=0.2"),  # it
    (mark("Sweep pad"), "pad.sweep | s:pad.sweep | 0:95 | 2 | 36-91 | sweep pad, tappeto, filter sweep, tensione | spazio=0.2"),  # it
    (mark("Airy pad"), "pad.air | s:pad.air | 0:94 | 3 | 48-96 | air pad, tappeto, etereo, ambient, soffio | spazio=0.25"),  # it
    (mark("Lo-fi pad"), "pad.lofi | s:pad.lofi | 0:89 | 2 | 36-91 | lofi pad, tappeto, vhs, vaporwave, nastro | spazio=0.15"),  # it
    (mark("FM bell"), "bell.fm | s:bell.fm | 0:112 | 2 | 48-96 | fm bell, campanella, dx7, synth bell | spazio=0.2"),  # it
    (mark("Low electronic bell"), "bell.church | s:bell.church | 8:14 | 2 | 36-72 | church bell, campana, rintocco, synth bell | spazio=0.3"),  # it
    (mark("Crystal bells"), "bell.crystal | s:bell.crystal | 0:98 | 2 | 60-103 | crystal bells, cristallo, magia, fata, trap bells | spazio=0.2"),  # it
    (mark("Vinyl crackle"), "fx.vinyl | t:vinile | | 2 | 36-84 | vinyl crackle, crepitio, vinile, giradischi, disco, rumore, noise, texture, lo-fi |"),  # it
    (mark("Rain"), "fx.rain | t:pioggia | | 2 | 36-84 | rain, temporale, natura, ambiente, rumore, noise, texture |"),  # it
)
