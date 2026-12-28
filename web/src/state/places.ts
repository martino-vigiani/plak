/** Ogni progetto si ritrova com'era lasciato: punto, ascolto, vista, pannello, e ciò che si stava scrivendo a Claude. */
import { create } from "zustand";
import { player } from "../audio/player.ts";
import { view } from "../timeline/view.ts";
import { useExcerpt } from "./excerpt.ts";
import { get, set, type Panel, type Selection, type Shot, type Range, type Tag } from "./store.ts";

export interface Place {
  /** Quando lo si è lasciato. */
  at: number; pos: number; playing: boolean;
  track: string | null; panel: Panel; selection: Selection | null; loop: Range | null; looping: boolean; chatOpen: boolean;
  /** La vista; `null`: tutto il brano. */
  sight: { t0: number; pps: number } | null;
  text: string; tags: Tag[]; shots: Shot[];
}
const KEEP = 8, KEY = "plak.places";
const stored = (): Record<string, Place> => { try { return JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Record<string, Place>; } catch { return {}; } };
/** I progetti aperti in questa scheda, tranne quello che si ha davanti. */
export const usePlaces = create<Record<string, Place>>()(stored);

/** Ciò che si sta scrivendo a Claude adesso: lo tiene aggiornato la riga in basso. */
export const writing: { text: string; tags: Tag[] } = { text: "", tags: [] };

function keep(id: string, p: Place): void {
  const all = Object.entries({ ...usePlaces.getState(), [id]: p }).sort((a, b) => b[1].at - a[1].at).slice(0, KEEP);
  usePlaces.setState(Object.fromEntries(all), true);
}
/** Da chiamare finché il progetto è ancora quello aperto. `words` no: ciò che si scrive viene con sé, da una variante all'altra. */
export function leave(words = true): void {
  const { projectId: id, project, track, panel, selection, loop, looping, chatOpen, shots } = get();
  if (!id || project?.id !== id) return;
  const tasting = !!useExcerpt.getState().now?.on;      // un assaggio non è un ascolto lasciato a metà
  keep(id, { at: Date.now(), pos: player.position, playing: player.playing && !tasting, track, panel, selection, loop, looping, chatOpen, sight: view.whole ? null : { t0: view.t0, pps: view.pps }, ...(words ? { text: writing.text, tags: writing.tags, shots } : { text: "", tags: [], shots: [] }) });
}
/** Finito altrove e già visto: resta fra quelli a portata. */
export function near(id: string): void {
  if (!usePlaces.getState()[id]) keep(id, { at: Date.now(), pos: 0, playing: false, track: null, panel: null, selection: null, loop: null, looping: false, chatOpen: false, sight: null, text: "", tags: [], shots: [] });
}
export function forget(id: string): void {
  const { [id]: gone, ...rest } = usePlaces.getState();
  if (gone) usePlaces.setState(rest, true);
}
/** Prima di aprirlo: la riga in basso nasce con il testo che aveva. */
export function draftOf(id: string | null): Place | undefined {
  const p = id ? usePlaces.getState()[id] : undefined;
  writing.text = p?.text ?? ""; writing.tags = p?.tags ?? [];
  set({ shots: p?.shots ?? [] });
  return p;
}
/** A progetto caricato. */
export function comeBack(p: Place | undefined): void {
  const now = get().project;
  if (!now) return;
  if (!p) return player.seek(0);
  const has = (t: string) => now.tracks.some((x) => x.id === t), track = p.track && has(p.track) ? p.track : null;
  const selection = p.selection && p.selection.end <= now.duration ? { ...p.selection, tracks: p.selection.tracks.filter(has) } : null;
  set((s) => ({ track, panel: (p.panel === "track" || p.panel === "instrument") && !track ? null : p.panel, selection, chatOpen: s.chatOpen || p.chatOpen }));
  if (p.loop && p.loop.end <= now.duration + 0.05) player.setLoop(p.loop, p.looping);
  if (p.sight) view.restore(p.sight.t0, p.sight.pps);
  player.seek(Math.min(p.pos, now.duration));
  if (p.playing) void player.play().catch(() => {});
}

// Ricaricando la pagina si resta dov'era, fermi: il browser non lascia partire l'audio da solo. Le immagini no, pesano.
addEventListener("pagehide", () => {
  leave();
  try { sessionStorage.setItem(KEY, JSON.stringify(Object.fromEntries(Object.entries(usePlaces.getState()).map(([id, p]) => [id, { ...p, playing: false, shots: [] }])))); } catch { /* senza spazio si riparte da capo */ }
});
