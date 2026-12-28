/** Il movimento condiviso. Tutto si inverte a metà, niente si muove per un tasto, niente si muove con «riduci movimento». */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { flushSync } from "react-dom";

export const EASE = "cubic-bezier(0.22, 1, 0.36, 1)", DRAWER = "cubic-bezier(0.32, 0.72, 0, 1)";
export const still = matchMedia("(prefers-reduced-motion: reduce)");

// Ciò che segue un tasto risponde e basta: `data-by="key"` lo dice al CSS, `byKey()` al codice.
let typed = -1e9, quiet = -1e9, timer = 0;
const JUST = 350;
addEventListener("keydown", () => {
  typed = performance.now();
  document.documentElement.dataset.by = "key";
  clearTimeout(timer);
  timer = window.setTimeout(() => { delete document.documentElement.dataset.by; }, JUST);
}, true);
addEventListener("pointerdown", () => { typed = -1e9; clearTimeout(timer); delete document.documentElement.dataset.by; }, true);
export const byKey = (): boolean => performance.now() - typed < JUST;
/** Chi ha già messo le righe al loro posto a mano (il riordino) lo dice prima di cambiare l'ordine. */
export const settled = (): void => { quiet = performance.now(); };

/** Vero per il primo momento di una vista: le sue parti entrano una volta, poi non più. */
export function useFresh(ms = 800): boolean {
  const [fresh, setFresh] = useState(() => !byKey());
  useEffect(() => { const t = setTimeout(() => setFresh(false), ms); return () => clearTimeout(t); }, [ms]);
  return fresh;
}

type Spot = { el: HTMLElement; top: number; left: number; w: number; h: number };
const shift = (el: HTMLElement): [number, number] => { const [x, y] = getComputedStyle(el).translate.split(" ").map(Number.parseFloat); return [x || 0, y || 0]; };
/**
 * Un elenco che cambia: chi resta scivola al posto nuovo, chi arriva compare, chi se ne va sfuma dove stava senza tenere il posto.
 * I figli diretti si riconoscono da `data-flow`; `signal` dice quando è cambiato l'elenco (e non, per esempio, la finestra).
 */
export function useFlow(ref: RefObject<HTMLElement | null>, signal: string): void {
  const was = useRef<{ box: HTMLElement; signal: string; at: Map<string, Spot> } | null>(null);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) { was.current = null; return; }
    const at = new Map<string, Spot>();
    for (const el of box.children as HTMLCollectionOf<HTMLElement>)
      if (el.dataset.flow) at.set(el.dataset.flow, { el, top: el.offsetTop, left: el.offsetLeft, w: el.offsetWidth, h: el.offsetHeight });
    const old = was.current;
    was.current = { box, signal, at };
    if (!old || old.box !== box || old.signal === signal || still.matches || byKey() || performance.now() - quiet < 80) return;
    let n = 0;
    for (const [k, s] of at) {
      const o = old.at.get(k);
      if (!o) { s.el.animate([{ opacity: 0, translate: "0 8px" }, { opacity: 1, translate: "0 0" }], { duration: 260, delay: Math.min(n++, 5) * 35, easing: EASE, fill: "backwards" }); continue; }
      const [x, y] = shift(s.el), across = o.left - s.left, by = o.top - s.top;
      if (Math.abs(by) < 1 && Math.abs(across) < 1) continue;
      for (const a of s.el.getAnimations()) if (a.id === "flow") a.cancel();
      s.el.animate([{ translate: `${across + x}px ${by + y}px` }, { translate: "0 0" }], { id: "flow", duration: 280, easing: EASE });
    }
    for (const [k, o] of old.at) {
      if (at.has(k) || o.el.isConnected) continue;
      // L'elemento vero, già tolto da React: conserva anche ciò che c'è disegnato nei canvas.
      const g = o.el;
      for (const name of ["data-flow", "data-track", "id"]) g.removeAttribute(name);
      g.inert = true;
      g.setAttribute("aria-hidden", "true");
      Object.assign(g.style, { position: "absolute", top: `${o.top}px`, left: `${o.left}px`, width: `${o.w}px`, height: `${o.h}px`, margin: "0", pointerEvents: "none" });
      box.prepend(g);
      g.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, easing: "ease", fill: "forwards" }).finished.catch(() => {}).finally(() => g.remove());
    }
  });
}

/** Un valore cambiato da altri (Claude, «Annulla», un doppio clic) arriva scivolando; quello sotto al dito no. */
export function useGlide(value: number, held: number | undefined): number {
  const [at, setAt] = useState(value), r = useRef({ at: value, goal: value, raf: 0 });
  if (held !== undefined) { cancelAnimationFrame(r.current.raf); r.current.at = held; }
  useLayoutEffect(() => {
    const s = r.current;
    if (value === s.goal && s.at === value) { setAt(value); return; }
    if (held !== undefined) { s.goal = value; return; }
    if (value === s.goal && s.raf) return;
    cancelAnimationFrame(s.raf);
    s.goal = value;
    const from = s.at, by = value - from;
    if (Math.abs(by) < 0.004 || still.matches || byKey()) { s.raf = 0; s.at = value; setAt(value); return; }
    const began = performance.now();
    const step = (now: number) => {
      const k = Math.max(0, Math.min(1, (now - began) / 280));
      s.at = k === 1 ? value : from + by * (1 - (1 - k) ** 4);
      s.raf = k < 1 ? requestAnimationFrame(step) : 0;
      setAt(s.at);
    };
    s.raf = requestAnimationFrame(step);
  }, [value, held]);
  useEffect(() => { const s = r.current; return () => cancelAnimationFrame(s.raf); }, []);
  return held ?? at;
}

/** Tutta la pagina passa da un aspetto all'altro in dissolvenza. */
export function crossfade(change: () => void): void {
  if (!document.startViewTransition || still.matches || byKey()) return change();
  document.startViewTransition(() => flushSync(change));
}
