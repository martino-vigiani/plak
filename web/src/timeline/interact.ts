/** Gesti sulla timeline: sposta, taglia ai bordi, dissolvi, seleziona, scorri, ingrandisci. */
import { player } from "../audio/player.ts";
import { plural, t } from "../i18n.ts";
import { peaksNow } from "../audio/peaksCache.ts";
import { newId, type Op } from "../model/ops.ts";
import { snapTime } from "../model/grid.ts";
import { num } from "../model/format.ts";
import { get, set } from "../state/store.ts";
import { pickedClips } from "../state/actions.ts";
import { commit } from "../state/sync.ts";
import { playableAsset, type Clip, type Track } from "../types.ts";
import { goToMark } from "../state/marks.ts";
import { hoverMark, lineAt, markAt, pressMark, type Line } from "./marks.ts";
import { PAD, clipNow } from "./paint.ts";
import { view } from "./view.ts";

export type Zone = "body" | "left" | "right" | "fadeIn" | "fadeOut";
export interface Hit { clip: Clip; zone: Zone }

/** Passo dell'aggancio secondo lo zoom: battuta, battito o sedicesimo. */
export function snapDiv(): number {
  const g = view.grid, b = g.at(view.t0), px = view.width / Math.max(1e-6, g.at(view.time(view.width)) - b);
  return px < 16 ? g.perBar : px < 90 ? 1 : 0.25;
}
const snapped = (t: number, e: { metaKey: boolean }): number => (get().snap && !e.metaKey ? snapTime(view.grid, t, snapDiv()) : Math.max(0, t));

export function hitTest(track: Track, x: number, y: number): Hit | null {
  for (let i = track.clips.length - 1; i >= 0; i--) {
    const c = track.clips[i] as Clip, a = view.x(c.start), z = a + c.duration * view.pps;
    if (x < a - 3 || x > z + 3) continue;
    const w = z - a;
    if (w > 44 && y < PAD + 18) {
      const fi = Math.max(a + 9, Math.min(z - 9, a + c.fadeIn * view.pps)), fo = Math.max(a + 9, Math.min(z - 9, z - c.fadeOut * view.pps));
      if (Math.abs(x - fi) < 9) return { clip: c, zone: "fadeIn" };
      if (Math.abs(x - fo) < 9) return { clip: c, zone: "fadeOut" };
    }
    const edge = Math.min(8, w / 4);
    if (x < a + edge) return { clip: c, zone: "left" };
    if (x > z - edge) return { clip: c, zone: "right" };
    return { clip: c, zone: "body" };
  }
  return null;
}

const CURSOR: Record<Zone, string> = { body: "default", left: "ew-resize", right: "ew-resize", fadeIn: "pointer", fadeOut: "pointer" };
let dragging = false;

export function hoverLane(e: PointerEvent, canvas: HTMLElement, track: Track): boolean {
  if (dragging || e.pointerType === "touch") return false;
  const r = canvas.getBoundingClientRect(), h = hitTest(track, e.clientX - r.left, e.clientY - r.top);
  const line = onHead(e.clientX - r.left, false, h);
  const m = line || (h && h.zone !== "body") ? null : lineAt(e.clientX - r.left);
  document.documentElement.classList.toggle("onhead", line);
  hoverMark(m?.mark.id ?? null);
  canvas.style.cursor = line ? "ew-resize" : m ? "pointer" : h ? CURSOR[h.zone] : "default";
  if (view.hover?.clip !== h?.clip.id || view.hover?.zone !== h?.zone) {
    view.hover = h ? { clip: h.clip.id, zone: h.zone } : null;
    return true;
  }
  return false;
}
export function leaveLane(): boolean { document.documentElement.classList.remove("onhead"); hoverMark(null); if (dragging || !view.hover) return false; view.hover = null; return true; }

/** Segue un trascinamento fino al rilascio. Con Esc si annulla. */
export function drag(e: PointerEvent, el: HTMLElement, o: { move: (e: PointerEvent) => void; end: (moved: boolean, e: PointerEvent) => void; cancel?: () => void; slack?: number }): void {
  const x0 = e.clientX, y0 = e.clientY, id = e.pointerId;
  let moved = false, watch = 0;
  dragging = true;
  try { el.setPointerCapture(id); } catch { /* puntatore già sparito */ }
  // Si ascolta la finestra: se nel frattempo la riga sparisce (Claude toglie la traccia) il gesto finisce lo stesso.
  const move = (m: PointerEvent) => {
    if (m.pointerId !== id) return;
    if (!moved && Math.hypot(m.clientX - x0, m.clientY - y0) < (o.slack ?? 4)) return;
    moved = true;
    o.move(m);
  };
  const stop = () => {
    dragging = false;
    clearInterval(watch);
    removeEventListener("pointermove", move);
    removeEventListener("pointerup", up);
    removeEventListener("pointercancel", gone);
    removeEventListener("keydown", esc, true);
  };
  const up = (m: PointerEvent) => { if (m.pointerId !== id) return; stop(); o.end(moved, m); };
  const lost = () => { stop(); o.cancel?.(); };
  const gone = (m: PointerEvent) => { if (m.pointerId === id) lost(); };
  const esc = (k: KeyboardEvent) => { if (k.key === "Escape") { k.stopPropagation(); k.preventDefault(); lost(); } };
  addEventListener("pointermove", move);
  addEventListener("pointerup", up);
  addEventListener("pointercancel", gone);
  addEventListener("keydown", esc, true);
  watch = window.setInterval(() => { if (!el.isConnected) lost(); }, 250);
}

/** Il puntatore è sulla linea del cursore? Agli angoli della clip restano raggiungibili i pallini delle dissolvenze. */
const onHead = (x: number, touch: boolean, h: Hit | null = null): boolean =>
  Math.abs(x - view.x(player.position)) <= (touch ? 16 : h ? 4 : 7) && h?.zone !== "fadeIn" && h?.zone !== "fadeOut";

/** Trascina il cursore di riproduzione: si sente e si vede dove si va, e ai bordi la vista scorre. Senza spostarsi è un clic come gli altri. */
function scrub(e: PointerEvent, el: HTMLElement, click: () => void): void {
  const from = player.position, r = el.getBoundingClientRect(), grab = e.clientX - r.left - view.x(from), end = get().project?.duration ?? 0;
  let x = e.clientX, heard = 0, raf = 0;
  const to = () => Math.max(0, Math.min(end, view.time(x - r.left - grab)));
  const go = (now = performance.now(), last = false) => {
    if (!last && now - heard < 40) return;
    heard = now;
    player.seek(to());
    view.wake();
  };
  const step = (now: number) => {
    raf = requestAnimationFrame(step);
    const over = x < r.left ? x - r.left : x > r.left + view.width ? x - r.left - view.width : 0;
    if (over) view.scrollBy(Math.max(-24, Math.min(24, over / 3)));
    go(now);
  };
  el.style.cursor = "ew-resize";
  document.documentElement.classList.add("scrubbing");
  view.steering = true;      // «Segui» aspetta: la vista non deve scappare sotto al dito
  const stop = () => { view.steering = false; cancelAnimationFrame(raf); el.style.cursor = ""; document.documentElement.classList.remove("scrubbing"); };
  drag(e, el, {
    slack: 3,
    move(m) { x = m.clientX; if (!raf) raf = requestAnimationFrame(step); },
    end(moved) { stop(); if (moved) go(performance.now(), true); else click(); },
    cancel() { stop(); player.seek(from); view.wake(); },
  });
}

/** Lunghezza massima della clip: l'audio che c'è davvero sotto. Le note non hanno fine. */
function available(c: Clip): number {
  if (c.notes) return Infinity;
  const a = playableAsset(c), p = a ? peaksNow(a) : null;
  return p ? p.duration : c.offset + c.duration;
}

export function pressLane(e: PointerEvent, canvas: HTMLElement, track: Track): void {
  if (e.button !== 0 || e.ctrlKey) return;
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  const touch = e.pointerType === "touch";
  const h = hitTest(track, x, y), t0 = view.time(x);
  // Un clic sceglie e basta: il cursore si sposta trascinandolo, dal righello o da un punto. Sulla linea di un punto ci porta lì.
  const point = !e.shiftKey && !e.metaKey && !touch ? lineAt(x) : null;
  if (!e.shiftKey && !e.metaKey && !e.altKey && onHead(x, touch, h)) return scrub(e, canvas, () => set({ track: track.id, clips: h && !touch ? [h.clip.id] : [], selection: null, ...(!touch && { panel: "track" }) }));
  if (touch) return pan(e, canvas, () => set({ track: track.id, selection: null, clips: [] }));
  if (h && h.zone !== "body") return edit(e, canvas, track, h);

  if (h && !e.shiftKey) return carry(e, canvas, track, h.clip, t0, point);

  // Spazio vuoto, o Maiusc: si seleziona un intervallo di tempo su una o più tracce.
  const rows = [...document.querySelectorAll<HTMLElement>("[data-track]")];
  drag(e, canvas, {
    move(m) {
      const a = snapped(t0, m), z = snapped(view.time(m.clientX - r.left), m);
      const top = Math.min(e.clientY, m.clientY), bottom = Math.max(e.clientY, m.clientY);
      const tracks = rows.filter((el) => { const b = el.getBoundingClientRect(); return b.bottom > top && b.top < bottom; }).map((el) => el.dataset.track as string);
      const start = Math.min(a, z), end = Math.max(a, z), { selection: old, clips } = get();
      // Con l'aggancio quasi ogni mossa ridà lo stesso intervallo: non serve dirlo a nessuno.
      const same = a === z ? !old && !clips.length : old?.start === start && old.end === end && old.tracks.join() === tracks.join();
      if (!same) set({ selection: a === z ? null : { start, end, tracks }, clips: [] });
      const over = m.clientX - r.left;
      if (over < 0 || over > view.width) view.scrollBy(over < 0 ? -12 : 12);
    },
    end(moved) {
      if (moved) { if (get().selection) set({ track: track.id }); return; }
      // Maiusc e clic su una clip: si aggiunge alle altre scelte.
      if (h) { const id = h.clip.id; set((s) => ({ clips: s.clips.includes(id) ? s.clips.filter((c) => c !== id) : [...s.clips, id], track: track.id, selection: null })); return; }
      if (point) return goToMark(point.mark, point.at);
      set({ track: track.id, clips: [], selection: null, panel: "track" });
    },
    cancel() { set({ selection: null }); },
  });
}

/** Riga sotto al puntatore, anche fuori dai bordi: la prima o l'ultima. */
function rowAt(rows: HTMLElement[], y: number): number {
  const i = rows.findIndex((r) => y < r.getBoundingClientRect().bottom);
  return i < 0 ? rows.length - 1 : i;
}

/** Vicino ai bordi la vista scorre da sola, finché il puntatore resta lì. Restituisce chi la ferma. */
export function edgeScroll(el: HTMLElement, at: { x: number; y: number }, moved: () => void, sideways = false): () => void {
  const box = el.closest<HTMLElement>(".scroller");
  const push = (v: number, lo: number, hi: number) => (v < lo + 28 ? Math.max(-14, (v - lo - 28) / 3) : v > hi - 28 ? Math.min(14, (v - hi + 28) / 3) : 0);
  let raf = requestAnimationFrame(function step() {
    raf = requestAnimationFrame(step);
    if (!box) return;
    const r = box.getBoundingClientRect(), top = box.scrollTop, t0 = view.t0;
    box.scrollTop += push(at.y, r.top, r.bottom);
    if (sideways) { const x = push(at.x, r.right - view.width, r.right); if (x) view.scrollBy(x); }
    if (box.scrollTop !== top || view.t0 !== t0) moved();
  });
  return () => cancelAnimationFrame(raf);
}

/** La traccia d'arrivo di ogni clip scendendo di `n` righe; null se una non può stare lì: l'audio va con l'audio, le note con le note. */
function landing(list: { track: Track }[], n: number): Track[] | null {
  const all = get().project?.tracks ?? [];
  const to = list.map((f) => all[all.findIndex((t) => t.id === f.track.id) + n]);
  return to.every((t, i) => t?.kind === list[i]?.track.kind) ? (to as Track[]) : null;
}
/** Da tastiera: le clip scelte passano alla prossima traccia che le può ospitare. */
export function hopClips(dir: number): void {
  const list = pickedClips(), count = get().project?.tracks.length ?? 0;
  for (let n = dir; list.length && Math.abs(n) < count; n += dir) {
    const to = landing(list, n);
    if (to) return moveClips(list.map((f, i) => ({ ...f, to: to[i] as Track })), 0);
  }
}

/** Sposta le clip nel tempo e, salendo o scendendo, su un'altra traccia dello stesso tipo. Con ⌥ le copia. */
function carry(e: PointerEvent, canvas: HTMLElement, track: Track, clip: Clip, t0: number, line: Line | null): void {
  const was = get().clips.includes(clip.id), many = e.metaKey, left = canvas.getBoundingClientRect().left;
  const rows = [...document.querySelectorAll<HTMLElement>("[data-track]")], home = rows.findIndex((r) => r.dataset.track === track.id);
  const point = { x: e.clientX, y: e.clientY };
  let list: { track: Track; clip: Clip }[] = [], first = 0, by = 0, down = 0, last = e, halt = () => {};

  const land = (n: number) => landing(list, n);
  const place = () => {
    const raw = view.time(point.x - left) - t0, want = rowAt(rows, point.y) - home, ok = land(want) !== null;
    down = ok ? want : 0;
    // Vicino al punto di partenza si resta lì: uno spostamento involontario non sfasa la traccia.
    by = Math.abs(raw * view.pps) < (down ? 16 : 6) ? 0 : Math.max(-first, snapped(clip.start + raw, last) - clip.start);
    // Su una traccia di altro tipo la clip resta nella sua riga: si sposta solo nel tempo, e si vede.
    canvas.style.cursor = ok || by ? "grabbing" : "not-allowed";
    const to = land(down) ?? list.map((f) => f.track);
    ink();
    view.carried = list.map((f, i) => ({ clip: { ...f.clip, start: f.clip.start + by }, track: (to[i] as Track).id }));
    view.lifted.clear();
    if (!last.altKey) for (const f of list) view.lifted.add(f.clip.id);
    ink();
  };
  /** Si rifanno le tracce di partenza e quelle dove le clip si vedono adesso. */
  const ink = () => { for (const f of list) view.inkLane(f.track.id); for (const g of view.carried) view.inkLane(g.track); };
  const drop = () => { halt(); canvas.style.cursor = ""; ink(); view.carried = []; view.lifted.clear(); };

  drag(e, canvas, {
    move(m) {
      last = m; point.x = m.clientX; point.y = m.clientY;
      if (!list.length) {
        if (!was) set({ clips: [clip.id], track: track.id, selection: null });
        list = pickedClips();
        first = Math.min(...list.map((f) => f.clip.start));
        halt = edgeScroll(canvas, point, place, true);
      }
      place();
    },
    end(moved, m) {
      if (!moved) {
        drop();
        if (many) set((s) => ({ clips: was ? s.clips.filter((c) => c !== clip.id) : [...s.clips, clip.id], track: track.id, selection: null, panel: "track" }));
        else if (line) goToMark(line.mark, line.at);
        else set({ clips: [clip.id], track: track.id, selection: null, panel: "track" });
        return;
      }
      const to = land(down);
      drop();
      if (to && (by || down)) moveClips(list.map((f, i) => ({ ...f, to: to[i] as Track })), by, m.altKey);
    },
    cancel: drop,
  });
}

/** Sposta (o copia) le clip di `by` secondi, ognuna nella sua traccia d'arrivo. */
export function moveClips(list: { track: Track; clip: Clip; to: Track }[], by: number, copy = false): void {
  const p = get().project;
  // Nel frattempo Claude può aver cambiato o tolto qualcosa: si riparte da ciò che c'è adesso.
  const now = list.flatMap((f) => { const c = p?.tracks.find((t) => t.id === f.track.id)?.clips.find((x) => x.id === f.clip.id); return c ? [{ ...f, clip: c }] : []; });
  const lead = now[0];
  if (!lead) return;
  const one = now.length === 1, across = lead.to.id !== lead.track.id;
  if (copy) {
    const copies = now.map((f) => ({ trackId: f.to.id, clip: { ...f.clip, id: newId("clip"), start: f.clip.start + by } }));
    void commit(copies.map((c) => ({ op: "clip.add", ...c })), one ? t("Clip duplicated") : t("Clips duplicated"));
    set({ clips: copies.map((c) => c.clip.id), track: lead.to.id });
    return;
  }
  const ops: Op[] = across
    // Prima si tolgono tutte: una clip può arrivare dove un'altra sta partendo.
    ? [...now.map((f): Op => ({ op: "clip.remove", trackId: f.track.id, clipId: f.clip.id })), ...now.map((f): Op => ({ op: "clip.add", trackId: f.to.id, clip: { ...f.clip, start: f.clip.start + by } }))]
    : now.map((f) => ({ op: "clip.update", trackId: f.track.id, clipId: f.clip.id, patch: { start: f.clip.start + by } }));
  const start = lead.clip.start, bars = (view.grid.at(start + by) - view.grid.at(start)) / view.grid.perBar, far = num(Math.abs(bars));
  const amount = Math.abs(bars) >= 0.99 ? plural(far === "1" ? 1 : 2, "{far} bar", "{far} bars", { far }) : `${num(Math.abs(by), 2)} s`;
  const when = !by ? "" : by > 0 ? t("{amount} later", { amount }) : t("{amount} earlier", { amount });
  const what = one ? (lead.clip.name || lead.track.name) : t("{n} clips", { n: now.length });
  const to = lead.to.name;
  const text = !across ? `${one ? lead.track.name : what}: ${when}` : when ? t("{what} to “{track}”, {when}", { what, track: to, when }) : t("{what} to “{track}”", { what, track: to });
  void commit(ops, one ? t("Clip moved") : t("Clips moved"), { undo: text });
  if (across) set({ clips: now.map((f) => f.clip.id), track: lead.to.id });
}

function edit(e: PointerEvent, canvas: HTMLElement, track: Track, h: Hit): void {
  const c = h.clip, end = c.start + c.duration, max = available(c);
  let patch: Partial<Clip> = {};
  // Il pannello non si apre durante un gesto: cambierebbe la larghezza sotto al puntatore.
  set({ clips: [c.id], track: track.id, selection: null });
  drag(e, canvas, {
    slack: 1,
    move(m) {
      const by = (m.clientX - e.clientX) / view.pps;
      if (h.zone === "fadeIn") patch = { fadeIn: Math.max(0, Math.min(c.duration - c.fadeOut, c.fadeIn + by)) };
      else if (h.zone === "fadeOut") patch = { fadeOut: Math.max(0, Math.min(c.duration - c.fadeIn, c.fadeOut - by)) };
      else if (h.zone === "left") {
        const start = Math.max(0, c.start - c.offset, Math.min(end - 0.05, snapped(c.start + by, m)));
        patch = { start, offset: Math.max(0, c.offset + start - c.start), duration: end - start };
      } else {
        const stop = Math.max(c.start + 0.05, Math.min(c.start + max - c.offset, snapped(end + by, m)));
        patch = { duration: stop - c.start };
      }
      if (patch.duration !== undefined) {
        patch.fadeIn = Math.min(c.fadeIn, patch.duration);
        patch.fadeOut = Math.min(c.fadeOut, patch.duration - patch.fadeIn);
      }
      view.over.set(c.id, patch);
      view.inkLane(track.id);
    },
    end(moved) {
      view.over.clear();
      view.inkLane(track.id);
      if (!moved) return;
      void commit([{ op: "clip.update", trackId: track.id, clipId: c.id, patch }], h.zone.startsWith("fade") ? t("Fade") : t("Clip resized"));
    },
    cancel() { view.over.clear(); view.inkLane(track.id); },
  });
}

// --- tocco: un dito scorre, due dita ingrandiscono --------------------------------------
const fingers = new Map<number, number>();
function pan(e: PointerEvent, el: HTMLElement, tap: () => void): void {
  fingers.set(e.pointerId, e.clientX);
  if (fingers.size > 1) return;
  let speed = 0, last = performance.now(), used = false;
  const move = (m: PointerEvent) => {
    const old = fingers.get(m.pointerId);
    if (old === undefined) return;
    const left = el.getBoundingClientRect().left;
    if (fingers.size === 2) {
      const [a, b] = [...fingers.values()] as [number, number];
      fingers.set(m.pointerId, m.clientX);
      const [c, d] = [...fingers.values()] as [number, number];
      view.zoom(Math.max(20, Math.abs(c - d)) / Math.max(20, Math.abs(a - b)), (c + d) / 2 - left);
      view.scrollBy((a + b - c - d) / 2);
      used = true;
      return;
    }
    if (!used && Math.abs(m.clientX - e.clientX) < 6) return;
    const dx = old - m.clientX, now = performance.now();
    if (!used) used = true; else { view.scrollBy(dx); speed = dx / Math.max(1, now - last); }
    fingers.set(m.pointerId, m.clientX);
    last = now;
  };
  const up = (m: PointerEvent) => {
    fingers.delete(m.pointerId);
    if (fingers.size) return;
    removeEventListener("pointermove", move);
    removeEventListener("pointerup", up);
    removeEventListener("pointercancel", up);
    if (!used && m.type === "pointerup") { tap(); return; }
    const glide = () => { speed *= 0.95; if (Math.abs(speed) < 0.02 || fingers.size) return; view.scrollBy(speed * 16); requestAnimationFrame(glide); };
    if (performance.now() - last < 60) glide();
  };
  addEventListener("pointermove", move);
  addEventListener("pointerup", up);
  addEventListener("pointercancel", up);
}

// --- righello -------------------------------------------------------------------------
export function pressRuler(e: PointerEvent, el: HTMLElement, sectionsH: number): void {
  if (e.button !== 0 || e.ctrlKey) return;
  const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, t0 = view.time(x);
  const { loop, looping, project } = get();
  if (pressMark(e, el, x, y)) return;
  if (y >= sectionsH && onHead(x, e.pointerType === "touch")) return scrub(e, el, () => { player.seek(t0); view.wake(); });
  if (y < sectionsH && project) {
    const s = project.sections.find((q) => t0 >= q.start && t0 < q.end);
    if (s) return drag(e, el, { move() {}, end(moved) { if (!moved) { player.seek(s.start); view.wake(); } } });
  }
  if (e.pointerType === "touch") return pan(e, el, () => { player.seek(t0); view.wake(); });
  // Bordi del loop esistente: si stringe o si allarga; in mezzo si sposta.
  const near = loop && y >= sectionsH ? (Math.abs(x - view.x(loop.start)) < 7 ? "start" : Math.abs(x - view.x(loop.end)) < 7 ? "end" : null) : null;
  drag(e, el, {
    move(m) {
      const t = snapped(view.time(m.clientX - r.left), m);
      const anchor = near && loop ? (near === "start" ? loop.end : loop.start) : snapped(t0, m);
      const a = Math.min(anchor, t), z = Math.max(anchor, t);
      if (z - a > 0.05) player.setLoop({ start: a, end: z }, near ? looping : true);
      view.touch();
    },
    end(moved) {
      if (moved) return;
      player.seek(t0);
      view.wake();
    },
    cancel() { player.setLoop(loop, looping); },
  });
}
export const rulerCursor = (x: number, y: number, sectionsH: number): string => {
  const { loop } = get();
  if (y < sectionsH) return "pointer";
  const m = markAt(x, y);
  if (m) return m.side === "all" ? "pointer" : "ew-resize";
  if (onHead(x, false)) return "ew-resize";
  return loop && (Math.abs(x - view.x(loop.start)) < 7 || Math.abs(x - view.x(loop.end)) < 7) ? "ew-resize" : "default";
};

/** Rotella e trackpad: orizzontale scorre, ⌘ o pinch ingrandisce verso il puntatore, verticale resta alla pagina. */
export function wheel(e: WheelEvent, laneLeft: number): void {
  if (e.ctrlKey || e.metaKey) {
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 16 : 1;
    view.zoom(Math.exp(-Math.max(-60, Math.min(60, e.deltaY * unit)) * (e.ctrlKey ? 0.011 : 0.004)), Math.max(0, e.clientX - laneLeft));
    return;
  }
  const dx = e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX;
  if (Math.abs(dx) > Math.abs(e.shiftKey ? 0 : e.deltaY)) { e.preventDefault(); view.scrollBy(dx); }
}
export { clipNow };
