# Plak: contratto tra i moduli

Studio musicale locale per una persona sola, sul proprio Mac (Apple Silicon, uscita a 48 kHz).
Si incolla un link YouTube, l'audio viene separato in tracce, analizzato e reso modificabile. L'utente agisce dalla dashboard;
Claude agisce sugli stessi progetti via MCP (dalla chat di Claude Code o dalla chat nella dashboard). Tutti e due vedono le modifiche dell'altro dal vivo.

Priorità: qualità del suono, poi velocità percepita, poi semplicità. UI in italiano, impersonale, breve.

## Pezzi

| Cartella | Cosa | 
| --- | --- |
| `engine/` | Crate Rust `plak-engine`: mixer, effetti, limiter. **Una sola fonte DSP**: compilata in wasm per l'AudioWorklet e in dylib nativa per il mixdown Python (stesso C ABI). Quello che si sente è quello che si esporta. |
| `web/src/engine/` | AudioEngine TS: worklet + worker che scarica il PCM a pezzi. Interfaccia in `types.ts`. |
| `server/plak/core/` | Modelli, store, operazioni con undo, job, asset, picchi, mixdown, API HTTP/WS. |
| `server/plak/media/` | yt-dlp, decodifica, separazione, analisi. |
| `server/plak/instruments/` | Catalogo strumenti, campioni, synth, resa delle note in audio. |
| `server/plak/music/` | Trascrizione audio→note, conversione di strumento, accompagnamento, pattern, «ascolto» (metriche + immagini). |
| `server/plak/neural/` | Generazione neurale (ACE-Step o migliore) in un venv e processo a parte. |
| `server/plak/mcp/` | Server MCP stdio che parla col demone via HTTP e lo avvia se è spento. |
| `server/plak/attrezzi/` | Attrezzi che Claude si scrive da solo: girano in un processo chiuso (`recinto.py`), parlano solo col `Banco`; proposte di funzioni. Guida al formato in `mcp/ATTREZZI.md`. |
| `server/plak/agent/` | Chat nella dashboard: `claude -p` in stream-json con gli strumenti di Plak e due di rete (`WebSearch`, `WebFetch`, mai verso questo Mac), che negli eventi si chiamano `search_web` e `read_web_page`. |
| `web/` | Vite + React 19 + TypeScript. |

Ognuno scrive SOLO nella propria cartella (più i propri test in `server/tests/test_<modulo>*.py`). Se serve cambiare `core/models.py`, `types.ts` o questo file, si scrive nel report finale: decide il coordinatore. Eccezione: `core/` può correggere `models.py`.

## Dove stanno le cose

- Python 3.12 con `uv`, progetto in `server/` (pacchetto `plak`). Le dipendenze si aggiungono con `uv add` da `server/` (il lock di uv regge il parallelo; se fallisce si riprova).
- Dati: `$PLAK_HOME`, default `~/Library/Application Support/Plak/` con `projects/<id>/{project.json,history.jsonl,assets/}`, `models/`, `instruments/`, `cache/`, `exports/`, `attrezzi/` (`<nome>/{attrezzo.py,scheda.json,prima.py}` e `proposte.json`). Mai nel repo. `history.jsonl` è il salvataggio (una riga per modifica, fsync prima di rispondere); `project.json` si riscrive al più una volta al minuto e allo spegnimento, e chi lo legge da fuori chiama prima `store.flush()`. **I test usano una `PLAK_HOME` temporanea** (ma possono leggere `models/` e `instruments/` veri via `PLAK_MODELS` e `PLAK_INSTRUMENTS`).
- Percorsi: solo da `plak.core.paths` (`home()`, `projects_dir()`, `models_dir()`, `instruments_dir()`, `cache_dir()`, `exports_dir()`).
- Demone: `http://127.0.0.1:4888`, solo loopback, controllo di `Host` e `Origin`. In sviluppo Vite sta su 5188 e fa da proxy.

## Audio

float32, 48 kHz, stereo, `np.ndarray` di forma `(frames, 2)`. I modelli che vogliono 44,1 kHz ricampionano da soli con soxr VHQ e restituiscono esattamente lo stesso numero di frame.
Asset su disco: `assets/<assetId>.f32` (PCM interlacciato nudo) + `<assetId>.json` (`Asset`) + `<assetId>.peaks`.
Le tracce separate sommate devono ridare il mix originale (il residuo va in `other`).
Gli strumenti melodici hanno un nome solo se la rete a 53 strumenti e il riconoscitore di macOS sono d'accordo (`media/strumenti.py`); se no restano in `other`.

`.peaks`: header `OTPK`, u32 versione=1, u32 numero livelli, poi per livello u32 framesPerBucket, u32 nBucket; poi i dati di ogni livello, per bucket 6 byte: i8 min, i8 max, u8 rms, u8 low, u8 mid, u8 high (energia per banda, 0..255, sqrt). Livelli: 256, 1024, 4096, 16384 frame.

## Store e operazioni (`core/store.py`, `core/ops.py`)

```python
store.list_projects() -> list[dict]             # riassunti
store.create(name, bpm=120, key="", ...) -> Project
store.get(project_id) -> Project                # copia
store.apply(project_id, ops: list[dict], *, label: str, author: "utente"|"claude"|"sistema") -> Project
# record=False: non lascia voci di undo (import e lavori di sistema)
store.undo(project_id) / store.redo(project_id) -> Project
store.history(project_id) -> list[{revision,label,author,time}]
store.add_asset(project_id, audio: np.ndarray) -> Asset      # scrive, calcola picchi, lufs, peak
store.read_asset(project_id, asset_id, start=0, frames=None) -> np.ndarray  # memmap
```
`apply` è atomica: o tutte le op o nessuna, una sola voce di undo, un evento WS. Errori: `OpError` con messaggio in italiano.

Op (`{"op": ..., ...}`), tutte in camelCase:
`project.update{patch}` · `project.setTempo{bpm}` (riscala note, stira audio, sposta clip e griglia) · `project.transpose{semitones}` (non tocca batterie) ·
`marker.add{marker}` · `marker.update{markerId,patch:{start,end,text}}` · `marker.remove{markerId}` (segnaposti: `{id:"mrk_…", start, end|null, text ≤200, by}`, in ordine di tempo, al massimo 300; seguono il cambio di tempo) ·
`track.add{track,index?}` · `track.update{trackId,patch}` · `track.remove{trackId}` · `track.move{trackId,index}` · `track.duplicate{trackId}` ·
`clip.add{trackId,clip}` · `clip.update{trackId,clipId,patch}` · `clip.remove{trackId,clipId}` · `clip.split{trackId,clipId,time}` · `clip.duplicate{trackId,clipId,times,gap?}` ·
`notes.set{trackId,clipId,notes}` · `notes.edit{trackId,clipId,add?,update?,remove?}` ·
`effect.add{target,effect,index?}` · `effect.update{target,effectId,patch}` · `effect.remove{target,effectId}` · `effect.move{target,effectId,index}` (`target` = trackId o `"master"`) ·
`automation.set{trackId,param,points}` · `master.update{patch}`.

**Varianti.** Una variante è un progetto con `parent:{id,revision,label,song,time}`: `revision` è l'ultima modifica della madre che contiene (0 = nessuna), `song` il nome del brano capostipite. Senza `move` parte da adesso, o da com'era dopo `revision`, con lo storico vuoto. Con `move` la modifica `revision` (o l'ultima) e le successive passano nella variante con le loro voci di storico (⌘Z la riporta al punto di partenza) e la madre torna a prima, in un colpo solo e ripetibile con redo. L'audio è collegato, non condiviso: eliminare la madre non tocca le varianti, che allora fanno da radice. Gli eventi `project` portano `travel:true` quando ci si è mossi nello storico invece di aggiungere una modifica.

**Una conversazione per brano.** Un progetto e le sue varianti condividono la conversazione, la sessione di `claude` e un solo lavoro alla volta. `room` (id del capostipite) la identifica in `GET /api/agent/history` e negli eventi `agent` e `ask`; `projectId` resta il progetto in cui è partita la richiesta. Su disco le varianti hanno `{"room":id}`, che vale anche a madre eliminata; le copie di prima si riuniscono alla prima lettura, in ordine di tempo.

**Chat che segue.** Se Claude crea o apre un altro progetto, `done.projectId` dice quale e la conversazione prosegue lì. In un brano diverso, se di là ce n'era già una: quella di arrivo viene sostituita quando ne è l'inizio, altrimenti riceve l'ultimo scambio (`carry`).

Dopo ogni apply lo store ricalcola `duration` e, per le clip midi o trasposte/stirate con contenuto cambiato, mette `renderStatus:"pending"` (tenendo il vecchio `renderAssetId`, così si continua a sentire qualcosa) e lancia la resa in background; a resa pronta aggiorna la clip senza creare una voce di undo. La cache è per hash del contenuto.

**Code degli strumenti:** `clip.duration` di una clip midi dice dove finiscono le note, non il suono. Motore (browser e nativo) e mixdown suonano il `renderAssetId` di una clip con `notes` fino alla fine dell'asset, così rilascio e riverbero si spengono naturalmente; i `fadeOut` espliciti valgono sulla durata e lì tagliano. Durante la riproduzione, l'export intero aggiunge la coda finale (fino a 8 s, tagliata sotto -70 dBFS). Le clip audio finiscono sempre a `duration`.

## Job (`core/jobs.py`)

```python
from plak.core.jobs import job, JobContext

@job("separate", heavy=True)            # heavy: uno alla volta
def separate_job(ctx: JobContext, **params) -> dict:
    ctx.progress(0.3, "Separo la voce")  # 0..1, testo per l'utente
    ctx.check()                          # solleva se annullato
    ctx.project_id; ctx.store
    return {...}
```
Ordine dell'import: brano ascoltabile (~5 s), tracce separate, poi bpm, accordi e sezioni. Non lascia voci nell'annulla; `warning` nel risultato va mostrato.
Un solo modello grande in RAM alla volta: chi ne carica uno chiama `core.ram.only(nome)`, che chiude quelli a riposo (mai uno che sta calcolando). Per `generate.neural` vedi `neural/GUIDA.md`.

Handler sincroni in un thread. Ogni modulo registra i suoi in `<modulo>/handlers.py`, importato dall'app all'avvio (import leggeri: modelli e librerie grosse si importano dentro la funzione).

| Job | Modulo | Parametri → effetto |
| --- | --- | --- |
| `import.url` | media | `url, separate=true, name?` → crea progetto, scarica, analizza, separa, aggiunge tracce. Il progetto compare subito con il mix, poi arrivano le tracce separate. Risultato `{projectId}` |
| `import.file` | media | `path, separate=true, name?`; con `projectId` aggiunge il file come traccia |
| `separate` | media | `trackId, model="6stem"` → nuove tracce al posto di quella (che resta, muta). Su una traccia melodica già separata («Altro») divide solo quella; se dentro c'è uno strumento solo, le cambia nome e ruolo |
| `separate.drums` | media | `trackId` → cassa, rullante, tom, hi-hat, piatti |
| `analyze` | media | bpm, beat, tonalità, accordi, sezioni |
| `transcribe` | music | `trackId, start?, end?` → traccia midi nuova |
| `convert` | music | `trackId, instrument, muteOriginal=true, octave=0, simplify=0..1` → traccia midi suonata dallo strumento nuovo |
| `accompany` | music | `instrument, style, start?, end?, density=0..1, octave=0` → traccia che segue accordi, tonalità e beat del progetto |
| `seam` | music | `at?, around=8, read=true, cursor?` → verifica di un passaggio (`remix/seam.py`), non cambia niente: `{at, start, end, verdict, faults:[{kind,severity,start,end,text,remedy}], notes, reading:{expected,heard,like,missing,garbled}}` |
| `remix` | remix | `first, second, mode="sovrapponi"|"passaggio"|"alterna"|"intreccio"|"idee"|"prove", take?, style?, bars?, outAt?, inAt?, voiceOut?, voiceIn?, nudge?, versions?, scenes?, bpm?, semitones?, name?` → progetto nuovo, gli originali non cambiano. `first` dà tempo e tonalità. `voiceOut`/`voiceIn` (passaggio): fine di una parola del primo, inizio di una del secondo, in secondi; `nudge` in movimenti. `versions` (prove): `[{voiceOut, voiceIn, bars?, nudge?, name?}]`. `scenes` (intreccio): `[{name, bars, base:1|2, drums, voice:1|2|"alterna"|"insieme", hook, effect, turn, baseAt?, voiceAt?}]`. Se un brano entra a metà battuta il progetto ha `downbeats` e `beats` espliciti, con una battuta corta. Risultato `{projectId, meet, gap?, versions?, scenes?, notes, …}`; «idee» non crea niente: `{pairs, voices, semitones, …}` |
| `words` | musica | `trackId?, language?, again?` → il testo cantato, ricordato per audio. Si legge da `GET /api/projects/{id}/words?track=&find=` → `{known, language, lines:[{start,end,text,sure,trackId,words}], found?}` |
| `attrezzo` | attrezzi | `nome, parametri?` → usa un attrezzo sul progetto. `{attrezzo, testo, stampe, passi}` (`passi` = voci di undo lasciate). Se si ferma a metà, o si annulla, il progetto torna com'era. Un attrezzo personale mai provato si prova prima da solo |
| `attrezzo.prova` | attrezzi | `nome`, senza progetto → prova l'attrezzo su un brano finto, nascosto (`prova_…`) e poi cancellato. `{attrezzo, ok, messaggio}`: una prova andata male è un risultato, non un errore |
| `generate.neural` | neural | vedi modulo |
| `export` | core | `format="wav24"|"wav32"|"flac"|"mp3"|"m4a", start?, end?, stems=false, targetLufs?` → file in `exports/` |

## API HTTP

`GET/POST /api/projects` · `GET/DELETE /api/projects/{id}` · `POST /api/projects/{id}/duplicate` · `POST /api/projects/{id}/ops {ops,label,author}` · `POST …/undo` `…/redo` · `GET …/history`
`POST /api/projects/{id}/fork {name?,revision?,move?,author?}` → la variante (201) · `GET …/tree` → `[{id,name,parent,updated,steps:[voci dello storico]}]`, radice per prima
`GET /api/projects/{id}/assets/{assetId}/pcm` (HTTP Range, `no-store`: la pagina tiene i suoi pezzi, Chrome non ne fa copie) · `GET …/peaks`
`POST /api/jobs {type,projectId?,params}` · `GET /api/jobs` · `GET /api/jobs/{id}` · `DELETE /api/jobs/{id}`
`POST /api/upload` (multipart → `{path}`) · `GET /api/exports/{file}` · `POST /api/exports/{file}/reveal` (mostra nel Finder)
`GET /api/instruments` · `GET /api/instruments/{id}/preview?pitch=60&phrase=0|1` (wav, in cache)
`POST /api/projects/{id}/listen {start?,end?,trackIds?,compareTo?}` → report di `music.listen` (metriche + PNG base64)
`GET/PUT /api/ui` stato della dashboard aperta (progetto, traccia selezionata, playhead, loop, in riproduzione)
`POST /api/ui/command {command:"open"|"play"|"pause"|"seek"|"select"|"loop"|"sheet", …}` inoltrato via WS alla dashboard
`POST /api/ask {projectId,chatId?,question,start,end,point,options}` domanda a chi ascolta: resta aperta fino alla risposta → `{open,answer}` (`open:false` senza dashboard, `answer:null` dopo 240 s; se chi chiede si scollega la scheda sparisce; una alla volta per conversazione, sennò 409). `chatId`: la conversazione in cui compare, se non è quella del brano · `GET /api/ask?projectId=` → `{ask|null}` · `POST /api/ask/{id} {choice}` (indice dell'opzione)
`GET /api/projects/{id}/piece?start=&end=` un tratto del mix in wav, al massimo 30 s
`GET/POST /api/saved` · `POST /api/saved/use {projectId, how:"copy"|"sound", savedId | fromProject+fromTrack, onto?, at?}` · `GET/DELETE /api/saved/{id}` · `GET /api/saved/{id}/heard` · `POST /api/saved/{id}/restore` (cestino, 30 giorni). Un salvato è autonomo: resta anche se il progetto sparisce. È una traccia (`{projectId, trackId, name?, note?}`, nota ≤ 600 caratteri) o un **insieme** (`{projectId, name, note, pieces:{trackId: cosa fa lì}, start, end}`, testo ≤ 4.000, tratto ≤ 90 s): un salvato solo, con dentro le tracce che lo fanno, `scena` (chi suona a ogni movimento, misurato) e `ascolto.m4a`. Con lo stesso nome dallo stesso progetto si aggiorna. Di un insieme `savedId`+`fromTrack` prende un pezzo; `copy` senza pezzo li prende tutti in una modifica sola, e `at` porta lì il suo tratto
`GET /api/attrezzi` · `POST /api/attrezzi {nome, codice}` (senza `codice` torna alla versione che funzionava) · `GET/DELETE /api/attrezzi/{nome}` · `POST /api/attrezzi/{nome}/restore` (cestino, 30 giorni). Quelli di serie si leggono soltanto. Per provarli e usarli: i job `attrezzo.prova` e `attrezzo`
`GET /api/proposte` · `POST /api/proposte {titolo, dati:{cosa,mancava,come,esempio?,attrezzo?}}` (un doppione alza `volte`) · `PATCH /api/proposte/{id} {stato:"nuova"|"vista"|"fatta"}` · `DELETE /api/proposte/{id}`
`GET /api/projects/{id}/tracks/{trackId}/sheet?hands=both|right|left&small=` → `{title,hands,pages:[svg],notes:[[id,inizio,fine]],bars:[[numero,inizio,fine]]}` · `…/sheet.musicxml` (scarica)
`POST /api/agent/message {projectId,text,model?,effort?:"low"|"medium"|"high"|"xhigh"|"max",web?:bool,images?,tags?:[{kind:"traccia"|"punto"|"progetto"|"salvato"|"attrezzo",id,name}]}` (`tags`: ciò che nel testo è scritto `@name`; di una parte del brano l'id è `inizio-fine` in secondi; valgono solo quelli che esistono, e tornano nella storia; `web:false` toglie a Claude gli strumenti di rete) · `POST /api/agent/cancel` · `POST /api/agent/reset` · `GET /api/agent/history?projectId=`
`GET /api/disk` → `{voci:{nome:byte}, liberabili:{voce:byte}, liberi}` · `POST /api/disk/clean` → `{liberati:{voce:byte}}`. Che cosa si pulisce, quando e quanto se ne tiene sta solo in `core/pulizia.py`: chi scrive un file nuovo in `cache/` ci aggiunge la sua regola
`GET /api/health` → `{ok,version,capabilities:{separation,neural,instruments,agent}}`
Errori: `{"error": "testo in italiano"}` con codice giusto.

WS `/ws`, messaggi JSON `{type,…}`:
server→client: `project {project}` (completo, a ogni cambio, con `author` e `label`), `project.removed {id}`, `projects` (lista cambiata), `saved` (salvati cambiati), `job {job}`, `ui.command {…}`, `ask {projectId, ask:{id,projectId,question,start,end,point,options,time}|null}` (fuori la conversazione, dentro il brano da ascoltare; `null`: chiusa), `agent {projectId, event:{kind:"text"|"tool"|"toolResult"|"done"|"error", …}}`. `toolResult.made`: l'id di ciò che è nato (un fork, un remix, un brano), con `label` «Creato un fork «Nome»». `done.answer`: ciò che Claude dice dopo l'ultimo strumento. `done.seconds`: quanto ci ha messo; nella storia sta nel messaggio, e ogni passo ha `at`, i caratteri già detti quando è partito (ciò che viene dopo l'ultimo passo è la risposta). `done.projectId`: la chat ha creato un progetto e la dashboard ci si sposta. `done.project`: di quale progetto parla la risposta (nella storia sta nel messaggio): i minuti che cita sono suoi.

**Rimandi nelle risposte.** Un link `[testo](plak:…)`: `1:14` un istante, `1:14-1:29` un tratto, `trk_x` una traccia, `prj_x/` davanti un altro progetto; `?solo=trk_a,trk_b` o `?senza=trk_a` quali tracce si sentono (solo all'ascolto, il progetto non cambia). Li legge `web/src/model/links.ts`; quelli scritti male restano testo.
client→server: `ui {…}` (come PUT /api/ui, al massimo 4 al secondo).

## Funzioni pubbliche tra moduli

```python
# media
importer.fetch(url, dest_dir, progress, cancelled) -> dict(path,title,artist,duration,thumbnail)
importer.decode(path) -> np.ndarray
separation.separate(audio, model="6stem", progress=None, cancelled=None) -> dict[str, np.ndarray]
separation.separate_drums(audio, progress=None, cancelled=None) -> dict[str, np.ndarray]
separation.riconosci(voci, progress=None, cancelled=None) -> (tracce, nomi)     # other, piano, guitar -> gli strumenti che ci sono
analysis.analyze(audio, stems=None) -> dict(bpm, beats, downbeats, time_signature, key, chords, sections)
# instruments
catalog.list_instruments() -> list[InstrumentInfo]; catalog.get(id); catalog.search(text) -> list[InstrumentInfo]
render.render_notes(instrument_id, notes: list[Note], duration: float, params=None) -> np.ndarray   # coda inclusa oltre duration
stretch.process(audio, semitones=0.0, ratio=1.0, preserve_formants=False) -> np.ndarray
# music
transcribe.transcribe(audio, role, analysis=None) -> list[Note]
notation.parse(text, bpm, ...) -> list[Note]          # notazione compatta per Claude
listen.report(audio, bpm=None, beats=None, key=None, reference=None) -> dict(metrics, findings, images)
# core
mixdown.render(project, start=0, end=None, track_ids=None, apply_master=True) -> np.ndarray
```

Il volume automatizzato (`gainDb`) è assoluto: sostituisce quello della traccia. Cambiare il volume della traccia sposta anche i suoi punti (`ops.py` e `model/ops.ts` fanno lo stesso conto). I punti spostati non si tagliano (possono scendere sotto -100): i limiti li mette il motore, così giù e su col cursore si torna al punto di partenza. Nelle tracce a note «più piano in un tratto» scrive qui (`slicing.lane`, `laneRange`) invece di tagliare la clip, che spezzerebbe le note tenute; nell'audio il tratto diventa una clip a sé.

## Effetti (`Effect.type` → `params`)

`eq` lowGain,lowFreq(100),midGain,midFreq(1000),midQ(0.8),highGain,highFreq(8000) · `filter` mode(hp|lp|bp),freq,q ·
`compressor` threshold(-18),ratio(3),attackMs(10),releaseMs(120),kneeDb(6),makeupDb(0) · `saturation` drive(0..1),mix ·
`reverb` space(room|hall|plate|cathedral),mix(0..1),decay(s),predelayMs,damping(0..1) · `delay` timeMs,feedback(0..0.95),mix,pingpong(0|1) ·
`chorus` rate,depth,mix · `tremolo` rate,depth · `crush` bits,rateHz,mix · `width` width(0..2) · `duck` source(trackId),amountDb,attackMs,releaseMs.
Ogni parametro è liscio (niente zipper), niente clic a play/pausa/seek/loop, niente allocazioni nel callback audio.

## Regole di lavoro per gli agenti

- **Limite di core:** il Mac è in uso. TUTTO ciò che occupa più di un core o dura più di 10 s (modelli, benchmark, cargo, pytest lunghi, vite build, elaborazioni audio, script di prova) passa da `scripts/heavy.sh <comando>`: uno alla volta, 3 thread, priorità bassa. Niente `-n auto`, pool a `os.cpu_count()`, più processi in parallelo. Se il lock è occupato si aspetta o si fa altro (codice, lettura), non lo si aggira. Tenere il lock a pezzi corti (<5 min).
- **Prima si ottimizza, poi si prova in grande:** campioni corti, un caso alla volta, prova completa solo alla fine. Anche il codice consegnato usa i core con misura: niente polling, a riposo ~0% CPU, pool limitati (`PLAK_THREADS`, default 4).
- Niente `git` che cambia stato: commit, stash, checkout, reset li fa solo il coordinatore. Niente `pkill`/`killall`: si chiude solo il PID avviato da sé. Browser: `agent-browser --session <nome proprio>` e `close` alla fine.
- **Cancellazioni:** solo percorsi creati da sé in questa sessione, scritti per intero o presi dalla variabile del proprio `mktemp -d`. Mai `rm` con caratteri jolly fuori dalla propria cartella (un `rm -rf "$TMPDIR"tmp.*/casa` ha già svuotato la cartella di un'altra sessione). Per le prove si usa una cartella con prefisso proprio: `mktemp -d "$TMPDIR/plak-<modulo>.XXXXXX"`.
- Servizi di prova su porte proprie, mai 4888, e chiusi alla fine.
- Niente codice «finto»: se una cosa non riesce si dice nel report. Un test verde deve poter diventare rosso.
- Verificare con misure (SNR, LUFS, latenza, secondi). Documentazione delle librerie con context7 prima di usarle.
- File piccoli e chiari, commenti solo dove servono, in italiano.
- Report finale: cosa c'è, misure vere, cosa manca o è rischioso. Massimo 40 righe.
