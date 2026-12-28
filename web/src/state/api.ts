import { t, type Language } from "../i18n.ts";
import type { InstrumentInfo, Job, Parent, Project, ProjectSummary, SavedTrack } from "../types.ts";
import type { Op } from "../model/ops.ts";
import type { Tag, Waiting } from "./store.ts";

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method, headers: body === undefined ? {} : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(t("Plak isn’t responding"), 0);
  }
  const data = await r.json().catch(() => null) as { error?: string } | null;
  // 502/504 arrivano dal proxy quando il demone è spento.
  if (!r.ok) throw new ApiError(data?.error ?? (r.status >= 500 ? t("Plak isn’t responding") : t("Request failed ({status})", { status: r.status })), data?.error ? r.status : 0);
  return data as T;
}
const p = (id: string) => `/projects/${encodeURIComponent(id)}`;

export interface HistoryEntry { revision: number; label: string; author: string; time: number; undone?: boolean }
/** Una strada dell'albero: il progetto o una sua variante, con le sue modifiche dalla più vecchia. */
export interface Road { id: string; name: string; parent: Parent | null; updated: number; steps: HistoryEntry[] }
export interface Health { ok: boolean; version: string; capabilities: Record<string, boolean> }

/** Una segnalazione dell'ascolto: `ops` è il rimedio già pronto, quando c'è. */
export interface Finding { severity: "alto" | "medio" | "basso"; code: string; message: string; remedy?: string; start: number | null; end: number | null; ops: Op[] } // it
export interface Listening { metrics: { lufs: number | null; truePeakDb: number | null }; findings: Finding[] }

/** Una domanda di Claude su un punto del brano: si ascolta un tratto e si sceglie. `projectId` è il brano da ascoltare. */
export interface Ask { id: string; projectId: string; question: string; start: number; end: number; point: number; options: string[]; time: number }

/** Un piccolo programma di Claude: di serie, o fatto su misura e provato. */
/** A parameter of a tool: where it starts, what it says of itself, and what it accepts. `label` and `names` are in the user's language. */
export interface Param { valore: string | number | boolean | null | unknown[]; spiega: string; label?: string; range?: [number, number]; choices?: (string | number)[]; names?: string[]; kind?: "track" | "tracks" | "moment" | "stretch" | "song" }
export interface Tool { nome: string; serie: boolean; descrizione: string; parametri: Record<string, Param>; prova: { ok: boolean; messaggio: string } | null }
/** Someone Claude hands a task to. `can`: gives an opinion, or works on a variant of its own (the built-in ones may do other things). */
export interface Helper { name: string; description: string; instructions: string; can: string; model: "" | "opus" | "sonnet" | "haiku"; builtin: boolean }
/** Una funzione che a Claude è mancata mentre lavorava. */
export interface Idea { id: string; titolo: string; cosa: string; mancava: string; come: string; esempio: string; attrezzo: string; volte: number; stato: "nuova" | "vista" | "mandata" | "fatta" } // it

/** Bytes on disk, item by item, and what can go without losing anything. */
export interface Disk { voci: Record<string, number>; liberabili: Record<string, number>; liberi: number } // it
/** A model (`optional`: it downloads only if someone asks): `got` of `total` bytes while it arrives (0: not known yet), or where an interrupted download stopped. */
export interface Model { id: string; name: string; what: string; state: "ready" | "arriving" | "missing"; size: number; download: number; got: number; total: number; removable: boolean; optional: boolean }

export type Hands = "both" | "right" | "left";
/** Pagine in SVG; `notes` e `bars` dicono quando suona ogni segno (id o numero, inizio, fine). */
export interface Sheet { title: string; hands: boolean; pages: string[]; notes: [string, number, number][]; bars: [number, number, number][] }

/** Una finestra della quota di Claude: percentuali del conto intero (`used`) e di questo brano (`here`, stimata). */
export interface Window { id: "five_hour" | "seven_day"; used: number; here: number; resetsAt: number | null }
export interface Quota { at: number | null; windows: Window[] }

export const api = {
  quota: (id: string) => call<Quota>("GET", `/agent/quota?projectId=${encodeURIComponent(id)}`),
  health: () => call<Health>("GET", "/health"),
  setLanguage: (language: Language) => call<unknown>("PUT", "/settings", { language }),
  projects: () => call<ProjectSummary[]>("GET", "/projects"),
  create: (name: string, extra: object = {}) => call<Project>("POST", "/projects", { name, ...extra }),
  project: (id: string) => call<Project>("GET", p(id)).then((x): Project => ({ ...x, markers: x.markers ?? [] })),
  remove: (id: string) => call<unknown>("DELETE", p(id)),
  duplicate: (id: string) => call<Project>("POST", `${p(id)}/duplicate`),
  ops: (id: string, ops: Op[], label: string) => call<Project>("POST", `${p(id)}/ops`, { ops, label, author: "utente" }),
  undo: (id: string) => call<Project>("POST", `${p(id)}/undo`),
  redo: (id: string) => call<Project>("POST", `${p(id)}/redo`),
  fork: (id: string, o: { revision?: number; move?: boolean; name?: string }) => call<Project>("POST", `${p(id)}/fork`, o),
  tree: (id: string) => call<Road[]>("GET", `${p(id)}/tree`),
  listen: (id: string, q: object = {}) => call<Listening>("POST", `${p(id)}/listen`, q),
  peaks: async (id: string, asset: string): Promise<ArrayBuffer> => {
    const r = await fetch(`/api${p(id)}/assets/${asset}/peaks`);
    if (!r.ok) throw new ApiError(t("Waveform not available"), r.status);
    return r.arrayBuffer();
  },
  saved: () => call<SavedTrack[]>("GET", "/saved"),
  save: (projectId: string, trackId: string) => call<SavedTrack>("POST", "/saved", { projectId, trackId }),
  unsave: (id: string) => call<unknown>("DELETE", `/saved/${id}`),
  useSaved: (projectId: string, savedId: string, how: "copy" | "sound", more: { onto?: string; fromTrack?: string; at?: number } = {}) => call<{ trackId: string }>("POST", "/saved/use", { projectId, savedId, how, ...more }),
  heardUrl: (s: { id: string; created: number }) => `/api/saved/${s.id}/heard?v=${Math.round(s.created)}`,
  keepAgain: (id: string) => call<SavedTrack>("POST", `/saved/${id}/restore`),
  sheet: (id: string, track: string, hands: Hands, small: boolean) => call<Sheet>("GET", `${p(id)}/tracks/${track}/sheet?hands=${hands}&small=${small}`),
  sheetFile: (id: string, track: string, hands: Hands) => `/api${p(id)}/tracks/${track}/sheet.musicxml?hands=${hands}`,
  tools: () => call<Tool[]>("GET", "/attrezzi"), // it
  dropTool: (name: string) => call<unknown>("DELETE", `/attrezzi/${encodeURIComponent(name)}`), // it
  keepTool: (name: string) => call<Tool>("POST", `/attrezzi/${encodeURIComponent(name)}/restore`), // it
  toolCode: (name: string) => call<{ codice: string }>("GET", `/attrezzi/${encodeURIComponent(name)}`).then((x) => x.codice), // it
  helpers: () => call<Helper[]>("GET", "/helpers"),
  saveHelper: ({ name, description, instructions, can, model }: Helper) => call<Helper>("POST", "/helpers", { name, description, instructions, can, model }),
  dropHelper: (name: string) => call<Helper>("DELETE", `/helpers/${encodeURIComponent(name)}`),
  disk: () => call<Disk>("GET", "/disk"),
  cleanDisk: () => call<unknown>("POST", "/disk/clean"),
  emptyTrash: () => call<unknown>("DELETE", "/disk/trash"),
  models: () => call<Model[]>("GET", "/models"),
  dropModel: (id: string) => call<unknown>("DELETE", `/models/${id}`),
  ideas: () => call<Idea[]>("GET", "/proposte"),
  markIdea: (id: string, stato: Idea["stato"]) => call<Idea>("PATCH", `/proposte/${id}`, { stato }),
  dropIdea: (id: string) => call<unknown>("DELETE", `/proposte/${id}`),
  jobs: () => call<Job[]>("GET", "/jobs"),
  job: (type: string, projectId: string | null, params: object) => call<Job>("POST", "/jobs", { type, projectId, params }),
  /** Takes back only these changes: what came after them stays. */
  retract: (id: string, revisions: number[], label: string) => call<unknown>("POST", `/projects/${id}/retract`, { revisions, label }),
  cancelJob: (id: string) => call<unknown>("DELETE", `/jobs/${id}`),
  instruments: () => call<InstrumentInfo[]>("GET", "/instruments"),
  upload: async (file: File): Promise<{ path: string }> => {
    const form = new FormData();
    form.append("file", file, file.name);
    let r: Response;
    try { r = await fetch("/api/upload", { method: "POST", body: form }); } catch { throw new ApiError(t("Plak isn’t responding"), 0); }
    const data = await r.json().catch(() => null) as { path: string; error?: string } | null;
    if (!r.ok || !data) throw new ApiError(data?.error ?? t("The file didn’t upload"), r.status);
    return data;
  },
  reveal: (file: string) => call<unknown>("POST", `/exports/${encodeURIComponent(file)}/reveal`),
  exportUrl: (file: string) => `/api/exports/${encodeURIComponent(file)}`,
  ask: (projectId: string) => call<{ ask: Ask | null }>("GET", `/ask?projectId=${encodeURIComponent(projectId)}`),
  answer: (id: string, choice: number) => call<unknown>("POST", `/ask/${encodeURIComponent(id)}`, { choice }),
  pieceUrl: (id: string, start: number, end: number) => `/api${p(id)}/piece?start=${start}&end=${end}`,
  screenClaim: (id: string, why?: string) => call<{ go: boolean }>("POST", `/ui/screen/${id}/claim`, { why }),
  screenAnswer: (id: string, lines: string[]) => call<unknown>("POST", `/ui/screen/${id}`, { lines }),
  agentSend: (projectId: string, text: string, model?: string, images: string[] = [], tags: Tag[] = [], effort?: string, web = true, helpers = true) => call<unknown>("POST", "/agent/message", { projectId, text, ...(model ? { model } : {}), ...(images.length ? { images } : {}), ...(tags.length ? { tags } : {}), ...(effort ? { effort } : {}), ...(web ? {} : { web }), ...(helpers ? {} : { helpers }) }),
  agentActive: () => call<{ projectId: string | null; label: string }[]>("GET", "/agent/active"),
  agentCancel: (projectId: string) => call<unknown>("POST", "/agent/cancel", { projectId }),
  agentWithdraw: (projectId: string, id: string) => call<{ message: Waiting | null }>("POST", "/agent/withdraw", { projectId, id }),
  agentReset: (projectId: string) => call<unknown>("POST", "/agent/reset", { projectId }),
  agentHistory: (projectId: string) => call<unknown>("GET", `/agent/history?projectId=${encodeURIComponent(projectId)}`),
};
export const previewUrl = (instrument: string, pitch = 60, phrase = false): string =>
  `/api/instruments/${encodeURIComponent(instrument)}/preview?pitch=${pitch}&phrase=${phrase ? 1 : 0}`;
/** Il risultato può elencare i file per nome o per percorso: qui serve il nome. */
export const exported = (r: Record<string, unknown> | null): string[] => {
  const raw = r?.files ?? (r?.file ? [r.file] : r?.path ? [r.path] : []);
  return (raw as unknown[]).map((f) => String(typeof f === "object" && f ? ((f as { name?: string; file?: string; path?: string }).name ?? (f as { file?: string }).file ?? (f as { path?: string }).path) : f).split("/").pop() as string);
};
