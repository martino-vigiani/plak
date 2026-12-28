/** Claude's arrow: it drifts along a soft curve, leans a little into the way it goes, and follows what it points at if the page moves. */
import { still } from "../ui/motion.ts";
import type { Box } from "./page.ts";
import "../styles/pointer.css";

const root = document.createElement("div");
root.className = "aim";
root.popover = "manual";
root.innerHTML = `<i class="aim-ring"></i><div class="aim-at"><svg class="aim-arrow" width="30" height="32" viewBox="0 0 30 32" aria-hidden="true"><path d="M4.2 6.6C3.5 4.6 5.4 2.7 7.4 3.5l17 6.7c2.3.9 2.2 4.2-.1 5l-6.300 2.100c-.7.2-1.200.8-1.500 1.500l-2.400 6.100c-.9 2.300-4.200 2.200-5-.1z"/></svg><i class="aim-tap"></i></div><span class="aim-note" role="status"></span>`;
const [ring, at, note] = root.children as unknown as [HTMLElement, HTMLElement, HTMLElement];
const arrow = at.querySelector("svg") as SVGElement, tap = at.querySelector(".aim-tap") as HTMLElement;

let x = 0, y = 0, lean = 0, raf = 0, last = 0, timer = 0, shown = false;
let goal: (() => Box | null) | null = null;
let trip: { x: number; y: number; began: number; ms: number; bend: number; done: () => void } | null = null;

/** How a hand moves: slow away, fast in the middle, slow to land. */
const hand = (k: number): number => k * k * k * (10 + k * (6 * k - 15));
const tip = (b: Box): [number, number] => [b.left + Math.min(b.width / 2, 160), b.top + b.height * (b.height > 60 ? 0.5 : 0.62)];

function frame(now: number): void {
  raf = 0;
  const dt = Math.max(1, Math.min(50, now - last)), box = goal?.() ?? null, was = x;
  last = now;
  root.toggleAttribute("data-lost", !box);
  if (box) {
    const [tx, ty] = tip(box);
    if (trip) {
      const k = Math.min(1, (now - trip.began) / trip.ms), e = hand(k), dx = tx - trip.x, dy = ty - trip.y, d = Math.hypot(dx, dy) || 1, arc = trip.bend * 4 * e * (1 - e);
      x = trip.x + dx * e - (dy / d) * arc;
      y = trip.y + dy * e + (dx / d) * arc;
      if (k === 1) { const { done } = trip; trip = null; done(); }
    } else { x = tx; y = ty; }
    lean += (Math.max(-14, Math.min(14, ((x - was) / dt) * 7)) - lean) * (1 - Math.exp(-dt / 70));
    if (still.matches) lean = 0;
    at.style.transform = `translate3d(${x}px, ${y}px, 0) rotate(${lean.toFixed(2)}deg)`;
    const pad = 4, w = note.offsetWidth, h = note.offsetHeight, left = x + 26 + w > innerWidth - 10, up = y + 30 + h > innerHeight - 10;
    note.style.transform = `translate3d(${left ? x - w - 6 : x + 24}px, ${up ? y - h - 8 : y + 24}px, 0)`;
    note.style.transformOrigin = `${left ? 100 : 0}% ${up ? 100 : 0}%`;
    Object.assign(ring.style, { transform: `translate3d(${box.left - pad}px, ${box.top - pad}px, 0)`, width: `${box.width + pad * 2}px`, height: `${box.height + pad * 2}px`, borderRadius: `${Math.min(box.radius + pad, (box.height + pad * 2) / 2)}px` });
  }
  if (shown || trip) raf = requestAnimationFrame(frame);
}

/** Above any window or menu opened in the meantime. */
export function lift(): void { if (root.matches(":popover-open")) root.hidePopover(); root.showPopover(); }

function appear(): void {
  clearTimeout(timer);
  if (!root.isConnected) document.body.append(root);
  lift();
  if (shown) return;
  // It leaves from Claude's bar: that is who is moving it.
  const from = document.querySelector(".dock")?.getBoundingClientRect();
  x = from ? from.left + 30 : innerWidth / 2;
  y = from ? from.top + 8 : innerHeight - 80;
  lean = 0;
  shown = true;
  at.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  void root.offsetWidth;
  root.dataset.on = "";
}

/** Goes there and says when it has arrived. A new trip starts from wherever it is. */
export function go(to: () => Box | null): Promise<void> {
  appear();
  hush();
  goal = to;
  const box = to();
  if (!box) return Promise.resolve();
  const [tx, ty] = tip(box), d = Math.hypot(tx - x, ty - y);
  trip?.done();
  return new Promise((r) => {
    const done = () => { root.dataset.there = ""; r(); };
    trip = { x, y, began: performance.now(), ms: still.matches || d < 2 ? 1 : Math.min(900, 240 + 125 * Math.log2(1 + d / 45)), bend: Math.min(70, d * 0.13) * (tx < x ? 1 : -1), done };
    last = performance.now();
    if (!raf) raf = requestAnimationFrame(frame);
  });
}
export function speak(text: string): void { note.textContent = text; if (text) root.dataset.say = ""; else delete root.dataset.say; }
const hush = (): void => { delete root.dataset.say; delete root.dataset.there; };
export function press(): Promise<void> {
  if (still.matches) return Promise.resolve();
  tap.animate([{ opacity: 0.55, transform: "scale(0.3)" }, { opacity: 0, transform: "scale(1.7)" }], { duration: 420, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
  arrow.animate([{ transform: "scale(1)" }, { transform: "scale(0.84)", offset: 0.35 }, { transform: "scale(1)" }], { duration: 240, easing: "ease-out" });
  return new Promise((r) => setTimeout(r, 90));
}
export const visible = (): boolean => shown;
/** Leaves after `ms`, unless it is needed again before. */
export function leave(ms: number, then: () => void = () => {}): void {
  clearTimeout(timer);
  timer = window.setTimeout(() => {
    hush();
    delete root.dataset.on;
    shown = false;
    trip?.done();
    trip = null;
    then();
    timer = window.setTimeout(() => { if (!shown && root.matches(":popover-open")) root.hidePopover(); goal = null; }, 260);
  }, ms);
}
