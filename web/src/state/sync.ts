/** Collegamento col demone: progetto aperto, modifiche ottimistiche, eventi, riconnessione. */
import { player, setEngineProject } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { applyOps, predictable, reconcile, type Op } from "../model/ops.ts";
import type { Job, Project } from "../types.ts";
import { agentEvent, hush, loadChat } from "./chat.ts";
import { api, ApiError, exported, type Ask } from "./api.ts";
import { loadAsk, put } from "./ask.ts";
import { finished, seen as noticed } from "./finish.ts";
import { comeBack, draftOf, forget, leave } from "./places.ts";
import type { Ask as Move } from "../pointer/run.ts";
import { get, oops, set, dropEditToasts, toast, useStore, type Work } from "./store.ts";
import { home, LOOKS, QUIET } from "../model/work.ts";
import { view } from "../timeline/view.ts";
import { related } from "./roads.ts";

let base: Project | null = null;
let queue: { ops: Op[] }[] = [];
let parkedRemote: Project | null = null;
let chain: Promise<unknown> = Promise.resolve();
/** Un progetto appena creato, già in mano: si apre senza richiederlo. */
let ready: Project | null = null;

function show(): void {
  if (!base) return;
  const ops = queue.flatMap((b) => b.ops);
  const next = ops.length ? applyOps(base, ops) : base;
  const old = get().project;
  const project = old && old.id === next.id ? reconcile(old, next) : next;
  if (project === old) return;
  set((s) => {
    const ids = new Set(project.tracks.map((t) => t.id));
    const clipIds = new Set(project.tracks.flatMap((t) => t.clips.map((c) => c.id)));
    const arrived = { ...s.arrived };
    if (old && old.id === project.id) for (const t of project.tracks) if (!old.tracks.some((o) => o.id === t.id)) arrived[t.id] = performance.now();
    const gone = s.track !== null && !ids.has(s.track);
    return {
      project, arrived, track: gone ? null : s.track,
      clips: s.clips.every((c) => clipIds.has(c)) ? s.clips : s.clips.filter((c) => clipIds.has(c)),
      panel: gone && (s.panel === "track" || s.panel === "instrument") ? null : s.panel,
      roll: s.roll && ids.has(s.roll.trackId) && clipIds.has(s.roll.clipId) ? s.roll : null,
    };
  });
  setEngineProject(project);
}

function accept(p: Project): void {
  if (base && base.id === p.id && p.revision < base.revision) return;
  if (base && p.revision > base.revision) dropEditToasts();
  base = p;
  show();
}

/** Applica subito e salva. Ritorna quando il server ha confermato. */
export function commit(ops: Op[], label: string, o: { undo?: string } = {}): Promise<void> {
  const id = base?.id;
  if (!id || !ops.length) return Promise.resolve();
  const batch = { ops: ops.every(predictable) ? ops : [] };
  queue.push(batch);
  dropEditToasts();
  show();
  const run = chain.then(async () => {
    try {
      const p = await api.ops(id, ops, label);
      queue = queue.filter((b) => b !== batch);
      if (base?.id !== id) return;
      if (!parkedRemote || parkedRemote.revision < p.revision) parkedRemote = p;
      base = p.revision >= base.revision ? p : base;
      if (!queue.length) settle();
      show();
      if (o.undo) toast(o.undo, { edit: true, action: { label: t("Undo"), run: () => void undo() } });
    } catch (e) {
      queue = queue.filter((b) => b !== batch);
      if (!queue.length) settle();
      // `show` riparte da `base`: si torna a ciò che il server conosce davvero.
      show();
      if (e instanceof ApiError && !e.status) toast(t("Plak isn’t responding: the change wasn’t saved"), { tone: "error" }); else oops(e);
    }
  });
  chain = run;
  return run;
}
function settle(): void {
  if (parkedRemote && base && parkedRemote.id === base.id && parkedRemote.revision >= base.revision) base = parkedRemote;
  parkedRemote = null;
}

async function step(kind: "undo" | "redo"): Promise<boolean> {
  const id = base?.id;
  if (!id) return false;
  await chain;
  try { accept(await api[kind](id)); return true; } catch (e) {
    toast(e instanceof ApiError ? e.message : kind === "undo" ? t("Nothing left to undo") : t("Nothing left to redo"));
    return false;
  }
}
export const undo = async (): Promise<void> => { await step("undo"); };
export const redo = async (): Promise<void> => { await step("redo"); };

/** Va a un punto dello storico, un passo alla volta: `steps` positivo torna indietro, negativo va avanti. */
export async function backTo(steps: number): Promise<void> {
  const walk = async (n: number) => { for (let i = 0; i < Math.abs(n); i++) if (!(await step(n > 0 ? "undo" : "redo"))) return false; return true; };
  if (steps && await walk(steps)) toast(steps > 0 ? t("Back to the chosen point") : t("Changes restored"), { edit: true, action: { label: steps > 0 ? t("Restore") : t("Undo"), run: () => void walk(-steps) } });
}

/** Apre una variante. Senza `revision` parte da adesso; con `move` le modifiche da lì in poi (o l'ultima) lasciano questa strada. */
export async function fork(o: { revision?: number; move?: boolean } = {}, from = base?.id): Promise<boolean> {
  if (!from) return false;
  await chain;
  try {
    const origin = get().projects?.find((p) => p.id === from)?.name ?? get().project?.name ?? "";
    const made = ready = await api.fork(from, o);
    await refreshProjects();
    await openProject(made.id);
    for (let i = 0; i < 100 && get().project?.id !== made.id; i++) await new Promise((r) => setTimeout(r, 30));
    // Di una variante appena aperta parla già il nome in alto; di uno spostamento va detto cosa è successo all'altra strada.
    if (o.move) toast(t("Moved to “{name}”. “{origin}” is as it was before.", { name: made.name, origin }));
    return true;
  } catch (e) { oops(e); return false; }
}

// --- progetto aperto -------------------------------------------------------------
export async function openProject(id: string | null): Promise<void> {
  const route = id ? `#/p/${id}` : "#/", place = location.hash === LIST ? "projects" as const : "home" as const;
  if (location.hash !== route && !(!id && place === "projects")) { location.hash = route; return; }
  set({ place });
  if (id && get().work[id]?.state !== "run") seen(id);
  if (get().projectId === id && (id === null || get().project)) return;
  put(null);
  const talk = { chat: [], chatBusy: false, waiting: [], chatOpen: false, room: null };
  const fresh = { clips: [], selection: null, roll: null, arrived: {}, touched: {}, dialog: null, sheet: null, aiAt: 0, projectError: null };
  if (id && get().project && related(id, get().projectId as string)) {
    // Da una strada all'altra dello stesso brano si resta nello stesso punto, per confrontarle a orecchio, e nella stessa conversazione.
    const next = ready?.id === id ? ready : await api.project(id).catch(() => null);
    ready = null;
    if (fromHash() !== id) return;
    if (next) {
      const playing = player.playing, pos = player.position;
      leave(false);
      forget(id);
      player.pause();
      base = next; queue = []; parkedRemote = null;
      const same = next.tracks.some((x) => x.id === get().track);
      set((s) => ({ ...fresh, projectId: id, project: next, track: same ? s.track : null, panel: s.panel === "track" || s.panel === "instrument" ? (same ? s.panel : null) : s.panel }));
      setEngineProject(next);
      player.seek(Math.min(pos, next.duration));
      if (playing) void player.play().catch(() => {});
      void loadChat(id);
      return;
    }
  }
  leave();
  player.pause();
  base = null; queue = []; parkedRemote = null;
  player.setLoop(null);
  const was = draftOf(id);
  hush();
  set({ ...fresh, ...talk, projectId: id, family: id, project: null, track: null, panel: null });
  if (!id) { setEngineProject(null); player.seek(0); void refreshProjects(); return; }
  await reload();
  if (get().projectId !== id) return;
  comeBack(was);
  forget(id);
  void loadChat(id);
}
/** Dalla variante al brano da cui nasce. Lì il lavoro della variante non si vede: si dice che c'è ancora, e come tornarci. */
export function goUp(mother: { id: string; name: string }): void {
  const from = get().project;
  void openProject(mother.id);
  if (from) toast(t("This is “{name}”. The variant “{variant}” is saved.", { name: short(mother.name), variant: short(from.name) }), { ms: 9000, action: { label: t("Go back there"), run: () => void openProject(from.id) } });
}
async function reload(): Promise<void> {
  const id = get().projectId;
  if (!id) return;
  try {
    const p = await api.project(id);
    if (get().projectId === id) accept(p);
  } catch (e) {
    if (get().projectId === id && !get().project && (e as ApiError).status) set({ projectError: (e as Error).message });
  }
}
/** Progetti tolti dalla vista in attesa che passi l'avviso «Annulla». */
export const doomed = new Set<string>();
export async function refreshProjects(): Promise<void> {
  try { const list = (await api.projects()).filter((p) => !doomed.has(p.id)); set((s) => ({ projects: reconcile(s.projects, list) })); } catch { /* la connessione persa si vede già altrove */ }
}

export async function refreshSaved(): Promise<void> {
  try { const list = await api.saved(); set((s) => ({ saved: reconcile(s.saved, list) })); } catch { /* come sopra */ }
}

const LIST = "#/projects";
const fromHash = (): string | null => /^#\/p\/(.+)$/.exec(location.hash)?.[1] ?? null;

// --- eventi ------------------------------------------------------------------------
type Msg =
  | { type: "project"; project: Project; author?: string; label?: string; travel?: boolean }
  | { type: "project.removed"; id: string }
  | { type: "projects" }
  | { type: "saved" }
  | { type: "quota" }
  | { type: "job"; job: Job }
  | { type: "agent"; projectId: string; room?: string; event: Record<string, unknown> }
  | { type: "ask"; projectId: string; room?: string; ask: Ask | null }
  | ({ type: "screen" } & Move)
  | ({ type: "ui.command"; command: string } & Record<string, unknown>);

/** Claude's arrow is loaded the first time it is needed. */
let moved = false;
function receive(m: Msg): void {
  switch (m.type) {
    case "project": {
      if (m.project.id !== get().projectId) return;
      if (queue.length) { if (!parkedRemote || m.project.revision > parkedRemote.revision) parkedRemote = m.project; return; }
      const before = get().project;
      accept(m.project);
      if (m.author === "claude") {
        const now = performance.now(), after = get().project;
        set({ aiAt: now });
        const hit = after?.tracks.filter((x) => before?.tracks.find((o) => o.id === x.id) !== x) ?? [];
        if (hit.length) set((s) => ({ touched: { ...s.touched, ...Object.fromEntries(hit.map((x) => [x.id, now])) } }));
        if (m.label && !m.travel) toast(m.label, { edit: true, action: { label: t("Undo"), run: () => void undo() }, ms: 6000 });
      }
      return;
    }
    case "project.removed":
      forget(m.id);
      if (m.id === get().projectId) { toast(t("The project was deleted")); void openProject(null); }
      return;
    case "saved": void refreshSaved(); return;
    case "quota": set((s) => ({ quotaAt: s.quotaAt + 1 })); return;
    case "projects": void refreshProjects(); return;
    case "job": {
      const before = get().jobs[m.job.id]?.status, warning = m.job.result?.warning, fresh = m.job.status === "done" && before !== "done", here = m.job.projectId === get().projectId;
      set((s) => ({ jobs: { ...s.jobs, [m.job.id]: m.job } }));
      if (fresh && m.job.type.startsWith("import.") && typeof warning === "string") {
        const id = m.job.projectId ?? (m.job.result?.projectId as string | undefined) ?? null;
        toast(warning, { ms: 14000, ...(id && { action: { label: t("Analyze"), run: () => void api.job("analyze", id, {}).catch(oops) } }) });
      }
      if (fresh && here && m.job.id === get().sheet && typeof m.job.result?.trackId === "string") {
        const show = { sheet: m.job.result.trackId, dialog: "sheet" as const };
        // Si apre da solo se non si sta facendo altro: niente finestre sopra a ciò che si scrive.
        const at = document.activeElement, writing = at instanceof HTMLTextAreaElement || (at instanceof HTMLInputElement && at.type !== "range");
        if (get().dialog || writing || document.documentElement.classList.contains("scrubbing")) toast(t("The sheet music is ready"), { ms: 12000, action: { label: t("Open the sheet music"), run: () => set(show) } });
        else set(show);
      }
      const at = home(m.job), look = LOOKS[m.job.type];
      if (fresh && look && at && at !== get().projectId && !get().chatBusy && get().work[at]?.state !== "run" && get().work[m.job.chat ?? ""]?.state !== "run") tellOver(at, { state: "done", text: look.done, claude: false }, t("{done}: “{name}”", { done: look.done, name: named(at) }));
      if (fresh && here && m.job.type === "analyze") toast(t("Tempo, chords and sections updated"));
      // A riquadro chiuso il file pronto si annuncia da sé.
      if (fresh && m.job.type === "export" && get().dialog !== "export") {
        const name = exported(m.job.result)[0];
        toast(t("The file is ready"), { ms: 12000, ...(name && { action: { label: t("Show in Finder"), run: () => void api.reveal(name).catch(oops) } }) });
      }
      // The Tools window says it itself, next to what was being used.
      const shown = get().dialog === "attrezzi" && m.job.type === "attrezzo" && m.job.params["person"] === true; // it
      if (m.job.status === "error" && !shown && !QUIET.has(m.job.type) && m.job.projectId && m.job.projectId === get().projectId) oops(new Error(m.job.error ?? t("Something went wrong##job")));
      return;
    }
    case "agent":
      if (m.projectId) { over(m.projectId, m.event, m.room); abroad(m.projectId, m.event); }
      if (m.projectId === get().projectId) agentEvent(m.event);
      // Si sta guardando un'altra variante: la conversazione è la stessa, ma non si viene portati via da dove si è.
      else if (m.room && m.room === get().room) agentEvent({ ...m.event, projectId: undefined });
      // Entrati nel progetto nuovo prima che Claude finisse: la conversazione arriva qui solo adesso.
      else if (m.event.projectId && m.event.projectId === get().projectId && !get().chat.length) void loadChat(m.event.projectId as string);
      return;
    case "ask":
      if (m.projectId === get().projectId || (m.room && m.room === get().room)) put(m.ask);
      else if (m.ask) toast(t("Claude has a question in “{name}”", { name: named(m.projectId) }), { ms: 20000, action: { label: t("Open"), run: () => void openProject(m.projectId) } });
      return;
    case "ui.command": return command(m);
    case "screen": if (!m.stop || moved) { moved = true; void import("../pointer/run.ts").then((p) => p.screen(m)).catch(console.error); } return;
  }
}

const short = (n: string): string => n.length > 36 ? `${n.slice(0, 35)}…` : n;
const named = (id: string): string => short(get().projects?.find((p) => p.id === id)?.name ?? t("another project"));
function tellOver(id: string, w: Work, text: string): void {
  set((s) => ({ work: { ...s.work, [id]: w } }));
  toast(text, { ms: 6000, action: { label: t("Open"), run: () => void openProject(w.to ?? id) } });
}
/** Una risposta finita lascia il segno sul progetto dove porta; una fermata a mano no, e una nuova toglie quello di prima. */
function over(id: string, e: Record<string, unknown>, room?: string): void {
  if (e.kind === "text" || e.kind === "tool") return noticed(id);
  const ok = e.kind === "done";
  if ((!ok && e.kind !== "error") || e.cancelled || (id === get().projectId && get().chat.at(-1)?.cancelled)) return;
  void finished({ projectId: typeof e.projectId === "string" ? e.projectId : id, text: String((ok ? e.answer || e.text : e.message) ?? ""), ok, ...(typeof e.projectId !== "string" && { room }) });
}
/** Claude al lavoro in un progetto: si tiene il conto anche di quello aperto, che si può lasciare a metà. */
function abroad(id: string, e: Record<string, unknown>): void {
  const away = id !== get().projectId, to = typeof e.projectId === "string" ? e.projectId : undefined;
  const text = e.kind === "tool" ? `${e.helper ? `${e.helper}: ` : ""}${e.label ?? ""}` : e.kind === "text" ? t("Writing##claude") : "";
  if (text) { if (get().work[id]?.text !== text) set((s) => ({ work: { ...s.work, [id]: { state: "run", text, claude: true } } })); return; }
  if (e.kind !== "done" && e.kind !== "error") return;
  if (away && !e.cancelled && to !== get().projectId) {
    const bad = e.kind === "error";
    return tellOver(id, { state: bad ? "error" : "done", text: bad ? t("Stopped##claude") : t("Claude is done"), claude: true, ...(to && { to }) }, bad ? t("Claude stopped in “{name}”", { name: named(id) }) : t("Claude is done in “{name}”", { name: named(id) }));
  }
  seen(id);
}
const seen = (id: string): void => set((s) => { const { [id]: _, ...work } = s.work; return { work }; });
/** All'avvio e dopo un'interruzione si chiede chi sta lavorando. */
async function lookAround(): Promise<void> {
  const list = await api.agentActive().catch(() => null);
  if (!list) return;
  const { work, projectId, chatBusy } = get(), going = new Set(list.map((a) => a.projectId));
  const were = new Set(Object.entries(work).flatMap(([id, w]) => (w.claude && w.state === "run" ? [id] : [])));
  if (chatBusy && projectId) were.add(projectId);
  set((s) => ({ work: { ...Object.fromEntries(Object.entries(s.work).filter(([, w]) => w.state !== "run")), ...Object.fromEntries(list.flatMap((a) => a.projectId ? [[a.projectId, { state: "run", text: a.label, claude: true } as Work]] : [])) } }));
  if (lost) for (const id of were) if (!going.has(id)) void missed(id, lost);
  lost = 0;
}
/** Finita mentre il collegamento era caduto: l'evento non torna, si legge dalla cronologia. Le risposte di prima non contano. */
async function missed(id: string, since: number): Promise<void> {
  const h = await api.agentHistory(id).catch(() => null) as { busy?: boolean; messages?: { role?: string; text?: string; answer?: string; error?: string; cancelled?: boolean; time?: number }[] } | null;
  const last = h?.messages?.at(-1);
  if (!last || h?.busy || (last.role === "assistant" && (last.time ?? 0) * 1000 < since - 5000)) return;
  if (id === get().projectId) { hush(); set({ chat: [], chatBusy: false, waiting: [] }); await loadChat(id); }
  if (last.role === "assistant") receive({ type: "agent", projectId: id, event: last.error ? { kind: "error", message: last.error } : { kind: "done", text: last.text, answer: last.answer, cancelled: last.cancelled } });
}

function command(m: Record<string, unknown> & { command: string }): void {
  const time = [m.time, m.seconds, m.position].find((x) => typeof x === "number") as number | undefined;
  switch (m.command) {
    case "open": if (typeof m.projectId === "string") void openProject(m.projectId); return;
    case "play":
      // Il browser concede l'audio solo dopo un gesto nella pagina: finché non c'è, si chiede.
      if (!navigator.userActivation?.hasBeenActive) toast(t("Claude wants to play the song"), { ms: 20000, action: { label: t("Listen"), run: () => void player.play(time).catch(() => {}) } });
      else void player.play(time).catch(() => {});
      return;
    case "pause": player.pause(); return;
    case "seek": if (time !== undefined) player.seek(time); return;
    case "select": set({ track: (m.trackId as string) ?? null, panel: m.trackId ? "track" : null, clips: [] }); return;
    case "sheet": if (typeof m.trackId === "string") set({ sheet: m.trackId, dialog: "sheet" }); return;
    case "loop":
      player.setLoop(typeof m.start === "number" && typeof m.end === "number" ? { start: m.start, end: m.end } : null);
  }
}

let ws: WebSocket | null = null;
let tries = 0;
/** da quando manca il collegamento; 0 se non è mai caduto */
let lost = 0;
/** Il server riparte quando c'è una versione nuova: questa pagina è ancora quella di prima, e lo dice. */
async function newer(): Promise<void> {
  const mine = document.querySelector<HTMLScriptElement>('script[src*="/assets/index-"]')?.src.split("/").pop();
  if (!mine) return;
  try {
    const page = await (await fetch("/", { cache: "no-store" })).text();
    if (page.includes("/assets/index-") && !page.includes(mine)) toast(t("There’s a new version of Plak"), { ms: 3_600_000, action: { label: t("Reload"), run: () => location.reload() } });
  } catch { /* il server sta ancora ripartendo: ci si riprova alla prossima connessione */ }
}

function connect(): void {
  const s = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws = s;
  s.onopen = async () => {
    void newer();
    tries = 0;
    // Gli errori di quando era spenta non valgono più.
    set((s) => ({ conn: "online", toasts: s.conn === "offline" ? s.toasts.filter((x) => x.tone !== "error") : s.toasts }));
    lastUi = "";
    reportSoon();
    // Dopo un'interruzione si rilegge tutto: gli eventi persi non tornano.
    api.health().then((h) => set({ capabilities: h.capabilities ?? {} })).catch(() => {});
    api.jobs().then((l) => set((s) => ({ jobs: reconcile(s.jobs, Object.fromEntries(l.map((j) => [j.id, j]))) }))).catch(() => {});
    void refreshSaved();
    void lookAround();
    const here = get().projectId;
    if (here) { await reload(); void loadAsk(here); } else await refreshProjects();
    // Anche a progetto identico: il motore riprova le tracce che a server spento non riusciva a leggere.
    setEngineProject(get().project);
  };
  s.onmessage = (e) => { try { receive(JSON.parse(e.data as string) as Msg); } catch (err) { console.error(err); } };
  s.onclose = () => {
    if (ws !== s) return;
    tries++;
    lost ||= Date.now();
    if (tries > 1 || get().conn === "online") set({ conn: "offline" });
    setTimeout(connect, Math.min(4000, 400 * 1.6 ** tries));
  };
}

let lastUi = "", reportAt = 0, reporting = 0;
/** Racconta al demone cosa c'è sullo schermo: solo quando cambia, al massimo due volte al secondo. */
function reportSoon(): void {
  if (reporting) return;
  reporting = window.setTimeout(() => { reporting = 0; reportUi(); }, Math.max(0, reportAt + 500 - performance.now()));
}
function reportUi(): void {
  if (ws?.readyState !== WebSocket.OPEN) return;
  reportAt = performance.now();
  const { projectId, track, loop, looping, selection } = get();
  const m = JSON.stringify({
    type: "ui", projectId, trackId: track, playhead: Math.round(player.position * 100) / 100, playing: player.playing,
    loop: looping ? loop : null, selection: selection ? { start: selection.start, end: selection.end, trackIds: selection.tracks } : null,
  });
  if (m !== lastUi) { lastUi = m; ws.send(m); }
}

export function start(): void {
  addEventListener("hashchange", () => void openProject(fromHash()));
  void openProject(fromHash());
  void refreshProjects();
  connect();
  useStore.subscribe((s, p) => {
    if (s.projectId !== p.projectId || s.track !== p.track || s.loop !== p.loop || s.looping !== p.looping || s.selection !== p.selection || s.playing !== p.playing) reportSoon();
  });
  let seen = -1;
  view.tick((pos) => { if (pos !== seen) { seen = pos; reportSoon(); } });
}
