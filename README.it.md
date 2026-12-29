<p align="center"><img src="docs/images/hero.png" alt="Plak: una canzone divisa in tracce" width="100%"></p>

<h1 align="center">plak</h1>

<p align="center">Si incolla un link di YouTube, escono le tracce separate, e si cambia tutto chiedendo a Claude.<br>Gira sul Mac.</p>

<p align="center"><a href="README.md">English</a> · <b>Italiano</b></p>

## Cos'è

Plak è un piccolo studio musicale che si apre nel browser. Gli si dà una canzone, lui la divide nei suoi strumenti, e da lì si può cambiare: abbassare la chitarra in un solo ritornello, mettere un organo al posto del pianoforte, unirla a un'altra canzone, oppure partire da zero con un beat.

Non serve saper usare uno studio. Si dice che cosa si vuole sentire e Claude lo fa sulle tracce, sotto gli occhi. Chi preferisce può fare tutto anche a mano.

## Cosa fa

- **Divide una canzone in tracce**: voce, batteria, basso, chitarra, pianoforte e gli altri strumenti che riconosce. Trova anche tempo, tonalità, accordi e sezioni.
- **Modifica**: tagliare, spostare, ripetere, sfumare, cambiare il volume in un punto solo, aggiungere riverbero, eco e altri effetti, cambiare tempo o tonalità.
- **Cambia gli strumenti**: una traccia diventa note, e un altro strumento le suona.
- **Fa remix di due canzoni**: la voce di una sul beat dell'altra, un passaggio dalla prima alla seconda, o un intreccio delle due. Tempo, tonalità e volume si allineano da soli.
- **Trova con cosa fare il remix**: si dicono gli artisti che si ascoltano, e Claude cerca nelle loro canzoni la riga che riprende la tua, le stesse parole, una rima o lo stesso flow, con tempo e tonalità che ci stanno.
- **Crea musica da zero**: beat, o parti nuove che seguono gli accordi della canzone.
- **Legge il testo**: si può chiedere dove viene cantata una frase, o tagliare proprio su una parola.
- **Mostra lo spartito**: mano destra e sinistra per il pianoforte, da stampare o aprire in MuseScore.
- **Tiene le versioni**: un'idea si prova in una variante e l'originale resta com'era. I suoni e i momenti che piacciono si salvano e si riusano in altre canzoni.
- **Si costruisce gli attrezzi**: se manca qualcosa Claude lo scrive, lo prova e lo tiene. Quelli riusciti si possono proporre qui con una issue, che parte solo se la invia chi lo usa.
- **Chiede un secondo parere**: Claude può chiamare aiutanti, altri Claude con un compito ciascuno. Uno ascolta a orecchie fresche, altri preparano una versione a testa nello stesso momento. Non toccano mai la canzone, se ne possono scrivere di propri, e si decide se Claude li chiama da solo.
- **Esporta** il brano intero o le singole tracce, in WAV, FLAC, MP3 o M4A.

## Installare

Servono un Mac con Apple Silicon, [Homebrew](https://brew.sh) e, per la chat, [Claude Code](https://claude.com/claude-code) aggiornato (`claude update`).

```sh
git clone https://github.com/martino-vigiani/plak.git
cd plak
./install.sh
plak
```

Con la prima canzone si scaricano anche i modelli audio (circa 2,5 GB, una volta sola).
Per gli strumenti campionati (pianoforte, archi, organo…, circa 2,4 GB sul disco, 8 GB da scaricare): `./install.sh --instruments`.

## Usare

1. **Si incolla un link** o si trascina un file audio. Dopo qualche minuto voce, batteria, basso, chitarra, pianoforte e il resto hanno ognuno la sua traccia, con tonalità, tempo, accordi e sezioni.
2. **Si chiede a Claude** nella barra in basso, oppure si fa a mano.
3. **Si esporta** il brano intero o le singole tracce.

<img src="docs/images/chat.png" alt="Una modifica chiesta a Claude" width="100%">

Per esempio:

> Metti degli archi larghi sotto i ritornelli
>
> Fai un remix di questi due link
>
> Trovami una canzone che riprende l'ultima riga di questa strofa
>
> Togli tutto tranne la voce, quattro volte, subito prima del ritornello
>
> Fammi un beat trap in Fa minore

<img src="docs/images/details.png" alt="Spartito e note" width="100%">

Si annulla tutto, anche ciò che fa Claude. Con `?` si vedono le scorciatoie. Il resto è nel [manuale](server/plak/mcp/USAGE.md), in inglese.

## Prestazioni

Misurate su un MacBook Air M5 con 32 GB, con una canzone di 2:50 e i modelli già scaricati:

| | |
|---|---|
| Divisione nelle tracce principali | 26 s |
| Riconoscimento degli altri strumenti | 13 s |
| Tempo, tonalità e accordi | 7 s |
| **Canzone intera, pronta da modificare** | **46 s** |
| Memoria mentre lavora | circa 2 GB |
| Da fermo | circa 100 MB, 0% di CPU |

I modelli che dividono e analizzano la canzone girano sulla GPU del Mac con [MLX](https://github.com/ml-explore/mlx), e il motore audio è scritto in Rust.

## Da sapere

- L'interfaccia parte in inglese: per averla in italiano, `···` → Language, oppure `plak language it`. Claude risponde nella lingua in cui gli si scrive.
- La chat usa il proprio abbonamento Claude. L'audio resta sul Mac. Quando Claude cerca canzoni escono solo nomi di artisti e titoli, verso Deezer e [LRCLIB](https://lrclib.net).
- `···` → Spazio su disco mostra quanto occupa Plak, a che punto sono i download, e permette di togliere i modelli.
- Per usarlo anche da Claude Code: `claude mcp add -s user plak -- "$PWD/server/.venv/bin/python" -m plak.mcp.server`
- Va usato con musica di cui si hanno i diritti.

## Licenza

Il codice è [MIT](LICENSE), tranne pochi file riscritti da altri progetti, elencati in [THIRD_PARTY.md](THIRD_PARTY.md) (la trascrizione della batteria non è per uso commerciale). Modelli e campioni si scaricano a parte e tengono la loro licenza; alcuni vietano l'uso commerciale.

<sub>Il brano nelle schermate è «I Will Not Let You Let Me Down» di [Josh Woodward](https://www.joshwoodward.com/song/IWillNotLetYouLetMeDown), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Per lavorare al codice si parte da [AGENTS.md](AGENTS.md).</sub>
