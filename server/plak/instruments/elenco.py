"""La tabella degli strumenti. Una riga per strumento, campi separati da «|»:

id | nome | motore | GM di riserva | qualità | estensione | tag (anche in inglese, con sinonimi) | valori iniziali e opzioni

Motori: p:<pacco>[/<strumento>] campioni, o:<registrazione> organo, g:<banco>:<programma> FluidSynth, s:<patch> sintetizzatore, c:<corda> corda, t:<trama> rumore d'ambiente.
Estensione vuota = quella del pacco. Opzioni: mono, kit, oppure nome=valore per cambiare il valore iniziale di un parametro.
La riga «# Famiglia» vale per quelle che seguono.
"""

TABELLA = """
# Organi
organ.church.plenum | Organo a canne, pieno | o:pieno | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, organo a canne, plenum, ripieno, cattedrale, cathedral, bach, liturgico, messa |
organ.church.tutti | Organo a canne, tutti con ance | o:tutti | 8:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, full organ, grand'organo, maestoso, toccata, matrimonio, marcia nuziale |
organ.church.principals | Organo a canne, principali | o:principali | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, principals, diapason, corale, inno, hymn |
organ.church.principal8 | Organo a canne, principale 8' | o:principale8 | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, open diapason, solo |
organ.church.flutes | Organo a canne, flauti | o:flauti | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, flutes, bordone, gedackt, stopped flute, dolce, meditazione |
organ.church.flute8 | Organo a canne, flauto dolce 8' | o:flauto dolce | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, flute stop, soffice, soft, preghiera |
organ.church.strings | Organo a canne, archi e voce celeste | o:archi | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, salicional, gamba, voix celeste, string stops, romantico |
organ.church.reeds | Organo a canne, ance | o:ance | 8:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, reeds, trumpet stop, tromba d'organo, fanfara |
organ.church.cornet | Organo a canne, cornetto | o:cornetto | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, cornet, solo, barocco, baroque |
organ.church.cromorne | Organo a canne, cromorno | o:cromorno | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, krummhorn, cromorne, solo, barocco |
organ.church.oboe | Organo a canne, oboe | o:oboe | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, hautbois, oboe stop, solo |
organ.church.positive | Organo positivo | o:positivo | 0:19 | 3 | 36-96 | organo da chiesa, church organ, pipe organ, chamber organ, positiv, basso continuo, cappella |
organ.church.pedal | Organo a canne, solo pedale | o:pedale | 0:19 | 3 | 36-67 | organo da chiesa, church organ, pipe organ, pedal, bourdon 16, subbasso, bassi d'organo |
organ.renaissance | Organo rinascimentale portativo | p:tastiere | 0:19 | 2 | | portative organ, organo medievale, regale, renaissance organ, organetto | spazio=0.25
organ.renaissance.full | Organo rinascimentale, tutti i registri | p:tastiere | 0:19 | 2 | | portative organ, medievale, renaissance organ | spazio=0.25
organ.hammond | Organo Hammond | g:0:16 | | 2 | 36-96 | organo elettrico, drawbar organ, electric organ, tonewheel, leslie, gospel, b3 | spazio=0.1
organ.hammond.percussive | Organo Hammond percussivo | g:0:17 | | 2 | 36-96 | percussive organ, jazz organ, b3, organo jazz | spazio=0.1
organ.hammond.rock | Organo rock | g:0:18 | | 2 | 36-96 | rock organ, organo distorto, deep purple, overdrive organ | spazio=0.1
organ.reed | Armonium | g:0:20 | | 2 | 36-96 | reed organ, harmonium, pump organ, organo ad ancia, organo a mantice | spazio=0.2
organ.house | Organo house | s:keys.house.organ | | 2 | 36-96 | house organ, m1 organ, dance, garage, organo elettronico |
# Tastiere
piano.grand | Pianoforte a coda | p:pianoforte | 0:0 | 3 | 21-108 | piano, grand piano, pianoforte, steinway, yamaha c5, acustico, concerto, classico | spazio=0.12
piano.upright | Pianoforte verticale | p:tastiere | 0:0 | 3 | | upright piano, piano da casa, intimo, felt, vintage, knight | spazio=0.12
piano.bright | Pianoforte brillante | g:0:1 | | 1 | 21-108 | bright piano, pop piano, rock piano |
piano.honkytonk | Pianoforte honky-tonk | g:0:3 | | 2 | 21-108 | honky tonk, saloon, scordato, ragtime, western, detuned piano |
keys.rhodes | Piano elettrico Rhodes | p:tastiere | 0:4 | 3 | | rhodes, electric piano, e-piano, piano elettrico, neo soul, jazz, tine | spazio=0.1
keys.wurlitzer | Piano elettrico Wurlitzer | p:tastiere | 0:4 | 3 | | wurlitzer, wurli, electric piano, piano elettrico, soul, supertramp | spazio=0.1
keys.cp80 | Pianoforte elettroacustico CP-80 | p:tastiere | 0:2 | 3 | | electric grand, cp80, yamaha, anni 80, 80s piano | spazio=0.1
keys.pianet | Pianet | p:tastiere | 0:4 | 2 | | hohner pianet, electric piano, piano elettrico, vintage | spazio=0.1
keys.dx | Piano elettrico FM | s:keys.dx | 0:5 | 2 | 28-100 | dx7, fm piano, electric piano, ballad, anni 80, 80s |
keys.fm.soft | Piano elettrico FM morbido | s:keys.fm.soft | 0:5 | 2 | 28-100 | soft electric piano, lofi keys, dolce, fm |
keys.clavinet | Clavinet | g:0:7 | | 2 | 36-96 | clavinet, funk, superstition, stevie wonder, clav |
harpsichord.french | Clavicembalo francese | p:tastiere | 0:6 | 3 | | harpsichord, cembalo, barocco, baroque, bach, clavicembalo | spazio=0.18
harpsichord.flemish | Clavicembalo fiammingo | p:tastiere | 8:6 | 3 | | harpsichord, cembalo, barocco, baroque, clavicembalo | spazio=0.18
keys.celesta | Celesta | p:intonate | 0:8 | 2 | | celesta, celeste, fata confetto, nutcracker, magico, natale | spazio=0.15
keys.musicbox | Carillon | g:0:10 | | 2 | 48-103 | music box, carillon, scatola musicale, ninna nanna, lullaby | spazio=0.2
accordion.button | Fisarmonica | p:tastiere | 0:21 | 3 | 45-86 | accordion, fisarmonica a bottoni, organetto, musette, valzer, folk, liscio | spazio=0.12
accordion.bandoneon | Bandoneon | g:0:23 | | 2 | 36-96 | bandoneon, tango, piazzolla, concertina | spazio=0.15
accordion.italian | Fisarmonica musette | g:8:21 | | 2 | 41-96 | italian accordion, musette, liscio, valzer, parigi | spazio=0.12
# Archi
strings.ensemble | Orchestra d'archi | p:archi | 0:48 | 3 | | strings, string ensemble, archi, orchestra, sezione d'archi, cinematic, violini | spazio=0.1
strings.ensemble.slow | Archi lenti | g:0:49 | | 2 | 36-96 | slow strings, string pad, archi morbidi, legato | spazio=0.15
strings.violins | Violini primi | p:archi | 20:48 | 3 | | violins, violin section, sezione di violini | spazio=0.1
strings.violas | Viole | p:archi | 30:48 | 3 | | violas, viola section, sezione di viole | spazio=0.1
strings.cellos | Violoncelli | p:archi | 40:48 | 3 | | cellos, celli, cello section, sezione di violoncelli | spazio=0.1
strings.basses | Contrabbassi con l'arco | p:archi | 50:48 | 3 | | double basses, orchestral basses, contrabbassi, sezione | spazio=0.1
strings.violin | Violino solo | p:archi | 0:40 | 3 | | violin, solo violin, violino | mono spazio=0.15
strings.violin.expressive | Violino solo espressivo | p:archi | 0:40 | 2 | | violin, solo violin, violino, vibrato, romantico | mono spazio=0.15
strings.viola | Viola sola | p:archi | 0:41 | 3 | | viola, solo viola | mono spazio=0.15
strings.cello | Violoncello solo | p:archi | 0:42 | 3 | | cello, solo cello, violoncello, bach suite | mono spazio=0.15
strings.contrabass | Contrabbasso solo con l'arco | p:archi | 0:43 | 2 | | contrabass, double bass arco, bowed bass, contrabbasso | mono spazio=0.15
strings.fiddle | Violino folk | g:0:110 | | 2 | 55-96 | fiddle, irish, irlandese, country, bluegrass, folk violin | mono spazio=0.12
strings.pizzicato | Archi pizzicati | p:archi | 0:45 | 3 | | pizzicato, plucked strings, archi pizzicato | spazio=0.1
strings.tremolo | Archi in tremolo | p:archi | 0:44 | 3 | | tremolo strings, suspense, tensione, thriller | spazio=0.1
strings.staccato | Archi in staccato | p:archi | 0:48 | 3 | | staccato strings, spiccato, short strings, ritmico, epic | spazio=0.1
strings.collegno | Archi col legno | p:archi | 0:45 | 2 | | col legno, marte, percussivo, wood | spazio=0.1
strings.harp | Arpa folk | p:corde | 0:46 | 3 | | harp, arpa, folk harp, celtic harp, arpa celtica, angelico | spazio=0.2
strings.harp.concert | Arpa da concerto | g:0:46 | | 2 | 24-103 | concert harp, arpa classica, orchestral harp, glissando | spazio=0.15
strings.synth | Archi sintetici | s:pad.strings | 0:50 | 2 | 36-96 | synth strings, string machine, solina, disco strings, anni 70 |
strings.orchestrahit | Orchestra hit | g:0:55 | | 1 | 36-84 | orchestra hit, colpo d'orchestra, stab, anni 80 |
# Fiati
winds.flute | Flauto traverso | p:fiati | 0:73 | 3 | | flute, concert flute, flauto | mono spazio=0.12
winds.flute.alto | Flauto contralto | p:fiati | 0:73 | 2 | | alto flute, flauto in sol | mono spazio=0.12
winds.piccolo | Ottavino | p:fiati | 0:72 | 3 | | piccolo, ottavino, marcia, banda | mono spazio=0.12
winds.flutes | Flauti d'orchestra | p:fiati | 0:73 | 2 | | flutes, flute section, sezione | spazio=0.12
winds.oboe | Oboe | p:fiati | 0:68 | 3 | | oboe | mono spazio=0.12
winds.english.horn | Corno inglese | p:fiati | 0:69 | 3 | | english horn, cor anglais | mono spazio=0.12
winds.clarinet | Clarinetto | p:fiati | 0:71 | 3 | | clarinet, clarino, klezmer | mono spazio=0.12
winds.clarinet.bass | Clarinetto basso | p:fiati | 0:71 | 2 | | bass clarinet, clarone | mono spazio=0.12
winds.clarinets | Clarinetti d'orchestra | p:fiati | 0:71 | 2 | | clarinets, section, sezione | spazio=0.12
winds.bassoon | Fagotto | p:fiati | 0:70 | 3 | | bassoon, fagotto | mono spazio=0.12
winds.contrabassoon | Controfagotto | p:fiati | 0:70 | 2 | | contrabassoon, double bassoon | mono spazio=0.12
winds.ensemble | Legni d'orchestra | p:fiati | 0:73 | 2 | | woodwinds, woodwind section, legni, sezione legni | spazio=0.12
winds.sax.soprano | Sax soprano | p:fiati | 0:64 | 2 | 56-88 | soprano sax, saxophone, sassofono | mono spazio=0.12
winds.sax.alto | Sax contralto | p:fiati | 0:65 | 3 | 49-81 | alto sax, saxophone, sassofono, sax, jazz | mono spazio=0.12
winds.sax.tenor | Sax tenore | p:fiati | 0:66 | 3 | 44-76 | tenor sax, saxophone, sassofono, sax, jazz | mono spazio=0.12
winds.sax.baritone | Sax baritono | p:fiati | 0:67 | 2 | 36-69 | baritone sax, saxophone, sassofono, funk | mono spazio=0.12
winds.recorder | Flauto dolce contralto | p:fiati | 0:74 | 3 | | alto recorder, flauto dolce, flauto a becco, barocco, baroque | mono spazio=0.15
winds.recorder.soprano | Flauto dolce soprano | p:fiati | 0:74 | 3 | | soprano recorder, flauto dolce, flauto a becco, scuola | mono spazio=0.15
winds.recorder.tenor | Flauto dolce tenore | p:fiati | 0:74 | 3 | | tenor recorder, flauto dolce, flauto a becco | mono spazio=0.15
winds.recorder.bass | Flauto dolce basso | p:fiati | 0:74 | 3 | | bass recorder, flauto dolce, flauto a becco | mono spazio=0.15
winds.harmonica | Armonica a bocca | p:tastiere | 0:22 | 3 | | harmonica, blues harp, armonica, western, bob dylan | spazio=0.12
winds.panflute | Flauto di Pan | g:0:75 | | 2 | 60-96 | pan flute, siringa, zampoña, ande, andes, peru | mono spazio=0.2
winds.whistle | Fischio | g:0:78 | | 2 | 60-96 | whistle, fischiettare, spaghetti western, morricone | mono spazio=0.2
winds.bottle | Soffio di bottiglia | g:0:76 | | 1 | 48-96 | blown bottle, bottiglia | mono spazio=0.15
# Ottoni
brass.trumpet | Tromba | p:fiati | 0:56 | 3 | | trumpet, solo trumpet, tromba, jazz | mono spazio=0.12
brass.trumpet.muted | Tromba con sordina | g:0:59 | | 2 | 54-86 | muted trumpet, harmon mute, sordina, miles davis, jazz | mono spazio=0.12
brass.trumpets | Trombe d'orchestra | p:fiati | 0:56 | 2 | | trumpets, trumpet section, squilli, fanfara | spazio=0.12
brass.horn | Corno francese | p:fiati | 0:60 | 3 | | french horn, horn, corno | mono spazio=0.12
brass.horns | Corni d'orchestra | p:fiati | 0:60 | 3 | | french horns, horn section, epico, epic | spazio=0.12
brass.trombone | Trombone | p:fiati | 0:57 | 3 | | trombone, tenor trombone | mono spazio=0.12
brass.trombone.bass | Trombone basso | p:fiati | 0:57 | 2 | | bass trombone | mono spazio=0.12
brass.trombones | Tromboni d'orchestra | p:fiati | 0:57 | 2 | | trombones, trombone section | spazio=0.12
brass.tuba | Tuba | p:fiati | 0:58 | 3 | | tuba, bassotuba, banda | mono spazio=0.12
brass.ensemble | Ottoni d'orchestra | p:fiati | 0:61 | 3 | | brass, brass ensemble, ottoni, epic, cinematic, orchestra | spazio=0.12
brass.staccato | Ottoni in staccato | p:fiati | 0:61 | 2 | | staccato brass, brass stabs, corti | spazio=0.12
brass.section | Sezione di ottoni pop | g:0:61 | | 2 | 40-91 | brass section, horn section, funk, soul, big band, fiati pop | spazio=0.1
brass.synth | Ottoni sintetici | s:synth.brass | 0:62 | 2 | 36-91 | synth brass, jump, oberheim, anni 80, 80s |
# Chitarre
guitar.classical | Chitarra classica | p:corde | 0:24 | 3 | | classical guitar, nylon guitar, spanish guitar, chitarra spagnola, flamenco, nylon | spazio=0.12
guitar.acoustic | Chitarra acustica | p:corde | 0:25 | 3 | | acoustic guitar, steel string, folk guitar, chitarra folk, corde di metallo | spazio=0.1
guitar.acoustic.12 | Chitarra a 12 corde | g:8:25 | | 2 | 40-88 | 12 string guitar, twelve string, dodici corde | spazio=0.1
guitar.electric.clean | Chitarra elettrica pulita | p:corde | 0:27 | 3 | | clean electric guitar, stratocaster, chitarra pulita | spazio=0.1
guitar.electric.jazz | Chitarra jazz | p:corde | 0:26 | 3 | | jazz guitar, semiacustica, archtop, wes montgomery | spazio=0.1
guitar.electric.emily | Chitarra elettrica morbida | p:corde | 0:27 | 2 | 36-88 | electric guitar, dolce, indie, dream pop | spazio=0.1
guitar.electric.overdrive | Chitarra elettrica overdrive | p:corde | 0:29 | 3 | | overdrive guitar, crunch, blues rock, chitarra distorta | spazio=0.08
guitar.electric.distortion | Chitarra elettrica distorta | p:corde | 0:30 | 3 | | distortion guitar, metal, rock, heavy, chitarra distorta, power chord | spazio=0.08
guitar.electric.muted | Chitarra elettrica stoppata | g:0:28 | | 2 | 40-88 | palm mute, muted guitar, funk, stoppata |
guitar.funk | Chitarra funk | g:8:28 | | 1 | 40-88 | funk guitar, wah, disco, nile rodgers |
guitar.hawaiian | Chitarra hawaiana | g:8:26 | | 2 | 40-88 | hawaiian guitar, lap steel, slide, pedal steel, hawaii | spazio=0.15
guitar.harmonics | Armonici di chitarra | g:0:31 | | 1 | 48-84 | guitar harmonics, armonici | spazio=0.15
# Bassi
bass.electric.finger | Basso elettrico a dita | p:corde | 0:33 | 3 | | electric bass, finger bass, bass guitar, basso, fender | mono
bass.electric.picked | Basso elettrico a plettro | p:corde | 0:34 | 2 | | picked bass, pick bass, bass guitar, basso, punk, rock | mono
bass.electric.fretless | Basso fretless | g:0:35 | | 2 | 24-67 | fretless bass, jaco pastorius, senza tasti | mono
bass.electric.slap | Basso slap | g:0:36 | | 2 | 24-67 | slap bass, funk, pop | mono
bass.upright | Contrabbasso pizzicato | p:corde | 0:32 | 3 | | upright bass, double bass, acoustic bass, walking bass, contrabbasso, jazz | mono spazio=0.06
bass.upright.soft | Contrabbasso pizzicato morbido | p:corde | 0:32 | 3 | 24-52 | upright bass, double bass, acoustic bass, contrabbasso, dolce | mono spazio=0.06
bass.808 | Basso 808 | s:bass.808 | 0:38 | 3 | 24-60 | 808, sub bass, trap, hip hop, drill, tr-808, sub | mono
bass.808.dist | Basso 808 distorto | s:bass.808.dist | 0:38 | 3 | 24-60 | distorted 808, phonk, trap, drill, saturato | mono
bass.sub | Sub basso | s:bass.sub | 0:38 | 3 | 24-60 | sub bass, sine bass, sinusoide, dub | mono
bass.analog | Basso analogico | s:bass.analog | 0:38 | 3 | 24-67 | analog bass, moog bass, synth bass, basso sintetico | mono
bass.acid | Basso acido 303 | s:bass.acid | 0:39 | 3 | 24-72 | acid bass, tb-303, 303, acid house, techno | mono
bass.reese | Basso reese | s:bass.reese | 0:39 | 3 | 24-60 | reese, drum and bass, dnb, jungle, neurofunk | mono
bass.house | Basso house | s:bass.house | 0:39 | 2 | 24-67 | house bass, deep house, garage, dance | mono
bass.fm | Basso FM | s:bass.fm | 0:39 | 2 | 24-67 | fm bass, dx bass, anni 80, 80s, lately | mono
bass.growl | Basso growl | s:bass.growl | 0:39 | 2 | 24-60 | growl, wobble, dubstep, brostep | mono
# Percussioni
perc.timpani | Timpani | p:intonate | 0:47 | 3 | | timpani, kettledrums, orchestra, epico | spazio=0.15
perc.marimba | Marimba | p:intonate | 0:12 | 3 | | marimba, legno, mallets | spazio=0.15
perc.vibraphone | Vibrafono | p:intonate | 0:11 | 3 | | vibraphone, vibes, vibrafono, jazz, mallets | spazio=0.15
perc.vibraphone.bowed | Vibrafono con l'arco | p:intonate | 0:11 | 2 | | bowed vibraphone, etereo, ambient | spazio=0.25
perc.xylophone | Xilofono | p:intonate | 0:13 | 3 | | xylophone, silofono, xilofono, mallets | spazio=0.15
perc.glockenspiel | Glockenspiel | p:intonate | 0:9 | 3 | | glockenspiel, campanelli, orchestra bells, mallets | spazio=0.15
perc.tubular | Campane tubolari | p:intonate | 0:14 | 3 | | tubular bells, chimes, campane, exorcist, oldfield | spazio=0.2
perc.handchimes | Campane a mano | p:intonate | 0:14 | 2 | | hand chimes, handbells, campanelle, natale, christmas | spazio=0.2
perc.crotales | Crotali | p:intonate | 0:9 | 2 | | crotales, antique cymbals, cimbali antichi | spazio=0.2
perc.steeldrum | Steel drum | p:intonate | 0:114 | 3 | | steel drum, steelpan, steel pan, caraibi, caribbean, trinidad, calypso | spazio=0.12
perc.churchbell | Campana da chiesa | g:8:14 | | 2 | 36-84 | church bell, campanile, rintocco | spazio=0.35
perc.agogo | Agogo intonato | g:0:113 | | 1 | 48-96 | agogo, samba, brasile |
perc.woodblock | Wood block intonato | g:0:115 | | 1 | 48-96 | woodblock, legnetto, temple blocks |
perc.reversecymbal | Piatto al contrario | g:0:119 | | 1 | 48-72 | reverse cymbal, riser, swell |
drums.percussion | Set di percussioni | p:percussioni | 128:0 | 3 | 35-83 | percussion, percussioni, congas, bongos, conga, bongo, shaker, tamburello, cajon, latin, orchestra | kit
# Batterie
drums.rock | Batteria acustica rock | p:batteria-rock | 128:16 | 3 | 35-81 | drums, drum kit, acoustic drums, batteria, rock, pop, vera | kit
drums.jazz | Batteria acustica jazz | p:batteria-jazz | 128:32 | 3 | 35-81 | jazz drums, jazz kit, batteria, swing, bebop, acoustic drums | kit
drums.standard | Batteria standard | g:128:0 | | 2 | 35-81 | standard kit, general midi drums, batteria, pop, drums | kit
drums.room | Batteria in stanza | g:128:8 | | 2 | 35-81 | room kit, drums, batteria, ambiente | kit
drums.brush | Batteria con le spazzole | g:128:40 | | 2 | 35-81 | brush kit, brushes, spazzole, ballad, jazz, batteria | kit
drums.orchestra | Percussioni d'orchestra | g:128:48 | | 2 | 27-88 | orchestra kit, cinematic percussion, gran cassa, bass drum, piatti | kit
drums.808 | Batteria elettronica 808 | p:elettroniche | 128:25 | 3 | 35-81 | tr-808, 808, drum machine, hip hop, electro, elettronica | kit
drums.909 | Batteria elettronica 909 | p:elettroniche | 128:24 | 3 | 35-81 | tr-909, 909, drum machine, techno, elettronica | kit
drums.trap | Batteria trap | p:elettroniche | 128:25 | 3 | 35-81 | trap drums, drill, hip hop, hi-hat roll, elettronica | kit
drums.house | Batteria house | p:elettroniche | 128:24 | 3 | 35-81 | house drums, dance, edm, club, elettronica | kit
drums.80s | Batteria anni '80 | p:elettroniche | 128:24 | 2 | 35-81 | 80s drums, gated snare, linndrum, synthwave, elettronica, anni 80 | kit
drums.lofi | Batteria lo-fi | p:elettroniche | 128:25 | 3 | 35-81 | lofi drums, lo-fi, boom bap, chill, vinyl, hip hop | kit
# Voci
choir.ah | Coro, «ah» | p:voci | 0:52 | 3 | 40-86 | choir, coro, voci, aah, epic choir, cori, vocals, chiesa | spazio=0.3
choir.oo | Coro, «oo» | p:voci | 0:53 | 3 | 40-86 | choir, coro, voci, ooh, dolce, vocals | spazio=0.3
choir.oh | Coro, «oh» | p:voci | 0:52 | 3 | 40-86 | choir, coro, voci, epic choir, vocals | spazio=0.3
choir.ee | Coro, «ee» | p:voci | 0:52 | 2 | 40-86 | choir, coro, voci, vocals | spazio=0.3
choir.mixed | Coro misto da camera | p:voci | 0:52 | 2 | | mixed choir, chorus, coro misto, chamber choir | spazio=0.2
choir.synth | Voce sintetica | g:0:54 | | 2 | 36-96 | synth voice, vocoder, voce elettronica | spazio=0.15
choir.solo | Voce solista vocalizzata | g:0:85 | | 1 | 48-84 | solo vox, voce sola, vocalise | mono spazio=0.2
choir.space | Voci spaziali | g:0:91 | | 1 | 36-96 | space voice, etereo, ambient, fantascienza | spazio=0.2
# Dal mondo
world.sitar | Sitar | g:0:104 | | 2 | 41-84 | sitar, india, indiano, raga, ravi shankar | spazio=0.12
world.tanpura | Tanpura | c:world.tanpura | | 2 | 33-67 | tanpura, tambura, drone, bordone, india, indiano | spazio=0.12
world.sarod | Sarod | c:world.sarod | | 2 | 36-79 | sarod, india, indiano, raga | spazio=0.12
world.santur | Santur | c:world.santur | 0:15 | 2 | 40-88 | santur, santoor, persia, iran, india, hammered dulcimer | spazio=0.15
world.dulcimer | Salterio a martelletti | g:0:15 | | 2 | 48-88 | hammered dulcimer, cimbalom, dulcimer, ungheria | spazio=0.15
world.koto | Koto | g:0:107 | | 2 | 43-88 | koto, giappone, giapponese, japan, japanese | spazio=0.15
world.shamisen | Shamisen | g:0:106 | | 2 | 48-84 | shamisen, giappone, giapponese, japan, geisha | spazio=0.12
world.guzheng | Guzheng | c:world.guzheng | 0:107 | 2 | 38-88 | guzheng, gu zheng, zither, cina, cinese, china | spazio=0.15
world.pipa | Pipa | c:world.pipa | 0:106 | 2 | 45-91 | pipa, liuto cinese, cina, cinese, china | spazio=0.12
world.dantranh | Dan tranh | p:mondo | 0:107 | 3 | | dan tranh, vietnam, vietnamita, zither, cetra | spazio=0.15
world.erhu | Erhu | p:mondo | 0:110 | 3 | | erhu, violino cinese, chinese violin, cina, cinese, china | mono spazio=0.18
world.shakuhachi | Shakuhachi | g:0:77 | | 2 | 55-88 | shakuhachi, flauto di bambu, bamboo flute, giappone, zen, japan | mono spazio=0.25
world.shenai | Shenai | g:0:111 | | 1 | 55-88 | shenai, shehnai, zurna, oboe indiano, india | mono spazio=0.15
world.oud | Oud | c:world.oud | 0:24 | 2 | 36-74 | oud, ud, liuto arabo, arabo, arabic, medio oriente, turco | spazio=0.12
world.saz | Saz | c:world.saz | 0:104 | 2 | 45-84 | saz, baglama, turchia, turco, turkish, anatolia | spazio=0.12
world.bouzouki | Bouzouki | c:world.bouzouki | 16:25 | 2 | 45-86 | bouzouki, buzuki, grecia, greco, greek, sirtaki, zorba | spazio=0.12
world.mandolin | Mandolino | p:corde | 16:25 | 3 | | mandolin, mandolino, napoli, napoletano, tarantella, folk | spazio=0.12
world.ukulele | Ukulele | p:corde | 8:24 | 3 | | ukulele, hawaii, uke | spazio=0.1
world.banjo | Banjo | p:corde | 0:105 | 3 | | banjo, bluegrass, country, dixieland | spazio=0.1
world.charango | Charango | c:world.charango | 8:24 | 2 | 55-93 | charango, ande, andino, bolivia, peru | spazio=0.12
world.strumstick | Strumstick | p:mondo | 0:105 | 2 | | strumstick, dulcimer, folk, appalachi | spazio=0.12
world.lyre | Lira barbarica | p:mondo | 0:46 | 2 | | lyre, lira, cetra, cithara, antica grecia, roma antica, medievale | spazio=0.18
world.zither | Cetra ungherese | p:mondo | 0:15 | 2 | | zither, cetra, citera, ungheria, hungarian, alpi | spazio=0.15
world.psaltery | Salterio pizzicato | p:mondo | 0:15 | 2 | | psaltery, salterio, medievale, medieval | spazio=0.18
world.psaltery.bowed | Salterio ad arco | p:mondo | 0:110 | 2 | | bowed psaltery, salterio, medievale | spazio=0.2
world.tagelharpa | Tagelharpa | p:mondo | 0:46 | 2 | | tagelharpa, talharpa, vichinghi, viking, nordico, nordic | spazio=0.18
world.kora | Kora | c:world.kora | 0:46 | 2 | 41-84 | kora, arpa africana, africa, mali, griot | spazio=0.15
world.kalimba | Kalimba | p:mondo | 0:108 | 3 | | kalimba, thumb piano, africa, tanzania, sansula | spazio=0.18
world.kalimba.kenya | Kalimba del Kenya | p:mondo | 0:108 | 2 | | kalimba, thumb piano, africa, kenya | spazio=0.18
world.mbira | Mbira | p:mondo | 0:108 | 3 | | mbira, thumb piano, africa, zimbabwe | spazio=0.18
world.balafon | Balafon | p:mondo | 0:12 | 3 | | balafon, xilofono africano, africa, mali | spazio=0.12
world.hang | Handpan | p:mondo | 0:114 | 3 | | handpan, hang, hang drum, hung, meditazione, relax, re minore | spazio=0.22
world.glass | Bicchieri percossi | p:mondo | 0:98 | 2 | | glass, bicchieri, vetro | spazio=0.18
world.wineglass | Bicchieri strofinati | p:mondo | 0:92 | 2 | | wine glasses, glass harmonica, armonica a bicchieri, etereo | spazio=0.2
world.duduk | Duduk | s:world.duduk | 0:69 | 1 | 53-79 | duduk, armenia, armeno, oboe armeno, gladiatore, lamento | mono spazio=0.35
world.ney | Ney | s:world.ney | 0:77 | 1 | 57-88 | ney, nay, flauto arabo, arabo, turco, persiano, sufi | mono spazio=0.35
world.ocarina | Ocarina | p:fiati | 0:79 | 3 | | ocarina, zelda, argilla | mono spazio=0.18
world.didgeridoo | Didgeridoo | p:mondo | | 2 | | didgeridoo, australia, aborigeni, drone | mono spazio=0.12
world.bagpipe | Cornamusa | p:mondo | 0:109 | 3 | | bagpipe, zampogna, cornamusa, scozia, scottish, scotland | spazio=0.12
world.taiko | Taiko | p:elettroniche | 0:116 | 2 | 24-72 | taiko, tamburo giapponese, giappone, japan, epic drums, cinematic, tamburi | spazio=0.2
world.tabla | Tabla | p:elettroniche | 0:117 | 2 | 48-74 | tabla, india, indiano, tamburi indiani, dayan, bayan | spazio=0.12
world.darbuka | Darbuka | p:mondo | 0:117 | 3 | | darbuka, doumbek, tamburo arabo, arabo, medio oriente | spazio=0.1
world.framedrum | Tamburo a cornice | p:mondo | 0:117 | 3 | | frame drum, bendir, daf, tammorra, tamburo sciamanico, shaman | spazio=0.12
world.gong | Gong | p:mondo | 0:119 | 3 | | gong, tam tam, cina, cinese, meditazione | spazio=0.15
# Synth
synth.supersaw | Supersaw | s:synth.supersaw | 0:81 | 3 | 36-96 | supersaw, trance, edm, future bass, jp-8000, accordi | spazio=0.12
synth.poly | Polisintetizzatore analogico | s:synth.poly | 0:90 | 3 | 36-96 | poly synth, juno, prophet, analog, accordi, synth pop |
synth.stab | Stab house | s:synth.stab | 0:90 | 2 | 36-96 | stab, chord stab, rave, house, accordi |
synth.arp | Synth per arpeggi | s:synth.arp | 0:90 | 2 | 36-96 | arp, arpeggio, arpeggiator, sequencer, synthwave |
lead.saw | Lead a dente di sega | s:lead.saw | 0:81 | 3 | 36-96 | saw lead, synth lead, solista | mono
lead.square | Lead a onda quadra | s:lead.square | 0:80 | 3 | 36-96 | square lead, synth lead, solista | mono
lead.supersaw | Lead supersaw | s:lead.supersaw | 0:81 | 3 | 48-96 | supersaw lead, trance lead, edm, festival | spazio=0.12
lead.moog | Lead stile Moog | s:lead.moog | 0:87 | 3 | 36-96 | moog lead, minimoog, prog, analog lead, solista | mono
lead.sine | Lead sinusoidale | s:lead.sine | 8:80 | 2 | 48-96 | sine lead, g-funk, west coast, fischio, whistle lead | mono
lead.theremin | Theremin | s:lead.theremin | 8:80 | 2 | 48-91 | theremin, fantascienza, sci-fi, ufo, star trek | mono spazio=0.25
lead.chip | Chiptune | s:lead.chip | 0:80 | 2 | 36-96 | chiptune, 8 bit, 8-bit, nintendo, game boy, videogioco, retro | mono
lead.chip.tri | Chiptune, triangolo | s:lead.chip.tri | 0:80 | 2 | 28-96 | chiptune, 8 bit, nintendo, basso 8 bit, triangle |
lead.hoover | Hoover | s:lead.hoover | 0:86 | 2 | 36-84 | hoover, rave, mentasm, hardcore, gabber | mono
pluck.supersaw | Pluck supersaw | s:pluck.supersaw | 0:90 | 3 | 48-96 | pluck, edm pluck, progressive house, tropical | spazio=0.15
pluck.soft | Pluck morbido | s:pluck.soft | 0:90 | 2 | 48-96 | soft pluck, lofi, chill, dolce | spazio=0.15
pluck.square | Pluck a onda quadra | s:pluck.square | 0:90 | 2 | 36-96 | square pluck, techno, plucky | spazio=0.1
pluck.glass | Pluck di vetro | s:pluck.glass | 0:98 | 2 | 48-96 | glass pluck, fm pluck, cristallo | spazio=0.18
pad.warm | Pad caldo | s:pad.warm | 0:89 | 3 | 36-91 | warm pad, tappeto, tappeto caldo, analog pad, ambient | spazio=0.2
pad.glass | Pad di vetro | s:pad.glass | 0:98 | 2 | 36-96 | glass pad, tappeto, cristallino, new age | spazio=0.2
pad.dark | Pad scuro | s:pad.dark | 0:95 | 3 | 28-84 | dark pad, tappeto, cupo, cinematic, drone | spazio=0.2
pad.sweep | Pad che si apre | s:pad.sweep | 0:95 | 2 | 36-91 | sweep pad, tappeto, filter sweep, tensione | spazio=0.2
pad.air | Pad arioso | s:pad.air | 0:94 | 3 | 48-96 | air pad, tappeto, etereo, ambient, soffio | spazio=0.25
pad.lofi | Pad lo-fi | s:pad.lofi | 0:89 | 2 | 36-91 | lofi pad, tappeto, vhs, vaporwave, nastro | spazio=0.15
bell.fm | Campana FM | s:bell.fm | 0:112 | 2 | 48-96 | fm bell, campanella, dx7, synth bell | spazio=0.2
bell.church | Campana sintetica grave | s:bell.church | 8:14 | 2 | 36-72 | church bell, campana, rintocco, synth bell | spazio=0.3
bell.crystal | Campanelle di cristallo | s:bell.crystal | 0:98 | 2 | 60-103 | crystal bells, cristallo, magia, fata, trap bells | spazio=0.2
fx.vinyl | Fruscio di vinile | t:vinile | | 2 | 36-84 | vinyl crackle, crepitio, vinile, giradischi, disco, rumore, noise, texture, lo-fi |
fx.rain | Pioggia | t:pioggia | | 2 | 36-84 | rain, temporale, natura, ambiente, rumore, noise, texture |
"""
