/** Conferma rapida: Claude fa sentire un tratto e chi ascolta sceglie. La scheda sta in chat/AskCard.tsx. */
import { create } from "zustand";
import { player } from "../audio/player.ts";
import { view } from "../timeline/view.ts";
import { api, ApiError, type Ask } from "./api.ts";
import { noteAnswer } from "./chat.ts";
import { ride, stopExcerpt } from "./excerpt.ts";
import { get, oops, set, toast } from "./store.ts";

export const useAsk = create<{ ask: Ask | null; on: boolean; heard: boolean }>()(() => ({ ask: null, on: false, heard: false }));

let closed = "";                       // l'ultima già risposta: un evento in ritardo non la riapre
let run = 0;                           // ogni ascolto ha il suo numero: quello vecchio non tocca il nuovo
let began = 0;                         // quando è partito il tratto di un altro brano
let leave: (() => void) | null = null; // smette di seguire il cursore e rimette il loop

export function put(ask: Ask | null): void {
  if ((ask?.id ?? null) === (useAsk.getState().ask?.id ?? null) || (ask && ask.id === closed)) return;
  hush();
  useAsk.setState({ ask, heard: false });
  if (!ask) return;
  set({ chatOpen: true });
  // Il browser concede l'audio solo dopo un gesto nella pagina, e una domanda ritrovata dopo un po' non parte da sola.
  if (navigator.userActivation?.hasBeenActive && Date.now() / 1000 - ask.time < 10) hear();
}
export async function loadAsk(projectId: string): Promise<void> {
  const r = await api.ask(projectId).catch(() => null);
  if (r && get().projectId === projectId) put(r.ask);
}

/** Ascolta il tratto, o smette. */
export function hear(): void {
  const { ask, on } = useAsk.getState();
  if (on || !ask) return hush();
  const mine = ++run, here = ask.projectId === get().project?.id;
  began = 0;
  useAsk.setState({ on: true });
  (here ? follow(ask, mine) : elsewhere(ask, mine)).catch((e) => { if (mine === run && !get().engineError) oops(e); })
    .finally(() => { if (mine === run) useAsk.setState({ on: false, heard: true }); });
}
function hush(): void {
  if (!useAsk.getState().on) return;
  run++;
  if (leave) { const f = leave; player.pause(); f(); } else player.stopAudition();
  useAsk.setState({ on: false, heard: true });
}
/** A che punto è il tratto, da 0 a 1. */
export function heardSoFar(): number {
  const { ask, on } = useAsk.getState();
  if (!ask || !on) return 0;
  const at = leave ? player.position - ask.start : began ? (performance.now() - began) / 1000 : 0;
  return Math.max(0, Math.min(1, at / (ask.end - ask.start)));
}

/** Nel brano aperto si sente dalla timeline, col cursore che passa: alla fine si ferma sul punto di cui si parla. */
async function follow(ask: Ask, mine: number): Promise<void> {
  player.stopAudition();
  stopExcerpt();
  await player.stretch(ask.start);
  if (mine !== run) { player.pause(); player.reloop(); return; }
  view.reveal(ask.start);
  await new Promise<void>((done) => { leave = ride(ask.start, ask.end, ask.point, () => { leave = null; player.reloop(); done(); }); });
}
/** Di un altro brano (per esempio il remix appena fatto) arriva il tratto già pronto. */
async function elsewhere(ask: Ask, mine: number): Promise<void> {
  if (player.playing) player.pause();
  await player.audition(api.pieceUrl(ask.projectId, ask.start, ask.end), () => { if (mine === run) began = performance.now(); });
}

export async function answer(i: number): Promise<void> {
  const { ask } = useAsk.getState(), choice = ask?.options[i];
  if (!ask || choice === undefined) return;
  closed = ask.id;
  put(null);
  try {
    await api.answer(ask.id, i);
    noteAnswer(`${ask.question} ${choice}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) { toast(e.message); return; }
    closed = "";
    useAsk.setState({ ask, on: false, heard: true });
    oops(e);
  }
}
