<p align="center"><img src="docs/images/hero.png" alt="Plak: una canzone divisa in tracce" width="100%"></p>

<h1 align="center">plak</h1>

<p align="center">Si incolla un link di YouTube, escono le tracce separate, e si cambia tutto chiedendo a Claude.<br>Gira sul Mac.</p>

<p align="center"><a href="README.md">English</a> · <b>Italiano</b></p>

## Installare

Servono un Mac con Apple Silicon, [Homebrew](https://brew.sh) e, per la chat, [Claude Code](https://claude.com/claude-code).

```sh
git clone https://github.com/martino-vigiani/plak.git
cd plak
./install.sh
plak
```

Con la prima canzone si scaricano anche i modelli audio (circa 5 GB, una volta sola).
Per gli strumenti campionati (pianoforte, archi, organo…, circa 6 GB): `./install.sh --instruments`.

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
> Togli tutto tranne la voce, quattro volte, subito prima del ritornello
>
> Fammi un beat trap in Fa minore

<img src="docs/images/details.png" alt="Spartito e note" width="100%">

Si annulla tutto, anche ciò che fa Claude. Con `?` si vedono le scorciatoie. Il resto è nel [manuale](server/plak/mcp/USAGE.md), in inglese.

## Da sapere

- L'interfaccia parte in inglese: per averla in italiano, `···` → Language, oppure `plak language it`. Claude risponde nella lingua in cui gli si scrive.
- La chat usa il proprio abbonamento Claude. L'audio resta sul Mac.
- Per usarlo anche da Claude Code: `claude mcp add -s user plak -- "$PWD/server/.venv/bin/python" -m plak.mcp.server`
- Va usato con musica di cui si hanno i diritti.

## Licenza

Il codice è [MIT](LICENSE). Modelli e campioni si scaricano a parte e tengono la loro licenza; alcuni vietano l'uso commerciale.

<sub>Il brano nelle schermate è «I Will Not Let You Let Me Down» di [Josh Woodward](https://www.joshwoodward.com/song/IWillNotLetYouLetMeDown), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Per lavorare al codice si parte da [AGENTS.md](AGENTS.md).</sub>
