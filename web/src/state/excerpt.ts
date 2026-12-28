/** Un pezzo da far sentire: suona da un punto a un altro, anche con alcune tracce soltanto, e poi tutto torna com'era. Il progetto non cambia. */
import { create } from "zustand";
import { player } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { clock } from "../model/format.ts";
import type { Link } from "../model/links.ts";
import type { Project } from "../types.ts";
import { view } from "../timeline/view.ts";
import { hear, useAsk } from "./ask.ts";
import { audible, get, oops, set, toast, useStore } from "./store.ts";
import { openProject } from "./sync.ts";

/** `on`: sta suonando. Finito, il tratto resta segnato finché non si fa altro. `only`: le tracce che si sentono, se non tutte. */
export interface Excerpt { key: string; start: number; end: number; only: string[] | null; on: boolean }
export const useExcerpt = create<{ now: Excerpt | null }>()(() => ({ now: null }));
const show = (now: Excerpt | null): void => { useExcerpt.setState({ now }); view.touch(); };

/** Segue il cursore fino a `end` e lo lascia su `rest`. Restituisce come smettere; `over` arriva una volta sola, comunque finisca. */
export function ride(start: number, end: number, rest: number, over: () => void): () => void {
  let last = start, seen = performance.now(), going = true;
  const look = () => {
    const pos = player.position, now = performance.now();
    // Chi mette in pausa o si sposta altrove comanda: da lì non lo si ferma più.
    if (!player.playing || Math.abs(pos - last) > (now - seen) / 1000 + 0.5) return stop();
    last = pos; seen = now;
    if (pos < end) return;
    player.pause();
    player.seek(rest);
    view.wake();
    stop();
  };
  // L'orologio serve a finestra nascosta, dove non si disegna.
  const off = view.tick(look), timer = setInterval(look, 200);
  const stop = () => { if (!going) return; going = false; off(); clearInterval(timer); over(); };
  return stop;
}

let leave: (() => void) | null = null, run = 0;
export function stopExcerpt(): void { run++; if (leave) { player.pause(); leave(); } }

async function listen(e: Omit<Excerpt, "on">): Promise<void> {
  if (useAsk.getState().on) hear();     // il tratto di una domanda: se ne ascolta uno per volta
  stopExcerpt();
  const mine = run;
  view.reveal(e.start);
  show({ ...e, on: true });
  player.only(e.only);
  try {
    await player.stretch(e.start);
    if (mine !== run) return;
    leave = ride(e.start, e.end, e.start, () => { leave = null; player.only(null); player.reloop(); if (useExcerpt.getState().now?.key === e.key) show({ ...e, on: false }); });
  } catch (x) { player.only(null); show(null); if (!get().engineError) oops(x); }
}

// Il segno di un tratto già sentito se ne va appena si fa altro.
useStore.subscribe((s, p) => {
  const { now } = useExcerpt.getState();
  if (!now) return;
  if (s.projectId !== p.projectId) { stopExcerpt(); show(null); } else if (!now.on && ((s.playing && !p.playing) || s.selection !== p.selection || s.clips !== p.clips || s.track !== p.track)) show(null);
});

const same = (s: string): string => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
const find = (p: Project, names: string[]): string[] => names.flatMap((n) => p.tracks.filter((x) => x.id === n || same(x.name) === same(n)).map((x) => x.id));
/** Le tracce che si sentono: `null` tutte, elenco vuoto se quelle indicate non ci sono più. */
export function heardIn(p: Project, l: Link): string[] | null {
  if (l.solo) return find(p, l.solo);
  if (!l.without) return null;
  const out = new Set(find(p, l.without));
  return p.tracks.filter((x) => !out.has(x.id) && audible(p, x.id)).map((x) => x.id);
}

/** Quanto si ascolta di un punto, se si sentono solo alcune tracce e non è detto fin dove. */
const TASTE = 15;
/** Un clic su un rimando. `where`: il progetto di cui si parlava, che può essere un'altra versione di questo. */
export async function goTo(l: Link, key: string, where?: string): Promise<void> {
  const { now } = useExcerpt.getState();
  if (now?.on && now.key === key) return stopExcerpt();
  const to = l.project ?? where, from = get().project;
  if (to && to !== get().projectId) {
    if (!get().projects?.some((p) => p.id === to)) { toast(t("The project it mentions is gone")); return; }
    void openProject(to);
    for (let i = 0; i < 160 && get().project?.id !== to; i++) { if (get().projectError) return; await new Promise((r) => setTimeout(r, 50)); }
    if (get().project?.id !== to) return;
    if (from) toast(t("This is about “{name}”", { name: get().project?.name ?? "" }), { ms: 9000, action: { label: t("Back to where I was"), run: () => void openProject(from.id) } });
  }
  const p = get().project;
  if (!p) return;
  if (l.track) {
    if (!p.tracks.some((x) => x.id === l.track)) { toast(t("That track is gone")); return; }
    set({ track: l.track, clips: [], selection: null, panel: "track" });
    document.querySelector(`[data-track="${CSS.escape(l.track)}"]`)?.scrollIntoView({ block: "nearest" });
  }
  if (l.start === undefined) return;
  if (l.start >= p.duration) { toast(t("This song ends at {time}: that point is gone", { time: clock(p.duration) })); return; }
  const only = heardIn(p, l);
  if (only && !only.length) { toast(t("The tracks it mentions are gone")); return; }
  if (l.end !== undefined || only) return listen({ key, start: l.start, end: Math.min(p.duration, l.end ?? l.start + TASTE), only });
  stopExcerpt();
  show(null);
  const { loop, looping } = get();
  if (looping && loop && (l.start < loop.start || l.start >= loop.end)) player.setLoop(loop, false);
  player.seek(l.start);
  view.reveal(l.start);
  await player.play(l.start).catch(() => {});
}
