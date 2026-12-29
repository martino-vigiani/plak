<p align="center"><img src="docs/images/hero.png" alt="Plak: a song split into tracks" width="100%"></p>

<h1 align="center">plak</h1>

<p align="center">Paste a YouTube link, get the separate tracks, change anything by asking Claude.<br>It runs on your Mac.</p>

<p align="center"><b>English</b> · <a href="README.it.md">Italiano</a></p>

## What it is

Plak is a small music studio that opens in your browser. You give it a song, it takes the song apart into its instruments, and from there you can change it: turn the guitar down in one chorus, swap the piano for an organ, mix it with another song, or start a beat from nothing.

You don't need to know how to use a studio. You say what you want to hear and Claude does it on the tracks, in front of you. If you prefer to do it yourself, everything can be edited by hand too.

## What it does

- **Splits a song into tracks**: vocals, drums, bass, guitar, piano and the other instruments it recognizes. It also finds tempo, key, chords and sections.
- **Edits**: cut, move, repeat, fade, change volume in one spot only, add reverb, echo and other effects, change tempo or key.
- **Changes instruments**: a track becomes notes, and another instrument plays them.
- **Remixes two songs**: the vocals of one over the beat of the other, a transition between the two, or a mix of both. Tempo, key and volume line up by themselves.
- **Finds what to remix with**: name the artists you listen to, and Claude looks through their songs for the line that picks up yours, the same words, a rhyme or the same flow, in a tempo and key that fit.
- **Makes music from scratch**: beats, or new parts that follow the chords of the song.
- **Reads the lyrics**: ask where a line is sung, or cut right on a word.
- **Shows sheet music**: right and left hand for the piano, to print or open in MuseScore.
- **Keeps versions**: try an idea in a variant, the original stays as it was. Save the sounds and moments you like and use them in other songs.
- **Builds its own tools**: when something is missing Claude writes it, tests it and keeps it. The good ones can be proposed here as an issue, only if you send them.
- **Asks for a second opinion**: Claude can call helpers, other Claudes with one job each. One listens with fresh ears, others make a version each at the same time. They never touch your song, you can write your own, and you decide if Claude calls them by itself.
- **Exports** the whole song or the single tracks, in WAV, FLAC, MP3 or M4A.

## Install

You need a Mac with Apple Silicon, [Homebrew](https://brew.sh) and, for the chat, an up-to-date [Claude Code](https://claude.com/claude-code) (`claude update`).

```sh
git clone https://github.com/martino-vigiani/plak.git
cd plak
./install.sh
plak
```

The first song also downloads the audio models (about 2.5 GB, once).
For the sampled instruments (piano, strings, organ…, about 2.4 GB on disk, 8 GB to download) run `./install.sh --instruments`.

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
> Find me a song that picks up the last line of this verse
>
> Drop everything but the voice, four times, right before the chorus
>
> Make a trap beat in F minor

<img src="docs/images/details.png" alt="Sheet music and notes" width="100%">

Everything can be undone, including what Claude does. Press `?` in the app for the shortcuts. The rest is in the [manual](server/plak/mcp/USAGE.md).

## Performance

Measured on a MacBook Air M5 with 32 GB, on a song of 2:50, once the models are downloaded:

| | |
|---|---|
| Splitting it into the main tracks | 26 s |
| Recognizing the other instruments | 13 s |
| Tempo, key and chords | 7 s |
| **Whole song, ready to edit** | **46 s** |
| Memory while it works | about 2 GB |
| When idle | about 100 MB, 0% CPU |

The models that split and analyze the song run on the Mac's GPU with [MLX](https://github.com/ml-explore/mlx), and the audio engine is written in Rust.

## Good to know

- The interface is in English or Italian: `···` → Language. Claude answers in the language you write in.
- The chat uses your own Claude subscription. The audio stays on your Mac. When Claude looks for songs, only artist names and titles go out, to Deezer and [LRCLIB](https://lrclib.net).
- `···` → Disk space shows what Plak takes, how far the downloads are, and lets you remove the models.
- To drive it from Claude Code too: `claude mcp add -s user plak -- "$PWD/server/.venv/bin/python" -m plak.mcp.server`
- Use it with music you have the rights to.

## License

The code is [MIT](LICENSE), except for a few files rewritten from other projects, listed in [THIRD_PARTY.md](THIRD_PARTY.md) (the drum transcription is not for commercial use). Models and samples are downloaded separately and keep their own licenses; some forbid commercial use.

<sub>Song in the screenshots: “I Will Not Let You Let Me Down” by [Josh Woodward](https://www.joshwoodward.com/song/IWillNotLetYouLetMeDown), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Working on the code? Start from [AGENTS.md](AGENTS.md).</sub>
