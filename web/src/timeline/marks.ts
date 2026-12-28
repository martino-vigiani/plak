/** I punti col puntatore: un clic porta lì il cursore, trascinando si spostano; i tratti si allungano dai capi. */
import { player } from "../audio/player.ts";
import { moveMark } from "../state/marks.ts";
import { get } from "../state/store.ts";
import type { Marker } from "../types.ts";
import { drag } from "./interact.ts";
import { RULER } from "./paint.ts";
import { view } from "./view.ts";

type Side = "start" | "end" | "all";
/** Il punto sotto al puntatore, se si è nella loro riga: a pari posto quello che comincia dopo. */
export function markAt(x: number, y: number): { mark: Marker; side: Side } | null {
  if (y < RULER.sections || y >= RULER.sections + RULER.marks) return null;
  // Fra pallini che si toccano vale il più vicino.
  let box: { id: string } | undefined, near = 5;
  for (const b of view.mark.boxes) { const d = Math.abs(x - b.x); if (d <= near) { near = d; box = b; } }
  box ??= view.mark.boxes.findLast((b) => x >= b.x && x <= b.to + 3);
  const mark = box && get().project?.markers.find((m) => m.id === box.id);
  if (!mark) return null;
  const a = view.x(mark.start), z = mark.end === null ? a : view.x(mark.end);
  return { mark, side: z - a < 28 ? "all" : Math.abs(x - z) < 6 ? "end" : x - a < 6 ? "start" : "all" };
}
export interface Line { mark: Marker; at: number }
/** Il punto di cui si tocca la linea, sulle tracce, e dove porta: di un tratto rispondono i due capi. */
export function lineAt(x: number): Line | null {
  let best: Line | null = null, near = 4;
  for (const mark of get().project?.markers ?? []) for (const at of mark.end === null ? [mark.start] : [mark.start, mark.end]) { const d = Math.abs(x - view.x(at)); if (d < near) { near = d; best = { mark, at }; } }
  return best;
}
/** Le linee seguono i pallini, anche mentre se ne trascina uno. */
export function placeLines(box: HTMLElement): void {
  const { over, moved } = view.mark, marks = get().project?.markers ?? [];
  for (const el of box.children as HTMLCollectionOf<HTMLElement>) {
    const m = marks.find((k) => k.id === el.dataset.id), at = m && (moved?.id === m.id ? moved : m), t = el.dataset.end ? at?.end : at?.start, x = t == null ? -9 : Math.round(view.x(t) * view.dpr) / view.dpr;
    el.style.visibility = x < 0 || x > view.width ? "hidden" : "visible";
    el.style.transform = `translate3d(${x}px,0,0)`;
    el.toggleAttribute("data-on", !!m && (over === m.id || moved?.id === m.id));
  }
}
/** `ring`: ci si è arrivati con la tastiera, e il fuoco si deve vedere. */
export const hoverMark = (id: string | null, ring = false): void => {
  if (view.mark.over === id && view.mark.ring === ring) return;
  view.mark.over = id; view.mark.ring = ring;
  view.redraw(view.inkRuler); view.redraw(view.inkLines);
};

export function pressMark(e: PointerEvent, el: HTMLElement, x: number, y: number): boolean {
  const hit = markAt(x, y);
  if (!hit) return false;
  const { mark: m, side } = hit, left = el.getBoundingClientRect().left, from = view.time(x), max = get().project?.duration ?? 0;
  const stop = () => { view.steering = false; view.mark.moved = null; view.touch(); };
  drag(e, el, {
    move(p) {
      view.steering = true;      // «Segui» aspetta, come quando si trascina il cursore
      const by = view.time(p.clientX - left) - from, long = m.end === null ? 0 : m.end - m.start;
      let start = m.start, end = m.end;
      if (side === "start") start = Math.max(0, Math.min((m.end as number) - 0.05, m.start + by));
      else if (side === "end") end = Math.min(max, Math.max(m.start + 0.05, (m.end as number) + by));
      else { start = Math.max(0, Math.min(max - long, m.start + by)); if (end !== null) end = start + long; }
      view.mark.moved = { id: m.id, start, end };
      view.redraw(view.inkRuler); view.redraw(view.inkLines);
    },
    end(moved) {
      const to = view.mark.moved;
      if (moved && to) moveMark(m, to.start, to.end); else { player.seek(m.start); view.wake(); }
      stop();
    },
    cancel: stop,
  });
  return true;
}
