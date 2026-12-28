import { Magnet, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { tone } from "../model/color.ts";
import { noteName } from "../model/format.ts";
import { floorTime, snapTime } from "../model/grid.ts";
import { newId, type NotePatch } from "../model/ops.ts";
import { closeNotes } from "../state/actions.ts";
import { previewUrl } from "../state/api.ts";
import { commit } from "../state/sync.ts";
import { drag } from "../timeline/interact.ts";
import { hereMenu, markMenu } from "../timeline/MarkField.tsx";
import { lineAt } from "../timeline/marks.ts";
import { begin, colors, glide, gridLines, lay, loopWash } from "../timeline/paint.ts";
import { view } from "../timeline/view.ts";
import type { Clip, Note, Track } from "../types.ts";
import { cx, Icon, IconButton, openMenu, Seg } from "../ui/ui.tsx";
import "../styles/roll.css";

const TOP = 42, FORCE = 54, KEYS = 56;
const FONT = "'Geist Variable', system-ui, sans-serif";
const PIECES: [number, string][] = [
  [49, t("Crash cymbal")], [51, t("Ride cymbal")], [46, t("Open hi-hat")], [44, t("Pedal hi-hat")], [42, t("Hi-hat")], [50, t("High tom")], [47, t("Mid tom")], [45, t("Low tom")], [43, t("Floor tom")],
  [39, t("Clap")], [38, t("Snare")], [37, t("Rim")], [36, t("Kick")],
];
const GRIDS: [number, string, string][] = [[4, t("Bar"), t("one bar")], [1, "1/4", t("a quarter note")], [0.5, "1/8", t("an eighth note")], [0.25, "1/16", t("a sixteenth note")], [1 / 3, t("Triplet"), t("triplets")], [0, t("Free##grid"), t("no grid")]];
const isBlack = (p: number) => [1, 3, 6, 8, 10].includes(((p % 12) + 12) % 12);
let clipboard: Note[] = [];

/** Le note di una clip, nella stessa timeline: stesso zoom, stesso righello, stesso cursore. */
export default function Roll({ track, clipId, height, dark, narrow }: { track: Track; clipId: string; height: number; dark: boolean; narrow: boolean }) {
  const clip = track.clips.find((c) => c.id === clipId);
  const canvas = useRef<HTMLCanvasElement>(null), keys = useRef<HTMLCanvasElement>(null);
  const [div, setDiv] = useState(0.5), [said, setSaid] = useState("");
  const m = useRef<Model | null>(null);
  if (!m.current && clip) m.current = new Model(track, clip, height);
  const model = m.current;
  if (model && clip) Object.assign(model, { track, clip, height, div, dark, say: setSaid });

  useEffect(() => {
    if (!model) return;
    const paint = (slid = false) => { if (canvas.current && !(slid && glide(canvas.current))) model.paint(canvas.current, keys.current); };
    model.redraw = () => view.redraw(paint);
    const un = [view.paint(paint), view.tick((pos) => { if (model.soundingChanged(pos)) model.redraw(); })];
    return () => { for (const f of un) f(); };
  }, [model]);
  useEffect(() => model?.redraw());
  useEffect(() => { if (clip && (view.x(clip.start) > view.width || view.x(clip.start + clip.duration) < 0)) view.reveal(clip.start); }, [clipId]);

  if (!model || !clip) return <div className="lane" />;
  const quantize = () => model.quantize();
  return (
    <>
      <canvas ref={keys} className={cx("roll-tasti", model.drums && "drums")} style={{ width: model.drums ? 134 : narrow ? 40 : KEYS, height }} aria-hidden onPointerDown={(e) => { const y = e.clientY - e.currentTarget.getBoundingClientRect().top; model.hear(model.pitchAt(y)); }} />
      <div className={cx("lane roll", model.drums && "drums")}>
        <div className="roll-keys" tabIndex={0} role="application" aria-roledescription={t("note editor")} aria-label={t("Notes of {name}. Alt and arrows pick a note, arrows move it, Delete removes it.", { name: track.name })} onKeyDown={(e) => model.key(e)}
            onPointerDown={(e) => model.press(e.nativeEvent, e.currentTarget)} onPointerMove={(e) => model.hover(e.nativeEvent, e.currentTarget)}
            onDoubleClick={(e) => { const r = e.currentTarget.getBoundingClientRect(), n = model.hit(e.clientX - r.left, e.clientY - r.top); if (n && performance.now() - model.addedAt > 600) model.remove([n.note.id]); }}
            onContextMenu={(e) => {
              e.preventDefault();
              const r = e.currentTarget.getBoundingClientRect(), h = model.hit(e.clientX - r.left, e.clientY - r.top);
              if (h && !model.sel.has(h.note.id)) { model.sel = new Set([h.note.id]); model.redraw(); }
              const at = { x: e.clientX, y: e.clientY }, line = h ? null : lineAt(e.clientX - r.left), here = hereMenu(view.time(e.clientX - r.left));
              if (line) return markMenu(at, line.mark);
              if (!model.sel.size) return openMenu(at, t("Place in the song"), here);
              openMenu(at, t("Notes"), [
                ...here, "-",
                { label: t("Snap to the grid"), icon: Magnet, run: quantize }, "-",
                { title: t("Velocity") }, ...([[t("Soft##velocity"), 0.4], [t("Medium##velocity"), 0.7], [t("Hard##velocity"), 1]] as const).map(([label, v]) => ({ label, run: () => model.edit(model.chosen().map((n) => ({ id: n.id, velocity: v })), t("Note velocity")) })),
                "-", { label: t("Delete"), keys: "⌫", run: () => model.remove([...model.sel]) },
              ]);
            }}>
          <canvas ref={canvas} style={{ height }} aria-hidden />
        </div>
        <div className="roll-bar">
          <Seg role="group" aria-label={t("Grid")}>{GRIDS.filter((g) => !narrow || g[0] === 1 || g[0] === 0.5 || g[0] === 0.25).map(([v, n, d]) => <button key={n} type="button" aria-pressed={div === v} aria-label={t("Grid: {name}", { name: d })} onClick={() => setDiv(v)}>{n}</button>)}</Seg>
          {!narrow && <button type="button" className="btn line" onClick={quantize} data-tip={t("Puts the notes in time")}><Icon icon={Magnet} size={14} />{t("Snap")}</button>}
          <IconButton small icon={X} label={t("Close the notes")} keys="Esc" onClick={closeNotes} />
        </div>
        <Wheel model={model} />
        {!clip.notes?.length && <p className="roll-empty">{t("Click to add a note. Drag to make it longer.")}</p>}
        <span className="sr" role="status">{said}</span>
      </div>
    </>
  );
}

/** La rotella in verticale scorre le altezze; in orizzontale e con ⌘ ci pensa la timeline. */
function Wheel({ model }: { model: Model }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = ref.current?.parentElement;
    const f = (e: WheelEvent) => { if (e.ctrlKey || e.metaKey || e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return; if (model.scroll(e.deltaY)) { e.preventDefault(); e.stopPropagation(); } };
    el?.addEventListener("wheel", f, { passive: false });
    return () => el?.removeEventListener("wheel", f);
  }, [model]);
  return <i ref={ref} hidden />;
}

class Model {
  track: Track; clip: Clip; height: number;
  div = 0.5; dark = false;
  redraw: () => void = () => {};
  say: (s: string) => void = () => {};
  sel = new Set<string>();
  over = new Map<string, Partial<Note>>();
  ghost: Note | null = null;
  box: { x0: number; y0: number; x1: number; y1: number } | null = null;
  addedAt = 0;
  readonly drums: boolean;
  readonly rows: number[];
  readonly index: Map<number, number>;
  top = 0;
  private hot = "";
  private heard = -1;

  constructor(track: Track, clip: Clip, height: number) {
    this.track = track; this.clip = clip; this.height = height;
    this.drums = track.role === "drums" || /^(drum|batteri|percussion)/i.test(track.instrument ?? "");
    const notes = clip.notes ?? [];
    this.rows = this.drums
      ? [...new Set([...PIECES.map((p) => p[0]), ...notes.map((n) => n.pitch)])]
      : Array.from({ length: 97 }, (_, i) => 113 - i);
    this.index = new Map(this.rows.map((p, i) => [p, i]));
    const mid = notes.length ? notes.reduce((s, n) => s + n.pitch, 0) / notes.length : 60;
    this.top = this.drums ? 0 : this.clampTop((this.index.get(Math.round(mid)) ?? 53) - this.area / this.row / 2);
  }
  get area(): number { return this.height - TOP - FORCE; }
  get row(): number { return this.drums ? Math.min(30, this.area / this.rows.length) : 15; }
  private clampTop(t: number): number { return Math.max(0, Math.min(this.rows.length - this.area / this.row, t)); }
  scroll(dy: number): boolean { const t = this.clampTop(this.top + dy / this.row); if (Math.abs(t - this.top) < 1e-6) return false; this.top = t; this.redraw(); return true; }
  y(pitch: number): number { return TOP + ((this.index.get(pitch) ?? 0) - this.top) * this.row; }
  pitchAt(y: number): number { return this.rows[Math.max(0, Math.min(this.rows.length - 1, Math.floor((y - TOP) / this.row + this.top)))] as number; }
  x(t: number): number { return view.x(this.clip.start - this.clip.offset + t); }
  t(x: number): number { return view.time(x) - this.clip.start + this.clip.offset; }
  now(n: Note): Note { const o = this.over.get(n.id); return o ? { ...n, ...o } : n; }
  get notes(): Note[] { return this.clip.notes ?? []; }
  chosen(): Note[] { return this.notes.filter((n) => this.sel.has(n.id)); }
  name(p: number): string { return this.drums ? PIECES.find((x) => x[0] === p)?.[1] ?? noteName(p) : noteName(p); }

  /** Porta un tempo della clip sulla griglia del brano, e ritorno. */
  private snap(t: number, how: typeof snapTime = snapTime): number {
    const at = this.clip.start - this.clip.offset;
    return Math.max(0, how(view.grid, at + t, this.div) - at);
  }
  private step(t: number): number {
    if (!this.div) return 0.12;
    const at = this.clip.start - this.clip.offset, g = view.grid, b = g.at(at + t);
    return g.beat(b + this.div) - g.beat(b);
  }

  soundingChanged(pos: number): boolean {
    let s = "";
    if (player.playing) { const t = pos - this.clip.start + this.clip.offset; for (const n of this.notes) if (t >= n.start && t < n.start + n.duration) s += n.id; }
    if (s === this.hot) return false;
    this.hot = s;
    return true;
  }
  hear(pitch: number): void {
    if (pitch === this.heard && performance.now() - this.addedAt < 90) return;
    this.heard = pitch;
    if (this.track.instrument && !player.playing) void player.audition(previewUrl(this.track.instrument, pitch)).catch(() => {});
  }

  // --- disegno -------------------------------------------------------------------------
  paint(canvas: HTMLCanvasElement, keys: HTMLCanvasElement | null): void {
    lay(canvas, () => this.draw(canvas));
    this.paintKeys(keys, tone(this.track.color, this.dark).css);
  }
  private draw(canvas: HTMLCanvasElement): void {
    const w = view.width, h = this.height, c = begin(canvas, w, h);
    if (!c) return;
    const tn = tone(this.track.color, this.dark), bottom = h - FORCE, row = this.row;
    c.save();
    c.beginPath(); c.rect(0, TOP, w, this.area); c.clip();
    c.fillStyle = colors.ink;
    this.rows.forEach((p, i) => {
      const y = TOP + (i - this.top) * row;
      if (y > bottom || y + row < TOP) return;
      if (this.drums ? i % 2 : isBlack(p)) { c.globalAlpha = 0.035; c.fillRect(0, y, w, row); }
      if (!this.drums && p % 12 === 0) { c.globalAlpha = 0.12; c.fillRect(0, y + row, w, 0.5); }
    });
    c.globalAlpha = 1;
    c.restore();
    c.save(); c.beginPath(); c.rect(0, TOP, w, h - TOP); c.clip();
    gridLines(c, h, this.div);
    c.restore();
    // Fuori dalla clip il foglio è spento.
    const a = view.x(this.clip.start), z = view.x(this.clip.start + this.clip.duration);
    c.fillStyle = colors.surface; c.globalAlpha = 0.8;
    if (a > 0) c.fillRect(0, TOP, a, h - TOP);
    if (z < w) c.fillRect(z, TOP, w - z, h - TOP);
    c.globalAlpha = 1;

    c.save(); c.beginPath(); c.rect(0, TOP, w, this.area); c.clip();
    c.font = `500 12px ${FONT}`; c.textBaseline = "middle";
    const all = this.ghost ? [...this.notes, this.ghost] : this.notes;
    for (const raw of all) {
      const n = this.now(raw), x = this.x(n.start), nw = Math.max(3, n.duration * view.pps - 1), y = this.y(n.pitch);
      if (x > w || x + nw < 0 || y > bottom || y + row < TOP) continue;
      const on = this.sel.has(n.id), hot = this.hot.includes(n.id);
      c.globalAlpha = hot ? 1 : 0.32 + n.velocity * 0.6;
      c.fillStyle = tn.css;
      c.beginPath(); c.roundRect(x, y + 1, nw, row - 2, Math.min(4, nw / 2)); c.fill();
      c.globalAlpha = 1;
      if (on || hot) { c.strokeStyle = on ? colors.ink : tn.ink; c.lineWidth = 1.5; c.beginPath(); c.roundRect(x + 0.25, y + 1.25, nw - 0.5, row - 2.5, Math.min(4, nw / 2)); c.stroke(); }
    }
    if (this.box) {
      const b = this.box, x = Math.min(b.x0, b.x1) + (view.way < 0 ? view.ahead : 0), y = Math.min(b.y0, b.y1);
      c.fillStyle = colors.ink; c.globalAlpha = 0.08; c.fillRect(x, y, Math.abs(b.x1 - b.x0), Math.abs(b.y1 - b.y0));
      c.globalAlpha = 0.6; c.strokeStyle = colors.ink; c.lineWidth = 1; c.strokeRect(x, y, Math.abs(b.x1 - b.x0), Math.abs(b.y1 - b.y0));
      c.globalAlpha = 1;
    }
    c.restore();

    // forza: un'asta per nota
    c.fillStyle = colors.bg; c.fillRect(0, bottom, w, FORCE);
    c.fillStyle = colors.line; c.fillRect(0, bottom, w, 1);
    for (const raw of all) {
      const n = this.now(raw), x = this.x(n.start);
      if (x < -4 || x > w) continue;
      const v = Math.max(2, n.velocity * (FORCE - 14)), on = this.sel.has(n.id);
      c.fillStyle = on ? colors.ink : tn.css; c.globalAlpha = on ? 1 : 0.55;
      c.fillRect(x, h - 5 - v, 2, v);
      c.beginPath(); c.arc(x + 1, h - 5 - v, 3, 0, 7); c.fill();
    }
    c.globalAlpha = 1;
    loopWash(c, h);
  }
  private keysAt = "";
  private paintKeys(el: HTMLCanvasElement | null, color: string): void {
    if (!el) return;
    const hot = new Set(this.notes.filter((n) => this.hot.includes(n.id)).map((n) => n.pitch));
    const sign = `${this.top}|${this.height}|${this.dark}|${[...hot].join()}|${view.dpr}|${el.clientWidth}`;
    if (sign === this.keysAt && el.width) return;
    this.keysAt = sign;
    const w = el.clientWidth, h = this.height, c = begin(el, w, h), row = this.row;
    if (!c) return;
    c.beginPath(); c.rect(0, TOP, w, this.area); c.clip();
    c.font = `400 ${this.drums ? 12 : 11}px ${FONT}`; c.textBaseline = "middle"; c.textAlign = this.drums ? "left" : "right";
    if (this.drums) { c.fillStyle = colors.bg; c.globalAlpha = 0.93; c.fillRect(0, 0, w, h); c.globalAlpha = 1; }
    this.rows.forEach((p, i) => {
      const y = TOP + (i - this.top) * row;
      if (y > h || y + row < TOP) return;
      if (hot.has(p)) { c.fillStyle = color; c.fillRect(0, y + 0.5, w, row - 1); }
      else if (!this.drums) {
        c.fillStyle = isBlack(p) ? (this.dark ? colors.faint : colors.ink) : colors.bg;
        c.globalAlpha = isBlack(p) ? 0.86 : 1;
        c.beginPath(); c.roundRect(isBlack(p) ? w * 0.42 : 0, y + 0.5, w, row - 1, 3); c.fill();
        c.globalAlpha = 1;
      }
      if (this.drums) { c.fillStyle = hot.has(p) ? colors.bg : colors.ink2; c.fillText(this.name(p), 10, y + row / 2 + 0.5); }
      if (!this.drums && p % 12 === 0) { c.fillStyle = hot.has(p) ? colors.bg : colors.ink2; c.fillText(noteName(p), w - 6, y + row / 2 + 0.5); }
      if (!this.drums && !isBlack(p) && !isBlack(p - 1)) { c.fillStyle = colors.line; c.fillRect(0, y + row - 0.5, w, 0.5); }
    });
    c.textAlign = "left";
  }

  // --- gesti -----------------------------------------------------------------------------
  hit(x: number, y: number): { note: Note; edge: boolean } | null {
    if (y < TOP || y > this.height - FORCE) return null;
    for (let i = this.notes.length - 1; i >= 0; i--) {
      const n = this.notes[i] as Note, a = this.x(n.start), z = a + Math.max(3, n.duration * view.pps), top = this.y(n.pitch);
      if (y >= top && y < top + this.row && x >= a - 2 && x <= z + 3) return { note: n, edge: x > z - Math.min(7, (z - a) / 3) };
    }
    return null;
  }
  hover(e: PointerEvent, el: HTMLElement): void {
    if (e.buttons) return;
    const r = el.getBoundingClientRect(), y = e.clientY - r.top, h = this.hit(e.clientX - r.left, y);
    el.style.cursor = y > this.height - FORCE ? "ns-resize" : h ? (h.edge ? "ew-resize" : "grab") : e.shiftKey ? "crosshair" : "copy";
  }
  press(e: PointerEvent, el: HTMLElement): void {
    if (e.button !== 0 || e.ctrlKey) return;
    const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (y < TOP) return;
    if (y > this.height - FORCE) return this.force(e, el, x, r);
    const h = this.hit(x, y);
    if (h) return this.grab(e, el, h.note, h.edge);
    if (e.pointerType === "touch") {
      let last = e.clientX, lastY = e.clientY;
      return drag(e, el, { slack: 8, move: (m) => { view.scrollBy(last - m.clientX); this.scroll(lastY - m.clientY); last = m.clientX; lastY = m.clientY; }, end: (moved) => { if (!moved) this.addAt(x, y); } });
    }
    if (e.shiftKey || this.sel.size) {
      const keep = e.shiftKey ? new Set(this.sel) : new Set<string>();
      return drag(e, el, {
        move: (m) => {
          this.box = { x0: x, y0: y, x1: m.clientX - r.left, y1: m.clientY - r.top };
          const [a, z] = [Math.min(x, this.box.x1), Math.max(x, this.box.x1)], [t, b] = [Math.min(y, this.box.y1), Math.max(y, this.box.y1)];
          this.sel = new Set([...keep, ...this.notes.filter((n) => this.x(n.start) < z && this.x(n.start + n.duration) > a && this.y(n.pitch) < b && this.y(n.pitch) + this.row > t).map((n) => n.id)]);
          this.redraw();
        },
        end: (moved) => { this.box = null; if (!moved) this.sel = keep; this.redraw(); }, cancel: () => { this.box = null; this.redraw(); },
      });
    }
    // Spazio vuoto: nasce una nota, e trascinando si allunga.
    const start = this.snap(this.t(x), floorTime), pitch = this.pitchAt(y);
    if (this.t(x) < 0) return;
    const n: Note = { id: newId("n"), pitch, start, duration: this.step(start) * (this.drums ? 0.5 : 0.96), velocity: 0.8 };
    this.ghost = n;
    this.hear(pitch);
    this.redraw();
    drag(e, el, {
      move: (m) => { const end = this.div ? this.snap(this.t(m.clientX - r.left)) : this.t(m.clientX - r.left); this.ghost = { ...n, duration: Math.max(this.step(start) * 0.5, end - start) }; this.redraw(); },
      end: () => { const g = this.ghost as Note; this.ghost = null; this.add([g]); },
      cancel: () => { this.ghost = null; this.redraw(); },
    });
  }
  private addAt(x: number, y: number): void {
    const start = this.snap(this.t(x), floorTime);
    this.hear(this.pitchAt(y));
    this.add([{ id: newId("n"), pitch: this.pitchAt(y), start, duration: this.step(start) * 0.96, velocity: 0.8 }]);
  }
  private grab(e: PointerEvent, el: HTMLElement, n: Note, edge: boolean): void {
    const was = this.sel.has(n.id);
    if (e.shiftKey || e.metaKey) { if (was) this.sel.delete(n.id); else this.sel.add(n.id); this.redraw(); return; }
    if (!was) this.sel = new Set([n.id]);
    this.hear(n.pitch);
    this.redraw();
    const list = this.chosen(), r0 = this.index.get(n.pitch) ?? 0;
    const lo = Math.min(...list.map((q) => this.index.get(q.pitch) ?? 0)), hi = Math.max(...list.map((q) => this.index.get(q.pitch) ?? 0)), first = Math.min(...list.map((q) => q.start));
    let last = n.pitch;
    drag(e, el, {
      slack: 3,
      move: (m) => {
        const dt = (m.clientX - e.clientX) / view.pps;
        this.over.clear();
        if (edge) {
          const end = this.div && !m.metaKey ? this.snap(n.start + n.duration + dt) : n.start + n.duration + dt, by = end - n.start - n.duration;
          for (const q of list) this.over.set(q.id, { duration: Math.max(0.03, q.duration + by) });
        } else {
          el.style.cursor = "grabbing";
          const by = Math.max(-first, (this.div && !m.metaKey ? this.snap(n.start + dt) : n.start + dt) - n.start);
          const rows = Math.max(-lo, Math.min(this.rows.length - 1 - hi, Math.round((m.clientY - e.clientY) / this.row)));
          for (const q of list) this.over.set(q.id, { start: q.start + (Math.abs(m.clientX - e.clientX) < 4 ? 0 : by), pitch: this.rows[(this.index.get(q.pitch) ?? 0) + rows] as number });
          const p = this.rows[r0 + rows] as number;
          if (p !== last) { last = p; this.hear(p); }
        }
        this.redraw();
      },
      end: (moved) => {
        el.style.cursor = "";
        const up = [...this.over].map(([id, o]) => ({ id, ...o }));
        this.over.clear();
        if (moved && up.length) this.edit(up, edge ? t("Notes lengthened") : t("Notes moved")); else { if (was) this.sel = new Set([n.id]); this.redraw(); }
      },
      cancel: () => { this.over.clear(); this.redraw(); },
    });
  }
  private force(e: PointerEvent, el: HTMLElement, x: number, r: DOMRect): void {
    const near = this.notes.filter((n) => Math.abs(this.x(n.start) - x) < 7);
    const hit = near.some((n) => this.sel.has(n.id)) ? this.chosen() : near;
    if (!hit.length) return;
    const move = (m: PointerEvent) => { const v = Math.max(0.05, Math.min(1, (r.bottom - 5 - m.clientY) / (FORCE - 14))); for (const n of hit) this.over.set(n.id, { velocity: Math.round(v * 100) / 100 }); this.redraw(); };
    move(e);
    drag(e, el, { slack: 0, move, end: () => { const up = [...this.over].map(([id, o]) => ({ id, ...o })); this.over.clear(); this.edit(up, t("Note velocity")); }, cancel: () => { this.over.clear(); this.redraw(); } });
  }

  // --- modifiche -----------------------------------------------------------------------------
  private send(o: { add?: Note[]; update?: NotePatch[]; remove?: string[] }, label: string): void {
    void commit([{ op: "notes.edit", trackId: this.track.id, clipId: this.clip.id, ...o }], label);
    this.redraw();
  }
  add(list: Note[]): void { this.addedAt = performance.now(); this.send({ add: list }, list.length > 1 ? t("Notes added") : t("Note {name}", { name: this.name((list[0] as Note).pitch) })); }
  edit(update: NotePatch[], label: string): void { if (update.length) this.send({ update }, label); }
  remove(ids: string[]): void { if (!ids.length) return; this.sel = new Set([...this.sel].filter((i) => !ids.includes(i))); this.send({ remove: ids }, ids.length > 1 ? t("Notes deleted") : t("Note deleted")); }
  quantize(): void {
    const list = this.sel.size ? this.chosen() : this.notes, was = this.div;
    if (!was) this.div = 0.25;
    const up = list.map((n) => ({ id: n.id, start: this.snap(n.start) })).filter((u, i) => Math.abs(u.start - (list[i] as Note).start) > 1e-4);
    this.div = was;
    this.edit(up, t("Notes snapped to the grid"));
  }

  key(e: React.KeyboardEvent): void {
    const list = this.chosen(), stop = () => { e.preventDefault(); e.stopPropagation(); };
    if (e.metaKey || e.ctrlKey) {
      switch (e.key.toLowerCase()) {
        case "a": stop(); this.sel = new Set(this.notes.map((n) => n.id)); this.redraw(); return;
        case "c": case "x": if (!list.length) return; stop(); clipboard = list.map((n) => ({ ...n })); if (e.key === "x") this.remove(list.map((n) => n.id)); return;
        case "v": case "d": {
          const src = e.key === "d" ? list : clipboard;
          if (!src.length) return;
          stop();
          const first = Math.min(...src.map((n) => n.start)), end = Math.max(...src.map((n) => n.start + n.duration));
          const to = e.key === "d" ? this.snap(end) : this.snap(Math.max(0, player.position - this.clip.start + this.clip.offset));
          const copies = src.map((n) => ({ ...n, id: newId("n"), start: to + n.start - first }));
          this.add(copies); this.sel = new Set(copies.map((n) => n.id)); return;
        }
      }
      return;
    }
    const d = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (d !== undefined && e.altKey) {
      stop();
      const sorted = [...this.notes].sort((a, b) => a.start - b.start || a.pitch - b.pitch), i = sorted.findIndex((n) => this.sel.has(n.id));
      const n = sorted[i < 0 ? 0 : Math.max(0, Math.min(sorted.length - 1, i + d))];
      if (!n) return;
      this.sel = new Set([n.id]); view.reveal(this.clip.start - this.clip.offset + n.start); this.hear(n.pitch); this.say(t("{name}, {time} seconds", { name: this.name(n.pitch), time: n.start.toFixed(2) })); this.redraw();
      return;
    }
    if (d !== undefined && list.length) {
      stop();
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        const by = d * (e.shiftKey && !this.drums ? 12 : 1);
        const up = list.map((n) => ({ id: n.id, pitch: this.rows[(this.index.get(n.pitch) ?? 0) + by] }));
        if (up.some((u) => u.pitch === undefined)) return;
        this.edit(up as NotePatch[], t("Notes moved")); this.hear(up[0]?.pitch as number);
      } else {
        const step = this.div ? this.step((list[0] as Note).start) : 0.02, by = Math.max(-Math.min(...list.map((n) => n.start)), d * step);
        this.edit(list.map((n) => ({ id: n.id, start: n.start + by })), t("Notes moved"));
      }
      return;
    }
    if (e.key === "Backspace" || e.key === "Delete") { stop(); this.remove(list.map((n) => n.id)); return; }
    if (e.key === "Escape" && this.sel.size) { stop(); this.sel.clear(); this.redraw(); }
  }
}
