/** Mattoni dell'interfaccia: cursore, pulsante a icona, menu, suggerimenti, avvisi. */
import type { LucideIcon } from "lucide-react";
import { ExternalLink, Trash2, X } from "lucide-react";
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref, type KeyboardEvent } from "react";
import { create } from "zustand";
import { t } from "../i18n.ts";
import { draft, dropToast, useDraft, useStore, type Toast } from "../state/store.ts";
import { useStay } from "./hooks.ts";
import { byKey, useGlide } from "./motion.ts";

export const cx = (...c: (string | false | null | undefined)[]): string => c.filter(Boolean).join(" ");

/** A translated sentence with elements inside: each `{name}` becomes its part, wherever the language puts it. */
export const rich = (text: string, parts: Record<string, ReactNode>): ReactNode[] =>
  text.split(/\{(\w+)\}/).map((s, i) => (i % 2 ? <Fragment key={i}>{parts[s]}</Fragment> : s));

export function Icon(p: { icon: LucideIcon; size?: number }) {
  const I = p.icon;
  return <I size={p.size ?? 18} strokeWidth={1.6} aria-hidden />;
}

/** What deletes or leaves Plak is pressed by the user: Claude's arrow (pointer/page.ts) can only point at it. */
export const yours = (icon?: LucideIcon, keys?: string): "" | undefined => (icon === Trash2 || icon === ExternalLink || keys === "⌫" ? "" : undefined);

/** Due segni nello stesso posto: uno cede all'altro. */
export function Glyphs({ on, a, b }: { on: boolean; a: ReactNode; b: ReactNode }) {
  return <span className="glyphs" data-on={on ? "" : undefined}><span>{a}</span><span>{b}</span></span>;
}

/** `other` è il segno dello stato premuto, quando è diverso da quello a riposo. */
export function IconButton(p: {
  other?: LucideIcon; icon: LucideIcon; label: string; onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void; pressed?: boolean; keys?: string; small?: boolean; quiet?: boolean;
  disabled?: boolean; size?: number; className?: string; style?: CSSProperties; menu?: boolean; own?: boolean; ref?: Ref<HTMLButtonElement>;
}) {
  const size = p.size ?? (p.small ? 16 : 18);
  return (
    <button ref={p.ref} type="button" className={cx("ico", p.small && "s", p.quiet && "quiet", p.className)} aria-label={p.label} aria-pressed={p.pressed}
      aria-haspopup={p.menu ? "menu" : undefined} disabled={p.disabled} style={p.style} data-tip={p.label} data-keys={p.keys} data-yours={p.own ? "" : yours(p.icon)} onClick={p.onClick}>
      {p.other ? <Glyphs on={!!p.pressed} a={<Icon icon={p.icon} size={size} />} b={<Icon icon={p.other} size={size} />} /> : <Icon icon={p.icon} size={size} />}
    </button>
  );
}

/** Ciò che si apre in altezza dentro a un pannello. Il contenuto c'è solo da aperto, e finché si sta chiudendo. */
export function Unfold({ open, children }: { open: boolean; children: ReactNode }) {
  const stay = useStay(open, 240);
  return <div className={cx("unfold", open && "open")} inert={!open}><div>{stay && children}</div></div>;
}

/** Una scelta tra poche: il fondo chiaro scorre sotto a quella presa. */
export function Seg({ children, className, ...rest }: { children: ReactNode; className?: string; role?: string; "aria-label"?: string }) {
  const box = useRef<HTMLDivElement>(null), thumb = useRef<HTMLElement>(null), seen = useRef(false);
  const place = (glide: boolean) => {
    const i = thumb.current, on = box.current?.querySelector<HTMLElement>(":scope > label:has(:checked), :scope > [aria-pressed=\"true\"]");
    if (!i) return;
    if (!on?.offsetWidth) { i.style.opacity = "0"; seen.current = false; return; }
    if (!glide) i.style.transition = "none";
    Object.assign(i.style, { opacity: "1", width: `${on.offsetWidth}px`, height: `${on.offsetHeight}px`, transform: `translate(${on.offsetLeft}px, ${on.offsetTop}px)` });
    if (!glide) { void i.offsetWidth; i.style.transition = ""; }
    seen.current = true;
  };
  useLayoutEffect(() => place(seen.current && !byKey()));
  useEffect(() => { const ro = new ResizeObserver(() => place(false)); if (box.current) ro.observe(box.current); return () => ro.disconnect(); }, []);
  return <div {...rest} ref={box} className={cx("seg", className)}><i className="thumb" ref={thumb} aria-hidden />{children}</div>;
}

/**
 * Cursore vero (input range). `onLive` mentre si trascina, `onCommit` al rilascio o a ogni passo da tastiera.
 * `id` lo lega ai valori in corso, così lo stesso volume si muove insieme nella traccia e nel pannello.
 */
export function Slider(p: {
  id: string; label: string; value: number; min: number; max: number; step?: number; reset?: number; color?: string; centered?: boolean;
  text: (v: number) => string; onLive: (v: number) => void; onCommit: (v: number) => void; levelRef?: Ref<HTMLElement>; mark?: number; disabled?: boolean;
}) {
  const live = useDraft((s) => s[p.id]) as number | undefined;
  const ref = useRef<HTMLInputElement>(null);
  const v = useGlide(p.value, live);
  const f = (x: number) => (x - p.min) / (p.max - p.min);
  const cb = useRef(p);
  cb.current = p;
  const typed = useRef<{ x: number; timer: number } | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // React usa «input» per onChange: il rilascio è l'evento nativo «change».
    const done = () => {
      const x = Number(el.value);
      cb.current.onCommit(x);
      draft(cb.current.id, undefined);
    };
    // Tornati al punto di partenza il browser non manda «change»: il valore provvisorio va tolto lo stesso, sennò il cursore non segue più nulla.
    const left = () => setTimeout(() => {
      const c = cb.current;
      if (useDraft.getState()[c.id] === undefined || typed.current) return;
      draft(c.id, undefined);
      c.onLive(c.value);
    });
    const down = () => { for (const e of ["pointerup", "pointercancel"]) addEventListener(e, left, { once: true }); };
    el.addEventListener("change", done);
    el.addEventListener("pointerdown", down);
    return () => { el.removeEventListener("change", done); el.removeEventListener("pointerdown", down); for (const e of ["pointerup", "pointercancel"]) removeEventListener(e, left); };
  }, []);
  // Da tastiera: passi che si sentono, senza la tacca, e un solo salvataggio quando ci si ferma.
  const flush = () => { const k = typed.current; if (!k) return; clearTimeout(k.timer); typed.current = null; cb.current.onCommit(k.x); draft(cb.current.id, undefined); };
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 5, PageDown: -5 }[e.key], end = e.key === "Home" ? p.min : e.key === "End" ? p.max : null;
    if ((by === undefined && end === null) || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault();
    const one = (p.max - p.min) / 50, from = typed.current?.x ?? v;
    let x = end ?? Math.max(p.min, Math.min(p.max, from + (by as number) * one * (e.shiftKey ? 0.2 : 1)));
    if (p.reset !== undefined && Math.abs(x - p.reset) < one * 0.08) x = p.reset;
    draft(p.id, x); p.onLive(x);
    if (typed.current) clearTimeout(typed.current.timer);
    typed.current = { x, timer: window.setTimeout(flush, 500) };
  };
  const at = f(v), zero = p.centered ? f(p.reset ?? 0) : 0;
  const fill = p.centered ? `translateX(${Math.min(at, zero) * 100}%) scaleX(${Math.abs(at - zero)})` : `scaleX(${at})`;
  return (
    <div className={cx("slide", p.levelRef !== undefined && "metered")} style={p.color ? { "--tint": p.color } as CSSProperties : undefined}>
      <div className="rail">
        <div className="fill" style={{ transform: fill }} />
        {p.levelRef !== undefined && <i className="level" ref={p.levelRef as Ref<HTMLElement>} />}
      </div>
      {p.mark !== undefined && <i className="mark" style={{ left: `${f(p.mark) * 100}%` }} />}
      <input ref={ref} type="range" min={p.min} max={p.max} step={p.step ?? 0.001} value={v} aria-label={p.label} aria-valuetext={p.text(v)} disabled={p.disabled} onKeyDown={key} onBlur={flush}
        onChange={(e) => {
          let x = Number(e.target.value);
          // Una tacca leggera sul valore di partenza.
          if (p.reset !== undefined && Math.abs(f(x) - f(p.reset)) < 0.012) x = p.reset;
          draft(p.id, x);
          p.onLive(x);
        }}
        onDoubleClick={() => { if (p.reset !== undefined) { p.onLive(p.reset); p.onCommit(p.reset); draft(p.id, undefined); } }} />
    </div>
  );
}

// --- menu ---------------------------------------------------------------------------
export interface MenuItem { label: string; hint?: string; icon?: LucideIcon; keys?: string; run: () => void; disabled?: boolean; checked?: boolean; depth?: number }
export type MenuEntry = MenuItem | "-" | { title: string };
interface MenuState { items: MenuEntry[]; own?: boolean; x: number; y: number; label: string; right?: boolean; up?: number; keys?: boolean }
const useMenu = create<{ m: MenuState | null }>()(() => ({ m: null }));
export const closeMenu = (): void => useMenu.setState({ m: null });
export function openMenu(at: { x: number; y: number } | HTMLElement, label: string, items: MenuEntry[]): void {
  if (at instanceof HTMLElement) {
    const r = at.getBoundingClientRect(), right = r.left > innerWidth / 2;
    useMenu.setState({ m: { items, label, x: right ? r.right : r.left, y: r.bottom + 6, right, own: !!at.closest(".dock"), up: r.top - 6, keys: at.matches(":focus-visible") } });
  } else useMenu.setState({ m: { items, label, x: at.x, y: at.y } });
}

/** Con un menu o un riquadro aperto, il clic fuori lo chiude e non fa altro: non si preme per sbaglio ciò che sta sotto, e chi l'ha aperto lo richiude. */
let spent = false;
addEventListener("pointerdown", (e) => {
  spent = false;
  if (e.button !== 0 || e.ctrlKey) return;      // il tasto destro altrove apre il suo menu
  const open = document.querySelector<HTMLElement>('[popover="auto"]:popover-open');
  if (!open || open.contains(e.target as Node)) return;
  spent = true;
  e.preventDefault(); e.stopPropagation();
  open.hidePopover();
}, true);
// Al tocco i cursori del volume si muovono da qui, non dal puntatore.
addEventListener("touchstart", (e) => { if (spent) { e.preventDefault(); e.stopPropagation(); } }, { capture: true, passive: false });
addEventListener("click", (e) => { if (spent && e.detail > 0) { e.preventDefault(); e.stopPropagation(); } spent = false; }, true);

export function MenuHost() {
  const m = useMenu((s) => s.m);
  const [shown, setShown] = useState<MenuState | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const back = useRef<HTMLElement | null>(null);
  if (m && m !== shown) setShown(m);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!m) { if (el.matches(":popover-open")) el.hidePopover(); return; }
    back.current = document.activeElement as HTMLElement | null;
    if (el.matches(":popover-open")) el.hidePopover();
    el.style.left = "0px"; el.style.top = "0px";
    el.classList.toggle("instant", !!m.keys);
    el.showPopover();
    const w = el.offsetWidth, h = el.offsetHeight;
    const x = Math.max(8, Math.min(innerWidth - w - 8, m.right ? m.x - w : m.x));
    const below = m.y + h <= innerHeight - 8;
    const y = below ? m.y : Math.max(8, (m.up ?? m.y) - h);
    el.style.left = `${x}px`; el.style.top = `${y}px`;
    el.style.transformOrigin = `${m.right ? "100%" : "0"} ${below ? "0" : "100%"}`;
    // Con la tastiera si parte dalla prima voce; col puntatore niente è già scelto.
    (m.keys ? el.querySelector<HTMLButtonElement>("button:not(:disabled)") : el)?.focus({ preventScroll: true });
  }, [m]);
  const keys = (e: React.KeyboardEvent) => {
    const list = [...(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])], i = list.indexOf(document.activeElement as HTMLButtonElement);
    const go = { ArrowDown: i + 1, ArrowUp: i < 0 ? -1 : i - 1, Home: 0, End: -1 }[e.key];
    if (go !== undefined) { e.preventDefault(); list.at(go % list.length)?.focus(); return; }
    if (e.key === "Tab") { e.preventDefault(); closeMenu(); return; }
    if (e.key.length === 1 && /\p{L}/u.test(e.key)) list.find((b, k) => k > i && b.textContent?.toLowerCase().startsWith(e.key.toLowerCase()))?.focus();
    e.stopPropagation();
  };
  return (
    <div ref={ref} popover="auto" tabIndex={-1} className="menu" role="menu" data-yours={shown?.own ? "" : undefined} aria-label={shown?.label} onKeyDown={keys}
      onToggle={(e) => { if (e.newState === "closed") { if (useMenu.getState().m === shown) closeMenu(); if (document.activeElement === document.body) back.current?.focus({ preventScroll: true }); } }}
      onContextMenu={(e) => e.preventDefault()}>
      {shown?.items.map((it, i) => it === "-" ? <hr key={i} /> : "title" in it ? <div key={i} className="title">{it.title}</div> : (
        <button key={i} type="button" role={it.checked === undefined ? "menuitem" : "menuitemradio"} aria-checked={it.checked} tabIndex={-1} data-yours={yours(it.icon, it.keys)} disabled={it.disabled} style={it.depth ? { paddingLeft: 10 + 18 * it.depth } : undefined}
          onPointerEnter={(e) => e.currentTarget.focus({ preventScroll: true })}
          onClick={() => { closeMenu(); it.run(); }}>
          {it.icon && <Icon icon={it.icon} size={16} />}
          <span>{it.label}{it.hint && <small>{it.hint}</small>}</span>
          {it.checked ? <kbd>✓</kbd> : it.keys && <kbd className="keyed">{it.keys}</kbd>}
        </button>
      ))}
    </div>
  );
}

// --- suggerimenti: uno solo per tutta la pagina -----------------------------------------
export function Tips() {
  const ref = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<{ text: string; keys?: string } | null>(null);
  useEffect(() => {
    let timer = 0, closed = 0, cur: HTMLElement | null = null;
    const hide = () => { clearTimeout(timer); if (cur) closed = performance.now(); cur = null; ref.current?.matches(":popover-open") && ref.current.hidePopover(); };
    const show = (el: HTMLElement) => {
      if (!el.isConnected || !ref.current) return;
      cur = el;
      setTip({ text: el.dataset.tip as string, keys: el.dataset.keys });
      requestAnimationFrame(() => {
        const t = ref.current;
        if (!t || cur !== el) return;
        // Da un pulsante a quello accanto il suggerimento c'è già: cambia e basta.
        t.classList.toggle("instant", performance.now() - closed < 300);
        t.showPopover();
        const r = el.getBoundingClientRect(), w = t.offsetWidth, h = t.offsetHeight;
        const below = r.bottom + 8 + h < innerHeight, y = below ? r.bottom + 7 : r.top - h - 7;
        t.style.left = `${Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2))}px`;
        t.style.top = `${y}px`;
        t.style.transformOrigin = below ? "50% 0" : "50% 100%";
      });
    };
    const over = (e: PointerEvent) => {
      const el = (e.target as Element).closest?.<HTMLElement>("[data-tip]") ?? null;
      if (el === cur || e.pointerType === "touch") return;
      hide();
      if (el) timer = window.setTimeout(() => show(el), performance.now() - closed < 300 ? 0 : 500);
    };
    const focus = (e: FocusEvent) => {
      const el = (e.target as Element).closest?.<HTMLElement>("[data-tip]");
      hide();
      if (el?.matches(":focus-visible")) show(el);
    };
    document.addEventListener("pointerover", over);
    document.addEventListener("pointerdown", hide, true);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", hide);
    addEventListener("keydown", hide, true);
    return () => {
      document.removeEventListener("pointerover", over);
      document.removeEventListener("pointerdown", hide, true);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", hide);
      removeEventListener("keydown", hide, true);
    };
  }, []);
  return <div ref={ref} popover="manual" className="tip" role="tooltip">{tip?.text}{tip?.keys && <kbd>{tip.keys}</kbd>}</div>;
}

// --- avvisi -----------------------------------------------------------------------------
/**
 * Le pillole nere. Entrano dal bordo a cui stanno vicine e da lì escono; il più recente è il più vicino al bordo e gli altri gli
 * fanno posto. Posizioni e uscite sono transizioni: un avviso che arriva a metà di un altro non fa saltare niente.
 */
const LEAVE = 440;
export function Toasts() {
  const list = useStore((s) => s.toasts), high = useStore((s) => !!s.projectId && s.chatOpen && s.chat.length > 0);
  const [paused, pause] = useState(false), [, again] = useState(0);
  const box = useRef<HTMLDivElement>(null), held = useRef<{ t: Toast; gone?: "out" | "under" }[]>([]), side = useRef(0);
  const known = new Set(held.current.map((h) => h.t.id)), fresh = list.filter((t) => !known.has(t.id));
  // Chi cede il posto a un avviso nuovo sfuma sotto di lui; chi finisce esce dal suo bordo.
  held.current = [...held.current.map((h) => h.gone || list.includes(h.t) ? h : { t: h.t, gone: fresh.length ? "under" as const : "out" as const }), ...fresh.map((t) => ({ t }))];
  const forget = (id: number) => { held.current = held.current.filter((h) => h.t.id !== id); again((n) => n + 1); };
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const from = Number(getComputedStyle(el).getPropertyValue("--from")) || 1;
    if (side.current && side.current !== from && el.childElementCount) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, easing: "ease" });
    side.current = from;
    let y = 0;
    for (const c of [...el.children].reverse() as HTMLElement[]) {
      if (c.dataset.gone) continue;
      c.style.setProperty("--y", `${-from * y}px`);
      y += c.offsetHeight + 8;
    }
  });
  return (
    <div className="toasts" ref={box} data-high={high} role="status" aria-live="polite" onPointerEnter={() => pause(true)} onPointerLeave={() => pause(false)} onFocus={() => pause(true)} onBlur={() => pause(false)}>
      {held.current.map(({ t, gone }) => <ToastView key={t.id} t={t} gone={gone} paused={paused} forget={forget} />)}
    </div>
  );
}
function ToastView({ t: toast, gone, paused, forget }: { t: Toast; gone?: "out" | "under"; paused: boolean; forget: (id: number) => void }) {
  const ref = useRef<HTMLDivElement>(null), done = useRef(forget);
  done.current = forget;
  useEffect(() => {
    if (!gone && paused) return;
    const k = setTimeout(() => (gone ? done.current(toast.id) : dropToast(toast.id)), gone ? LEAVE : toast.ms);
    return () => clearTimeout(k);
  }, [toast, gone, paused]);
  // Si spinge via verso il bordo da cui è entrato: segue il dito, e un colpetto basta.
  const grab = (e: React.PointerEvent) => {
    const el = ref.current;
    if (!el || e.button !== 0 || gone) return;
    const y0 = e.clientY, id = e.pointerId, from = Number(getComputedStyle(el).getPropertyValue("--from")) || 1;
    let by = 0, taken = false, last = { y: y0, t: e.timeStamp }, speed = 0;
    const move = (m: PointerEvent) => {
      if (m.pointerId !== id) return;
      const d = (m.clientY - y0) * from;
      if (!taken) { if (Math.abs(d) < 4) return; taken = true; el.setPointerCapture(id); el.classList.add("pulled"); }
      by = d > 0 ? d : d * 0.15;
      if (m.timeStamp > last.t) { speed = ((m.clientY - last.y) * from) / (m.timeStamp - last.t); last = { y: m.clientY, t: m.timeStamp }; }
      el.style.setProperty("--pull", `${by * from}px`);
      el.style.opacity = String(Math.max(0.2, 1 - Math.max(0, by) / (el.offsetHeight * 2)));
    };
    const end = (u: PointerEvent) => {
      if (u.pointerId !== id) return;
      el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", end); el.removeEventListener("pointercancel", end);
      if (!taken) return;
      if (u.timeStamp - last.t > 80) speed = 0;     // fermo prima di lasciare: non è un colpetto
      el.classList.remove("pulled");
      el.style.opacity = "";
      if (u.type === "pointerup" && (by > el.offsetHeight * 0.45 || (by > 4 && speed > 0.11))) dropToast(toast.id); else el.style.removeProperty("--pull");
    };
    el.addEventListener("pointermove", move); el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
  };
  return (
    <div className="toast" ref={ref} data-gone={gone} inert={!!gone} onPointerDown={grab}>
      <span className="t">{toast.text}</span>
      {toast.action
        ? <button type="button" className="btn" onClick={() => { toast.action?.run(); dropToast(toast.id); }}>{toast.action.label}</button>
        : <IconButton icon={X} label={t("Close")} small onClick={() => dropToast(toast.id)} />}
    </div>
  );
}
