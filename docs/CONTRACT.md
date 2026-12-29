# Plak: contract between the modules

A local music studio for one person, on their own Mac (Apple Silicon, 48 kHz output).
You paste a YouTube link; the audio is split into tracks, analyzed and made editable. The user acts from the dashboard;
Claude acts on the same projects over MCP (from the Claude Code chat or the chat in the dashboard). Both see each other's changes live.

Priorities: sound quality, then perceived speed, then simplicity. UI texts are impersonal and short.

## Language

English is the source text, Italian the other language. What Claude reads is English only, and Claude answers in the language the user writes in.
The choice is saved in `settings.json` in the data home (`GET/PUT /api/settings {language}`, `language` in `/api/health`), `PLAK_LANG` overrides it, and the server writes it in `<html lang>`.
What the user reads goes through `t()`, the key being the English text, with the Italian in `server/plak/locales/it/*.json` and `web/src/locales/it/*.json`. Checks: `scripts/check-language.py` and `web/check-language.mjs`.

## Parts

| Folder | What |
| --- | --- |
| `engine/` | Rust crate `plak-engine`: mixer, effects, limiter. **A single DSP source**: compiled to wasm for the AudioWorklet and to a native dylib for the Python mixdown (same C ABI). What you hear is what you export. |
| `web/src/engine/` | TS AudioEngine: worklet + worker that downloads the PCM in chunks. Interface in `types.ts`. |
| `server/plak/core/` | Models, store, operations with undo, jobs, assets, peaks, mixdown, HTTP/WS API. |
| `server/plak/media/` | yt-dlp, decoding, separation, analysis. |
| `server/plak/instruments/` | Instrument catalog, samples, synth, rendering notes to audio. |
| `server/plak/music/` | Audio-to-notes transcription, instrument conversion, accompaniment, patterns, “listening” (metrics + images). |
| `server/plak/neural/` | Neural generation (ACE-Step or better) in a separate venv and process. |
| `server/plak/songs/` | Songs that are not in Plak: catalog and lyrics (`library.py`), where two songs meet (`match.py`), the `songs.find` job. |
| `server/plak/mcp/` | stdio MCP server that talks to the daemon over HTTP and starts it if it is off. |
| `server/plak/attrezzi/` | Custom tools Claude writes for itself: they run in a closed process (`recinto.py`), talk only to the `Banco` (the bench); function proposals. Format guide in `mcp/TOOLS.md`. | <!-- it -->
| `server/plak/agent/` | Chat in the dashboard: `claude -p` in stream-json with Plak's tools and two network ones (`WebSearch`, `WebFetch`, never toward this Mac), which in events are called `search_web` and `read_web_page`. The prompt is the same for everyone and always the current one, also in old conversations (`--system-prompt-snapshot off`): what the user can switch (internet, helpers, language) travels in `<settings>` with the message, only when it changes. `review.py`: an answer goes back to Claude once if Claude itself changed what is heard after its last listen (the history says who did it), or if the last check left a severe fault, or a medium one in a transition; Claude judges whether the answer already says it. The draft stays among the steps, and is the answer again (`restored` in `done`) if the second one doesn't come whole. Claude Code too old for the options in use: the chat says to update it. `helpers.py` has the helpers, Claude Code's subagents: each has its own `plak` MCP server with only the tools it needs (`PLAK_HELPER=listen\|make\|tools`), and `mcp/helper.py` refuses there every change to the user's song: `make` changes only the forks it created itself. |
| `web/` | Vite + React 19 + TypeScript. |

Each one writes ONLY in its own folder (plus its own tests in `server/tests/test_<module>*.py`). If `core/models.py`, `types.ts` or this file must change, write it in the final report: the coordinator decides. Exception: `core/` may fix `models.py`.

## Where things live

- Python 3.12 with `uv`, project in `server/` (package `plak`). Add dependencies with `uv add` from `server/` (uv's lock holds up to parallel use; if it fails, retry).
- Data: `$PLAK_HOME`, default `~/Library/Application Support/Plak/` with `projects/<id>/{project.json,history.jsonl,assets/}`, `models/`, `instruments/`, `cache/`, `exports/`, `attrezzi/` (`<name>/{attrezzo.py,scheda.json,prima.py}` `proposte.json`, and `uses.json`: how many times each tool worked on a song and its last failure), `settings.json`. Never in the repo. `history.jsonl` is the save (one line per change, fsync before answering); `project.json` is rewritten at most once a minute and at shutdown, and whoever reads it from outside calls `store.flush()` first. **Tests use a temporary `PLAK_HOME`** (but may read the real `models/` and `instruments/` via `PLAK_MODELS` and `PLAK_INSTRUMENTS`). <!-- it -->
- Paths: only from `plak.core.paths` (`home()`, `projects_dir()`, `models_dir()`, `instruments_dir()`, `cache_dir()`, `exports_dir()`).
- Daemon: `http://127.0.0.1:4888`, loopback only, `Host` and `Origin` checked. In development Vite runs on 5188 and proxies.

## Audio

float32, 48 kHz, stereo, `np.ndarray` of shape `(frames, 2)`. Models that want 44.1 kHz resample on their own with soxr VHQ and return exactly the same number of frames.
Assets on disk: `assets/<assetId>.flac` + `<assetId>.json` (`Asset`) + `<assetId>.peaks`. The FLAC is 24 bit and holds the audio divided by 2^e, with e in its comment (`plak:e=1`), so nothing over full scale is clipped and quiet tracks keep their precision (error at most 138 dB under the peak). Until December 2026 they were `<assetId>.f32` (bare interleaved float32): both are read, and `core/compact.py` converts the old ones in quiet moments. It does so only in a temporary home or in the daemon started by `plak` (for the usual home, on 4888), and never if `projects`, `salvati` or `cache/renders` is a link: a trial server, a test or a script pointed at real data converts nothing (`compact.allowed`). Read them only with `core.assets`: `read_pcm` (a stretch, or all of it, in memory), `Shelf` (many small reads, as the engine does), `Sound` (one open file); nobody writes decoded audio to disk.
**Idle projects.** After 3 days without being opened (`pulizia.FERMO`; the date of the project folder says when), a project gives up its played notes, which come back bit for bit in a few seconds at the next opening. Until then the clip is `pending` with its old `renderAssetId`: `peaks` answers as always, `pcm` answers 503 and the player keeps that track silent until the `project` event. Code that needs the sound calls `handlers.settle` first.
The separated tracks summed must give back the original mix (the residual goes into `other`).
Melodic instruments get a name only if the 53-instrument network and the macOS recognizer agree (`media/strumenti.py`); otherwise they stay in `other`. <!-- it -->

`.peaks`: header `OTPK`, u32 version=1, u32 number of levels, then per level u32 framesPerBucket, u32 nBucket; then the data of each level, 6 bytes per bucket: i8 min, i8 max, u8 rms, u8 low, u8 mid, u8 high (energy per band, 0..255, sqrt). Levels: 256, 1024, 4096, 16384 frames.

## Store and operations (`core/store.py`, `core/ops.py`)

```python
store.list_projects() -> list[dict]             # summaries
store.create(name, bpm=120, key="", ...) -> Project
store.get(project_id) -> Project                # copy
store.apply(project_id, ops: list[dict], *, label: str, author: "utente"|"claude"|"sistema") -> Project
# record=False: leaves no undo entries (import and system jobs)
store.undo(project_id) / store.redo(project_id) -> Project
store.history(project_id) -> list[{revision,label,author,time}]
store.add_asset(project_id, audio: np.ndarray) -> Asset      # writes, computes peaks, lufs, peak
store.read_asset(project_id, asset_id, start=0, frames=None) -> np.ndarray  # only that stretch is read
```
`apply` is atomic: all the ops or none, a single undo entry, one WS event. Errors: `OpError` with a message in the user's language. `label` is read by the user (through `t()`); the `author` values are stored as they are (`utente` = user, `sistema` = system).

Ops (`{"op": ..., ...}`), all in camelCase:
`project.update{patch}` · `project.setTempo{bpm}` (rescales notes, stretches audio, moves clips and grid) · `project.transpose{semitones}` (does not touch drums) ·
`marker.add{marker}` · `marker.update{markerId,patch:{start,end,text}}` · `marker.remove{markerId}` (markers: `{id:"mrk_…", start, end|null, text ≤200, by}`, in time order, at most 300; they follow tempo changes) ·
`track.add{track,index?}` · `track.update{trackId,patch}` · `track.remove{trackId}` · `track.move{trackId,index}` · `track.duplicate{trackId}` ·
`clip.add{trackId,clip}` · `clip.update{trackId,clipId,patch}` · `clip.remove{trackId,clipId}` · `clip.split{trackId,clipId,time,newId?}` · `clip.duplicate{trackId,clipId,times,gap?}` ·
`notes.set{trackId,clipId,notes}` · `notes.edit{trackId,clipId,add?,update?,remove?}` ·
`effect.add{target,effect,index?}` · `effect.update{target,effectId,patch}` · `effect.remove{target,effectId}` · `effect.move{target,effectId,index}` (`target` = trackId or `"master"`) ·
`automation.set{trackId,param,points}` · `master.update{patch}`.

**Variants.** A variant is a project with `parent:{id,revision,label,song,time}`: `revision` is the last change of the parent that it contains (0 = none), `song` the name of the original song. Without `move` it starts from now, or from how it was after `revision`, with an empty history. With `move`, change `revision` (or the last one) and the following ones go into the variant with their history entries (⌘Z takes it back to the starting point) and the parent goes back to before, in one go, repeatable with redo. Audio is linked, not shared: deleting the parent does not touch the variants, which then act as root. `project` events carry `travel:true` when the move was through history instead of adding a change.

**One conversation per song.** A project and its variants share the conversation, the `claude` session and only one job at a time. `room` (id of the original) identifies it in `GET /api/agent/history` and in the `agent` and `ask` events; `projectId` stays the project the request started in. On disk the variants have `{"room":id}`, which holds even when the parent has been deleted; earlier copies are merged at first read, in time order.

**Chat that follows.** If Claude creates or opens another project, `done.projectId` says which and the conversation continues there. In a different song, if there already was one over there: the arriving one is replaced when it is its beginning, otherwise it receives the last exchange (`carry`).

After every apply the store recomputes `duration` and, for midi or transposed/stretched clips whose content changed, sets `renderStatus:"pending"` (keeping the old `renderAssetId`, so something is still heard) and starts the render in the background; when the render is ready it updates the clip without creating an undo entry. The cache is by content hash.

**Instrument tails:** a midi clip's `clip.duration` says where the notes end, not the sound. The engine (browser and native) and the mixdown play the `renderAssetId` of a clip with `notes` to the end of the asset, so release and reverb fade out naturally; explicit `fadeOut`s apply on the duration and cut there. During playback, the full export adds the final tail (up to 8 s, cut below -70 dBFS). Audio clips always end at `duration`.

## Jobs (`core/jobs.py`)

```python
from plak.core.jobs import job, JobContext

@job("separate", heavy=True)            # heavy: one at a time
def separate_job(ctx: JobContext, **params) -> dict:
    ctx.progress(0.3, t("Separating the vocals"))  # 0..1, text the user reads
    ctx.check()                          # raises if cancelled
    ctx.project_id; ctx.store
    return {...}
```
Import order: playable song (~5 s), separated tracks, then bpm, chords and sections. Leaves no undo entries; a `warning` in the result must be shown.
Only one large model in RAM at a time: whoever loads one calls `core.ram.only(name)`, which closes the idle ones (never one that is computing). For `generate.neural` see `neural/GUIDE.md`.

Synchronous handlers in a thread. Each module registers its own in `<module>/handlers.py`, imported by the app at startup (light imports: models and big libraries are imported inside the function).

| Job | Module | Parameters → effect |
| --- | --- | --- |
| `import.url` | media | `url, separate=true, name?` → creates a project, downloads, analyzes, separates, adds tracks. The project appears right away with the mix, then the separated tracks arrive. Result `{projectId}` |
| `import.file` | media | `path, separate=true, name?`; with `projectId` adds the file as a track |
| `separate` | media | `trackId, model="6stem"` → new tracks in place of that one (which stays, muted). On an already separated melodic track (“Other”) it splits only that one; if there is a single instrument inside, it changes its name and role |
| `separate.drums` | media | `trackId` → kick, snare, toms, hi-hat, cymbals |
| `analyze` | media | bpm, beats, key, chords, sections |
| `transcribe` | music | `trackId, start?, end?` → new midi track |
| `convert` | music | `trackId, instrument, muteOriginal=true, octave=0, simplify=0..1` → midi track played by the new instrument |
| `accompany` | music | `instrument, style, start?, end?, density=0..1, octave=0` → track that follows the project's chords, key and beats |
| `seam` | music | `at?, around=8, read=true, cursor?, points?, every?` → check of a transition (`remix/seam.py`), changes nothing: `{at, start, end, verdict, faults:[{kind,severity,start,end,text,remedy}], notes, reading:{expected,heard,like,missing,garbled}}`. With `points`, or `every` joint of the song (`remix/joints.py`): `{joints:[the same], left:[points past the first 16]}`; the ones that have not changed come from memory |
| `remix` | remix | `first, second, mode="sovrapponi"|"passaggio"|"alterna"|"intreccio"|"idee"|"prove", take?, style?, bars?, outAt?, inAt?, voiceOut?, voiceIn?, nudge?, versions?, scenes?, bpm?, semitones?, name?` → new project, the originals do not change. Modes: overlay, transition, alternate, weave, ideas, previews, in that order. `first` gives tempo and key. `voiceOut`/`voiceIn` (transition): end of a word in the first, start of one in the second, in seconds; `nudge` in beats. `versions` (previews): `[{voiceOut, voiceIn, bars?, nudge?, name?}]`. `scenes` (weave): `[{name, bars, base:1|2, drums, voice:1|2|"alterna"|"insieme", hook, effect, turn, baseAt?, voiceAt?}]` (`alterna` = the two voices take turns, `insieme` = the second answers where the first rests; for the drums, both sets). `hook`, true unless said: the other song's melody, made of the half bars that follow the chords of the backing (`remix/follow.py`). The result also has `fronts` (levels by scene) and `joints`, as in `seam`. If a song comes in mid-bar the project has explicit `downbeats` and `beats`, with one short bar. Result `{projectId, meet, gap?, versions?, scenes?, notes, …}`; `idee` creates nothing: `{pairs, voices, semitones, …}` | <!-- it -->
| `songs.find` | songs | `project?, artists?, words?, song?, start?, end?, limit=5` → songs that are not in Plak: `{songs:[{title,artists,bpm,key,tempo,move,score,meet:[{kind:"chain"|"words"|"rhyme"|"flow",what,one,two}]?,lines?}], of, artists, near, notes}`; with `song`, its lines. New artists are learned first (`songs/library.py`: Deezer for titles and previews, LRCLIB for lyrics; `cache/songs/`) |
| `words` | music | `trackId?, language?, again?` → the sung lyrics, remembered per audio. Read from `GET /api/projects/{id}/words?track=&find=` → `{known, language, lines:[{start,end,text,sure,trackId,words}], found?}` |
| `attrezzo` | attrezzi | `nome, parametri?, person?, copy?` → runs a custom tool on the project. `{attrezzo, testo, stampe, passi, revisions, variants:[{id,name}]}` (`passi` = undo entries left, `revisions` = which ones, for `…/retract`). `person`: started by hand from the Tools window, so the text and the errors are in the user's language and without lines of code. If it stops halfway, or is cancelled, the project goes back to how it was. A personal tool never tested is tested by itself first | <!-- it -->
| `attrezzo.prova` | attrezzi | `nome`, without a project → tests the tool on a fake, hidden song (`prova_…`) that is then deleted. `{attrezzo, ok, messaggio}`: a failed test is a result, not an error | <!-- it -->
| `generate.neural` | neural | see the module |
| `export` | core | `format="wav24"|"wav32"|"flac"|"mp3"|"m4a", start?, end?, stems=false, targetLufs?` → file in `exports/` |

## HTTP API

`GET/POST /api/projects` · `GET/DELETE /api/projects/{id}` · `POST /api/projects/{id}/duplicate` · `POST /api/projects/{id}/ops {ops,label,author}` · `POST …/undo` `…/redo` · `POST …/retract {revisions,label}` (takes back only those changes: what came after stays) · `GET …/history`
`POST /api/projects/{id}/fork {name?,revision?,move?,author?}` → the variant (201) · `GET …/tree` → `[{id,name,parent,updated,steps:[history entries]}]`, root first
`GET /api/projects/{id}/assets/{assetId}/pcm` (bare float32 whatever is on disk, HTTP Range, `no-store`: the page keeps its own chunks, Chrome makes no copies) · `GET …/peaks`
`POST /api/jobs {type,projectId?,params}` · `GET /api/jobs` · `GET /api/jobs/{id}` · `DELETE /api/jobs/{id}`
`POST /api/upload` (multipart → `{path}`) · `GET /api/exports/{file}` · `POST /api/exports/{file}/reveal` (shows it in the Finder)
`GET /api/instruments` · `GET /api/instruments/{id}/preview?pitch=60&phrase=0|1` (wav, cached)
In `InstrumentInfo`, `name`, `familyName`, parameter `label`s and `optionLabels` are in the user's language and `englishName` is always English. `family` (an Italian id: `Organi`, `Tastiere`, `Archi`…), parameter keys and option values are stored ids: compare them, never translate them. <!-- it -->
`POST /api/projects/{id}/listen {start?,end?,trackIds?,compareTo?}` → report from `music.listen` (metrics + findings + base64 PNG). A finding has a `remedy`, or a `note` when it may well be wanted
`POST /api/projects/{id}/loudness {start,end,groups:[[trackId]]}` → `{lufs:[number|null]}`, each group heard together without the master (`null`: silent there)
`GET/PUT /api/ui` state of the open dashboard (project, selected track, playhead, loop, playing)
`GET/PUT /api/settings {language}` → `{language, languages}`
`POST /api/ui/command {command:"open"|"play"|"pause"|"seek"|"select"|"loop"|"sheet", …}` forwarded to the dashboard over WS

`POST /api/ui/screen {projectId?,steps:[{do:"point"|"click"|"type"|"set"|"close",target,text,value,note,trackId?,time?,until?}]}` moves Claude's arrow in the window in front (`core/screen.py`, `web/src/pointer/`) → `{lines:[…]}`, or `{why:"none"|"hidden"|"elsewhere"|"off"|"slow"}` when nothing was shown. No steps: what can be pressed. WS `{type:"screen",id,room,…}`, then `{type:"screen",id,stop:true}`; the window answers `POST /api/ui/screen/{id}/claim {why?}` → `{go}` (one window only) and `POST /api/ui/screen/{id} {lines}`. The limits are enforced in the page (`yours` in `pointer/page.ts`); helpers have no arrow. MCP: `use_screen`.
`POST /api/ask {projectId,chatId?,question,start,end,point,options}` a question to the listener: stays open until the answer → `{open,answer}` (`open:false` without a dashboard, `answer:null` after 240 s; if the asker disconnects the card disappears; one at a time per conversation, otherwise 409). `chatId`: the conversation it appears in, if it is not the song's · `GET /api/ask?projectId=` → `{ask|null}` · `POST /api/ask/{id} {choice}` (index of the option)
`GET /api/projects/{id}/piece?start=&end=` a stretch of the mix as wav, 30 s at most
`GET/POST /api/saved` · `POST /api/saved/use {projectId, how:"copy"|"sound", savedId | fromProject+fromTrack, onto?, at?}` · `GET/DELETE /api/saved/{id}` · `GET /api/saved/{id}/heard` · `POST /api/saved/{id}/restore` (trash, 30 days). A saved item is self-contained: it stays even if the project disappears. It is a track (`{projectId, trackId, name?, note?}`, note ≤ 600 characters) or a **set** (`{projectId, name, note, pieces:{trackId: what it does there}, start, end}`, text ≤ 4,000, stretch ≤ 90 s): one single saved item, holding the tracks that make it, `scena` (who plays on each beat, measured) and `ascolto.m4a`. With the same name from the same project it is updated. From a set, `savedId`+`fromTrack` takes one piece; `copy` without a piece takes them all in a single change, and `at` brings its stretch there <!-- it -->
`GET /api/attrezzi` · `POST /api/attrezzi {nome, codice}` (without `codice` goes back to the version that worked; `changes:{"exact text":"new text"}` instead of `codice` corrects only that) · `GET/DELETE /api/attrezzi/{nome}` · `POST /api/attrezzi/{nome}/restore` (trash, 30 days). The built-in ones are read-only. `parametri` is `{name: {valore, spiega, label?, range?:[from,to], choices?, names?, kind?:"track"|"tracks"|"moment"|"stretch"|"song"}}`: `label` and `names` are what the form shows, in the user's language; a value outside `range` or `choices` is refused. To test and use them: the `attrezzo.prova` and `attrezzo` jobs <!-- it -->
`GET /api/proposte` · `POST /api/proposte {titolo, dati:{cosa,mancava,come,esempio?,attrezzo?}}` (a duplicate raises `volte`) · `PATCH /api/proposte/{id} {stato:"nuova"|"vista"|"mandata"|"fatta"}` · `DELETE /api/proposte/{id}` <!-- it -->
`GET /api/projects/{id}/tracks/{trackId}/sheet?hands=both|right|left&small=` → `{title,hands,pages:[svg],notes:[[id,start,end]],bars:[[number,start,end]]}` · `…/sheet.musicxml` (download)
`POST /api/agent/message {projectId,text,model?,effort?:"low"|"medium"|"high"|"xhigh"|"max",web?:bool,helpers?:bool,images?,tags?:[{kind:"traccia"|"punto"|"progetto"|"salvato"|"attrezzo"|"helper",id,name}]}` (`tags`: what the text writes as `@name`; the kinds are track, marker, project, saved, custom tool, helper; for a part of the song the id is `start-end` in seconds; only those that exist count, and they come back in the history; `web:false` takes the network tools away from Claude; `helpers:false` lets it call helpers only when asked) · `POST /api/agent/cancel` · `POST /api/agent/reset` · `GET /api/agent/history?projectId=` <!-- it -->
`POST /api/projects/{id}/timeline {every,start?,end?,trackIds?}` → `{steps:[{start,end,bar,beat,section,chord,words}],measures:[name],mix:[[…]],tracks:[{id,name,role,data:[[…]]}]}`, at most 200 steps: every measure on the same steps (`music/frames.py`; `every`: “beat”, “1/2 beat”, “bar”, “section”, seconds). Inside tools it is `o.timeline`, up to 20,000 steps
`GET /api/helpers` → `[{name,description,instructions,can:"listen"|"make"|"tools"|"web",model:""|"opus"|"sonnet"|"haiku",builtin}]` · `POST /api/helpers {name,description,instructions,can?:"listen"|"make",model?}` creates or replaces a personal one · `DELETE /api/helpers/{name}` → the one removed. They live in `helpers.json`
`GET /api/disk` → `{voci:{name:bytes}, liberabili:{item:bytes}, liberi}` · `POST /api/disk/clean` → `{liberati:{item:bytes}}`. What gets cleaned, when and how much is kept lives only in `core/pulizia.py`: whoever writes a new file in `cache/` adds its rule there · after each cleanup the audio still in the old format is converted, stopping as soon as Plak works or plays · `DELETE /api/disk/trash` → `{freed}`, only after the user has confirmed <!-- it -->

`GET /api/models` → `[{id,name,what,state:"ready"|"arriving"|"missing",size,download,got,total,removable,optional}]` (bytes; `optional`: Plak works without it, and it downloads only when a person asks) · `DELETE /api/models/{id}` → `{freed}`, refused while a job runs or if the models are outside Plak's folder · job `models.get {model}`. The list is in `plak/downloads.py`; whoever downloads a model wraps it in `core/fetching.py`, so its progress is seen whoever started it.
`GET /api/health` → `{ok,version,language,capabilities:{separation,neural,instruments,agent}}`
Errors: `{"error": "text in the user's language"}` with the right status code.

WS `/ws`, JSON messages `{type,…}`:
server→client: `project {project}` (complete, at every change, with `author` and `label`), `project.removed {id}`, `projects` (list changed), `saved` (saved items changed), `job {job}`, `ui.command {…}`, `ask {projectId, ask:{id,projectId,question,start,end,point,options,time}|null}` (outside the conversation, inside the song to listen to; `null`: closed), `agent {projectId, event:{kind:"text"|"tool"|"toolResult"|"done"|"error", …}}`. `toolResult.made`: the id of what was created (a fork, a remix, a song), with `label` “Created a fork “Name””. A helper is a `tool` with `helper` (its name) and `label` (its task); its own steps are `tool` and `toolResult` with `by`, the id of that `tool`; it ends with a `toolResult` with `said` (its answer) and `seconds`. In the history the step has `helper`, `said`, `seconds` and `inside`. Several work at the same time. `done.answer`: what Claude says after the last tool. `done.seconds`: how long it took; in the history it is on the message, and every step has `at`, the characters already said when it started (what comes after the last step is the answer). `done.projectId`: the chat created a project and the dashboard moves there. `done.project`: which project the answer talks about (in the history it is on the message): the minutes it quotes are that one's.

**References in answers.** A link `[text](plak:…)`: `1:14` an instant, `1:14-1:29` a stretch, `trk_x` a track, `prj_x/` in front another project; `?solo=trk_a,trk_b` or `?senza=trk_a` which tracks are heard (`senza` = without; only while listening, the project does not change). `web/src/model/links.ts` reads them; badly written ones stay as text. <!-- it -->
client→server: `ui {…}` (like PUT /api/ui, at most 4 per second).

## Public functions between modules

```python
# media
importer.fetch(url, dest_dir, progress, cancelled) -> dict(path,title,artist,duration,thumbnail)
importer.decode(path) -> np.ndarray
separation.separate(audio, model="6stem", progress=None, cancelled=None) -> dict[str, np.ndarray]
separation.separate_drums(audio, progress=None, cancelled=None) -> dict[str, np.ndarray]
separation.riconosci(voci, progress=None, cancelled=None) -> (tracks, names)     # other, piano, guitar -> the instruments that are there  <!-- it -->
analysis.analyze(audio, stems=None) -> dict(bpm, beats, downbeats, time_signature, key, chords, sections)
# instruments
catalog.list_instruments() -> list[InstrumentInfo]; catalog.get(id); catalog.search(text) -> list[InstrumentInfo]   # search takes English and Italian
catalog.FAMILIES  # family id -> English name
render.render_notes(instrument_id, notes: list[Note], duration: float, params=None) -> np.ndarray   # tail included beyond duration
stretch.process(audio, semitones=0.0, ratio=1.0, preserve_formants=False) -> np.ndarray
# music
transcribe.transcribe(audio, role, analysis=None) -> list[Note]
notation.parse(text, bpm, ...) -> list[Note]          # compact notation for Claude
listen.report(audio, bpm=None, beats=None, key=None, reference=None) -> dict(metrics, findings, images)
# core
mixdown.render(project, start=0, end=None, track_ids=None, apply_master=True) -> np.ndarray
```

Automated volume (`gainDb`) is absolute: it replaces the track's. Changing the track volume also moves its points (`ops.py` and `model/ops.ts` do the same math). Moved points are not clipped (they may go below -100): the engine sets the limits, so moving the fader down and back up returns to the starting point. In note tracks, “quieter over a stretch” writes here (`slicing.lane`, `laneRange`) instead of cutting the clip, which would break held notes; in audio the stretch becomes a clip of its own.

## Effects (`Effect.type` → `params`)

`eq` lowGain,lowFreq(100),midGain,midFreq(1000),midQ(0.8),highGain,highFreq(8000) · `filter` mode(hp|lp|bp),freq,q ·
`compressor` threshold(-18),ratio(3),attackMs(10),releaseMs(120),kneeDb(6),makeupDb(0) · `saturation` drive(0..1),mix ·
`reverb` space(room|hall|plate|cathedral),mix(0..1),decay(s),predelayMs,damping(0..1) · `delay` timeMs,feedback(0..0.95),mix,pingpong(0|1) ·
`chorus` rate,depth,mix · `tremolo` rate,depth · `crush` bits,rateHz,mix · `width` width(0..2) · `duck` source(trackId),amountDb,attackMs,releaseMs.
Every parameter is smoothed (no zipper noise), no clicks on play/pause/seek/loop, no allocations in the audio callback.

## Working rules for agents

- **Core limit:** the Mac is in use. EVERYTHING that takes more than one core or lasts more than 10 s (models, benchmarks, cargo, long pytest runs, vite build, audio processing, test scripts) goes through `scripts/heavy.sh <command>`: one at a time, 3 threads, low priority. No `-n auto`, pools at `os.cpu_count()`, several processes in parallel. If the lock is taken, wait or do something else (code, reading), do not work around it. Hold the lock in short pieces (<5 min).
- **Optimize first, then test big:** short samples, one case at a time, full test only at the end. Delivered code also uses cores with restraint: no polling, ~0% CPU at rest, bounded pools (`PLAK_THREADS`, default 4).
- No `git` that changes state: commit, stash, checkout, reset are done only by the coordinator. No `pkill`/`killall`: close only the PID you started. Browser: `agent-browser --session <your own name>` and `close` at the end.
- **Deletions:** only paths you created in this session, written in full or taken from the variable of your own `mktemp -d`. Never `rm` with wildcards outside your own folder (an `rm -rf "$TMPDIR"tmp.*/casa` has already emptied another session's folder). For tests use a folder with your own prefix: `mktemp -d "$TMPDIR/plak-<module>.XXXXXX"`. <!-- it -->
- Test services on your own ports, never 4888, and closed at the end.
- No “fake” code: if something does not work, say so in the report. A green test must be able to turn red.
- Verify with measurements (SNR, LUFS, latency, seconds). Library documentation with context7 before using them.
- Small, clear files, comments only where needed (the existing ones are in Italian and stay; new ones in English).
- Final report: what is there, real measurements, what is missing or risky. 40 lines at most.
