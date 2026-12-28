<p align="center"><img src="docs/images/hero.png" alt="Plak: a song split into tracks" width="100%"></p>

<h1 align="center">plak</h1>

<p align="center">Paste a YouTube link, get the separate tracks, change anything by asking Claude.<br>It runs on your Mac.</p>

<p align="center"><b>English</b> · <a href="README.it.md">Italiano</a></p>

## Install

You need a Mac with Apple Silicon, [Homebrew](https://brew.sh) and, for the chat, [Claude Code](https://claude.com/claude-code).

```sh
git clone https://github.com/martino-vigiani/plak.git
cd plak
./install.sh
plak
```

The first song also downloads the audio models (about 5 GB, once).
For the sampled instruments (piano, strings, organ…, about 6 GB) run `./install.sh --instruments`.

## Use

1. **Paste a link** or drop an audio file. A few minutes later you have voice, drums, bass, guitar, piano and the rest, each on its own track, with key, tempo, chords and sections.
2. **Ask Claude** in the bar at the bottom, or do it by hand.
3. **Export** the whole song or the single tracks.

<img src="docs/images/chat.png" alt="Asking Claude for a change" width="100%">

Things you can ask:

> Put wide strings under the choruses
>
> Make a remix of these two links
>
> Drop everything but the voice, four times, right before the chorus
>
> Make a trap beat in F minor

<img src="docs/images/details.png" alt="Sheet music and notes" width="100%">

Everything can be undone, including what Claude does. Press `?` in the app for the shortcuts.

## Good to know

- The interface is in English or Italian: `···` → Language. Claude answers in the language you write in.
- The chat uses your own Claude subscription. The audio stays on your Mac.
- To drive it from Claude Code too: `claude mcp add -s user plak -- "$PWD/server/.venv/bin/python" -m plak.mcp.server`
- Use it with music you have the rights to.

## License

The code is [MIT](LICENSE). Models and samples are downloaded separately and keep their own licenses; some forbid commercial use.

<sub>Song in the screenshots: “I Will Not Let You Let Me Down” by [Josh Woodward](https://www.joshwoodward.com/song/IWillNotLetYouLetMeDown), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Working on the code? Start from [AGENTS.md](AGENTS.md).</sub>
