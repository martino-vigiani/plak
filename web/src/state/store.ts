import { create } from "zustand";
import type { InstrumentInfo, Job, Project, ProjectSummary, SavedTrack } from "../types.ts";

export type Panel = "track" | "master" | "add" | "instrument" | "history" | null;
export interface Range { start: number; end: number }
export interface Selection extends Range { tracks: string[] }
export interface Toast { id: number; text: string; tone?: "error"; action?: { label: string; run: () => void }; /** parla dell'ultima modifica: sparisce appena ne arriva un'altra */ edit?: boolean; ms: number }
export interface ChatStep { id: string; name: string; label: string; state: "run" | "done" | "error"; /** L'id del progetto che è nato qui. */ made?: string; /** Who is working, if the step is a helper's; `inside` its own steps, `said` what it answered, `took` seconds. */ helper?: string; inside?: ChatStep[]; said?: string; took?: number }
export type ChatPart = { kind: "text"; text: string; tags?: Tag[] } | { kind: "image"; url: string } | { kind: "step"; step: ChatStep };
/** Ciò che si è indicato con «@» in un messaggio. Di una parte del brano l'id sono i secondi: «12.5-30». */
export interface Tag { kind: "traccia" | "punto" | "progetto" | "salvato" | "attrezzo" | "helper"; id: string; name: string } // it
export interface ChatMessage { id: string; role: "user" | "claude"; parts: ChatPart[]; error?: string; cancelled?: boolean; /** Quanto ci ha messo, in secondi. */ took?: number; /** Il progetto di cui parla: tra le varianti dello stesso brano la conversazione è una. */ where?: string }
/** Scritto mentre Claude lavora: aspetta che lo legga, e fino ad allora si può cambiare. */
export interface Waiting { id: string; text: string; tags: Tag[]; images: string[] }
/** Un'immagine pronta da mandare a Claude. */
export interface Shot { id: string; name: string; url: string; data: string }
/** Che cosa succede in un progetto, anche se non è quello aperto. `to`: dove porta, se Claude ne ha creato un altro. */
export interface Work { state: "run" | "done" | "error"; text: string; claude: boolean; to?: string }
export type Theme = "auto" | "light" | "dark";

export interface State {
  conn: "connecting" | "online" | "offline";
  capabilities: Record<string, boolean>;
  projectId: string | null;
  /** cambia aprendo un altro brano, non passando a una sua variante: lo studio resta montato */
  family: string | null;
  projects: ProjectSummary[] | null;
  saved: SavedTrack[] | null;
  /** senza un progetto aperto: la pagina iniziale o «My Projects» */
  place: "home" | "projects";
  project: Project | null;
  projectError: string | null;
  jobs: Record<string, Job>;
  work: Record<string, Work>;
  instruments: InstrumentInfo[] | null;

  track: string | null;
  clips: string[];
  selection: Selection | null;
  loop: Range | null;
  looping: boolean;
  panel: Panel;
  roll: { trackId: string; clipId: string } | null;

  playing: boolean;
  buffering: boolean;
  /** perché non si sente niente, se il motore audio non è partito */
  engineError: string | null;
  follow: boolean;
  snap: boolean;

  chat: ChatMessage[];
  chatBusy: boolean;
  waiting: Waiting[];
  /** La conversazione aperta: una per brano, la stessa in tutte le sue varianti. */
  room: string | null;
  chatOpen: boolean;
  shots: Shot[];
  /** l'immagine aperta a tutta finestra */
  look: string | null;
  model: string;
  effort: string;
  /** Claude può cercare online. Spento, lo strumento non gli viene dato. */
  web: boolean;
  /** Claude may call its helpers on its own; off, only when asked. */
  helpers: boolean;
  /** Claude may move its arrow on this page. */
  pointer: boolean;
  /** quando Claude ha cambiato il progetto l'ultima volta */
  aiAt: number;
  /** Cresce quando le quote di Claude sono cambiate. */
  quotaAt: number;

  dialog: "commands" | "shortcuts" | "attrezzi" | "ideas" | "helpers" | "space" | "models" | "export" | "sheet" | "look" | null; // it
  /** The tool to open in the Tools window, chosen from the search. */
  tool: string | null;
  /** la traccia di cui si vede lo spartito, o il lavoro che ne sta ricavando le note */
  sheet: string | null;
  theme: Theme;
  dark: boolean;
  toasts: Toast[];
  touched: Record<string, number>;
  arrived: Record<string, number>;
}

const saved = <T extends string>(k: string, d: T): T => (localStorage.getItem(`plak.${k}`) as T | null) ?? d;

export const useStore = create<State>()(() => ({
  conn: "connecting", capabilities: {}, projectId: null, family: null, projects: null, saved: null, place: "home", project: null, projectError: null, jobs: {}, work: {}, instruments: null,
  track: null, clips: [], selection: null, loop: null, looping: false, panel: null, roll: null,
  playing: false, buffering: false, engineError: null, follow: saved("follow", "1") === "1", snap: saved("snap", "1") === "1",
  chat: [], chatBusy: false, waiting: [], chatOpen: false, room: null, shots: [], look: null, model: saved("model", ""), effort: saved("effort", "medium"), web: saved<string>("web", "1") !== "0", helpers: saved<string>("helpers", "1") !== "0", pointer: saved<string>("pointer", "1") !== "0", aiAt: 0, quotaAt: 0,
  dialog: null, tool: null, sheet: null, theme: saved<Theme>("theme", "auto"), dark: false, toasts: [], touched: {}, arrived: {},
}));

export const get = useStore.getState;
export const set = useStore.setState;
export const remember = (k: string, v: string): void => localStorage.setItem(`plak.${k}`, v);

/** Valori in corso di trascinamento: si vedono e si sentono subito, si salvano al rilascio. */
export const useDraft = create<Record<string, number | string | undefined>>()(() => ({}));
export const draft = (key: string, value: number | string | undefined): void => useDraft.setState({ [key]: value });

let toastId = 0;
export function toast(text: string, o: { tone?: "error"; action?: Toast["action"]; edit?: boolean; ms?: number } = {}): void {
  const t: Toast = { id: ++toastId, text, ms: o.ms ?? (o.tone ? 7000 : 4500), ...o };
  // Un solo avviso «Annulla» alla volta: quello vecchio parlerebbe di un'altra modifica.
  set((s) => ({ toasts: [...s.toasts.filter((x) => !(x.action && t.action) && x.text !== t.text).slice(-2), t] }));
}
export const dropEditToasts = (): void => { if (get().toasts.some((t) => t.edit)) set((s) => ({ toasts: s.toasts.filter((t) => !t.edit) })); };
export const dropToast = (id: number): void => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
export const oops = (e: unknown): void => toast(e instanceof Error ? e.message : String(e), { tone: "error" });

export const trackById = (p: Project | null, id: string | null) => p?.tracks.find((t) => t.id === id) ?? null;
/** Una traccia si sente se non è muta e, quando ce n'è una in solo, se lo è anche lei. */
export const audible = (p: Project, id: string): boolean => {
  const t = p.tracks.find((x) => x.id === id);
  return !!t && !t.mute && (t.solo || !p.tracks.some((x) => x.solo));
};

// Solo in sviluppo: lo stato si può leggere dalle prove automatiche.
if (import.meta.env.DEV) (window as unknown as { plak: unknown }).plak = { get, set };
/** From the next message Claude calls its helpers on its own, or only when asked. */
export const switchHelpers = (on: boolean): void => { remember("helpers", on ? "1" : "0"); set({ helpers: on }); };
/** Claude's arrow on this page: it takes effect at once, even halfway through. */
export const switchPointer = (on: boolean): void => { remember("pointer", on ? "1" : "0"); set({ pointer: on }); };
/** Accende o spegne la rete per Claude, dal prossimo messaggio. */
export const switchWeb = (on: boolean): void => { remember("web", on ? "1" : "0"); set({ web: on }); };
