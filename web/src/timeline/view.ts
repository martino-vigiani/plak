/**
 * Stato della vista della timeline e ciclo di disegno. Fuori da React: scorrimento, zoom e cursore
 * passano di qui 60–120 volte al secondo.
 */
import { player } from "../audio/player.ts";
import { makeGrid, type Grid } from "../model/grid.ts";
import { get, set, useStore } from "../state/store.ts";
import type { Clip, Project } from "../types.ts";

export const MAX_PPS = 900;
/** Restituisce true se ha ancora qualcosa da animare: solo lui verrà ridisegnato al prossimo fotogramma.
 *  `slid`: dall'ultimo disegno la vista è soltanto scorsa, di pixel interi. */
type Painter = (slid?: boolean) => boolean | void;
/** Mentre si scorre una tela è più larga della vista di tanti pixel, dalla parte dove si va: finché bastano si sposta e basta. */
const AHEAD = 256;
type Tick = (position: number, now: number) => void;

class TimelineView {
  /** secondi al bordo sinistro, e pixel CSS per secondo */
  t0 = 0;
  pps = 10;
  width = 0;
  dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
  duration = 0;
  grid: Grid = makeGrid({ bpm: 120, beats: [], downbeats: [], timeSignature: [4, 4] });
  /** modifiche in corso di trascinamento, per clip */
  readonly over = new Map<string, Partial<Clip>>();
  /** clip che si stanno trascinando su un'altra traccia: dove si vedono adesso, e quelle da non disegnare al loro posto */
  carried: { clip: Clip; track: string }[] = [];
  readonly lifted = new Set<string>();
  /** chi disegna ogni traccia: un gesto su una clip rifà solo le tracce che tocca */
  readonly lanes = new Map<string, Painter>();
  /** segue il cursore finché chi ascolta non scorre altrove */
  held = false;
  zoomedAt = -1e9;
  /** quanto si disegna in più oltre al bordo, e il verso in cui si scorre */
  ahead = 0;
  way = 1;
  private slidAt = 0;
  private slid = false;
  /** secondi di scorrimento che non fanno ancora un pixel */
  private rest = 0;
  hover: { clip: string; zone: string } | null = null;
  /** punti: quello sotto al puntatore o col fuoco, quello che si sta trascinando, e dove li ha messi l'ultimo disegno */
  mark: { over: string | null; ring: boolean; moved: { id: string; start: number; end: number | null } | null; boxes: { id: string; x: number; to: number }[] } = { over: null, ring: false, moved: null, boxes: [] };
  /** ridisegna solo il righello */
  inkRuler: Painter = () => {};
  /** e solo le linee dei punti */
  inkLines: Painter = () => {};

  private painters = new Set<Painter>();
  private again = new Set<Painter>();
  private ticks = new Set<Tick>();
  private raf = 0;
  private dirty = false;
  private last = 0;
  /** dov'era il cursore al fotogramma prima */
  private was = 0;
  private tail = 0;
  private fitted = true;

  /** si vede tutto il brano, e deve restare così se cambia la larghezza */
  get whole(): boolean { return this.fitted; }
  get span(): number { return this.width / this.pps; }
  get minPps(): number { return this.width / Math.max(8, this.duration * 1.01 + 0.2); }
  x(t: number): number { return (t - this.t0) * this.pps; }
  time(x: number): number { return this.t0 + x / this.pps; }

  paint(p: Painter): () => void { this.painters.add(p); this.touch(); return () => { this.painters.delete(p); this.again.delete(p); }; }
  tick(t: Tick): () => void { this.ticks.add(t); this.touch(); return () => this.ticks.delete(t); }

  touch = (): void => { this.dirty = true; this.wake(); };
  /** Ridisegna un solo elemento, per esempio la traccia sotto al puntatore. */
  redraw(p: Painter): void { if (this.painters.has(p)) { this.again.add(p); this.wake(); } }
  inkLane(track: string): void { const p = this.lanes.get(track); if (p) this.redraw(p); }
  wake = (): void => { this.tail = performance.now() + 900; if (!this.raf) this.raf = requestAnimationFrame(this.frame); };

  /** Scorre fino a `to` di pixel interi: ciò che è disegnato resta nitido e si può spostare com'è. */
  private slide(to: number): boolean {
    const was = this.t0, u = this.pps * this.dpr, by = Math.round((to - was) * u) / u;
    this.t0 += by;
    this.clamp();
    if (this.t0 === was + by) this.rest = to - this.t0;
    if (this.t0 === was) return false;
    this.way = this.t0 > was ? 1 : -1;
    this.slid = true;
    this.slidAt = performance.now();
    return true;
  }
  /** Esegue `f` con la vista allargata di `ahead` pixel. */
  widened<T>(f: () => T): T {
    const { t0, width } = this;
    if (this.way < 0) this.t0 -= this.ahead / this.pps;
    this.width += this.ahead;
    try { return f(); } finally { this.t0 = t0; this.width = width; }
  }
  private clamp(): void {
    this.rest = 0;
    const room = this.duration > this.span ? this.span * 0.15 : 0;
    this.t0 = Math.max(0, Math.min(this.t0, Math.max(0, this.duration + room - this.span)));
  }
  resize(width: number): void {
    if (width === this.width || width <= 0) return;
    this.width = width;
    this.dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    if (this.fitted) this.fit(); else { this.pps = Math.max(this.pps, this.minPps); this.clamp(); this.touch(); }
  }
  setProject(p: Project): void {
    const d = Math.max(p.duration, 0);
    const grew = d !== this.duration;
    this.duration = d || 16;
    this.grid = makeGrid(p);
    if (grew && this.fitted) this.fit();
    this.clamp();
    this.touch();
  }
  fit(range?: { start: number; end: number }): void {
    if (range) {
      const pad = (range.end - range.start) * 0.04;
      this.pps = Math.min(MAX_PPS, this.width / (range.end - range.start + pad * 2));
      this.t0 = range.start - pad;
      this.fitted = false;
    } else { this.pps = this.minPps; this.t0 = 0; this.fitted = true; }
    this.clamp();
    this.touch();
  }
  restore(t0: number, pps: number): void {
    this.pps = Math.max(this.minPps, pps); this.t0 = t0; this.fitted = this.pps === this.minPps;
    this.clamp(); this.touch();
  }
  zoom(factor: number, atX: number): void {
    const t = this.time(atX);
    const next = Math.max(this.minPps, Math.min(MAX_PPS, this.pps * factor));
    if (next === this.pps) return;
    this.pps = next;
    this.t0 = t - atX / next;
    this.fitted = next === this.minPps;
    this.zoomedAt = performance.now();
    this.clamp();
    this.touch();
    setTimeout(this.touch, 140);
  }
  /** Zoom da tastiera e pulsanti: attorno al cursore se è in vista, sennò al centro. */
  zoomStep(factor: number): void {
    const x = this.x(player.position);
    this.zoom(factor, x > 0 && x < this.width ? x : this.width / 2);
  }
  scrollBy(px: number): void {
    if (!this.slide(this.t0 + this.rest + px / this.pps)) return;
    if (player.playing && !this.held && !this.steering) this.hold(true);
    this.wake();
  }
  /** Si sta trascinando il cursore: la vista non lo rincorre. */
  steering = false;
  hold(on: boolean): void { this.held = on; for (const f of this.heldCbs) f(); this.wake(); }
  /** Chiamata prima di ogni disegno: rinnova il tempo concesso alle mattonelle. */
  prepare: () => void = () => {};
  /** E questa quando non resta più niente da disegnare. */
  rested: () => void = () => {};
  readonly heldCbs = new Set<() => void>();
  reveal(t: number): void {
    const x = this.x(t);
    if (x < 0 || x > this.width) { this.t0 = t - this.span * 0.2; this.clamp(); this.touch(); }
  }

  private frame = (now: number): void => {
    this.raf = 0;
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    const pos = player.position, playing = player.playing;
    if (playing && !this.held && !this.steering && get().follow && this.duration > this.span) this.chase(pos, dt);
    this.was = pos;
    // Si ridisegna solo ciò che cambia: tutto quando la vista si muove, altrimenti chi sta animando.
    const calm = performance.now() - this.zoomedAt > 140, sliding = calm && performance.now() - this.slidAt < 160;
    // Fermi, le tele tornano larghe quanto la vista.
    if (this.ahead && !sliding) this.dirty = true;
    this.ahead = sliding ? AHEAD : 0;
    this.prepare();
    const { dirty, slid } = this, again = new Set(this.again), todo = dirty || slid ? this.painters : again;
    this.dirty = this.slid = false;
    this.again.clear();
    for (const p of [...todo]) if (p(!dirty && !again.has(p)) === true) this.again.add(p);
    if (!this.again.size) this.rested();
    for (const t of this.ticks) t(pos, now);
    if (playing) this.tail = now + 900;
    // Chi ascolta può aver già chiesto il prossimo: a chiederlo di nuovo i giri si sommerebbero.
    if (!this.raf && (this.dirty || this.again.size || now < this.tail)) this.raf = requestAnimationFrame(this.frame);
  };

  private chase(pos: number, dt: number): void {
    const x = this.x(pos), mid = Math.round(this.width * this.dpr / 2) / this.dpr;
    const before = this.t0;
    if (reduced.matches) { if (x < 0 || x > this.width * 0.95) this.t0 = pos - this.span * 0.05; }
    else if (x < 0 || x > this.width) this.t0 = pos - this.span * 0.35;
    else if (x > mid) {
      // Si accorcia la distanza dal centro, non la rincorsa: arrivato lì il cursore sta fermo e scorre la musica, a ogni zoom.
      const by = pos - this.was, gap = (by >= 0 && by < 0.2 ? this.x(this.was) : x) - mid;
      this.slide(pos - (mid + (gap < 1.5 ? 0 : gap * Math.exp(-dt * 5))) / this.pps);
      return;
    }
    this.clamp();
    if (this.t0 !== before) this.dirty = true;
  }
}

export const reduced = matchMedia("(prefers-reduced-motion: reduce)");
export const view = new TimelineView();

useStore.subscribe((s, p) => {
  if (s.project && s.project !== p.project) {
    if (s.project.id !== p.project?.id) { view.duration = 0; view.fit(); }
    view.setProject(s.project);
  }
  if (s.playing !== p.playing) { view.hold(false); view.wake(); }
  if ((s.clips !== p.clips && s.clips.length + p.clips.length > 0) || s.loop !== p.loop || s.looping !== p.looping || s.dark !== p.dark) view.touch();
  // Un intervallo si allarga a ogni mossa del puntatore: si rifanno solo le tracce che prende o lascia.
  if (s.selection !== p.selection) for (const id of new Set([...p.selection?.tracks ?? [], ...s.selection?.tracks ?? []])) view.inkLane(id);
});
export const toggleFollow = (): void => {
  if (view.held) { view.hold(false); set({ follow: true }); return; }
  set((s) => ({ follow: !s.follow }));
  view.wake();
};
