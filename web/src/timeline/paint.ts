/** Disegno di una traccia e del righello. Solo canvas, nessun DOM. */
import { wantPeaks } from "../audio/peaksCache.ts";
import { t } from "../i18n.ts";
import { tone, type Tone } from "../model/color.ts";
import { chordName, clock } from "../model/format.ts";
import { laneAt } from "../model/ops.ts";
import { useMarks } from "../state/marks.ts";
import { useExcerpt } from "../state/excerpt.ts";
import { get } from "../state/store.ts";
import { playableAsset, type Clip, type Marker, type Track } from "../types.ts";
import { budget, keepTiles, TILE, tile } from "./tiles.ts";
import { reduced, view } from "./view.ts";

export const PAD = 5, RADIUS = 9;
const FONT = "'Geist Variable', system-ui, sans-serif";

export interface Colors { bg: string; surface: string; line: string; faint: string; ink: string; ink2: string }
export const colors: Colors = { bg: "", surface: "", line: "", faint: "", ink: "", ink2: "" };
export function readColors(): void {
  const s = getComputedStyle(document.documentElement);
  const probe = document.createElement("i");
  document.body.append(probe);
  for (const [k, v] of Object.entries({ bg: "--bg", surface: "--surface", line: "--line", faint: "--faint", ink: "--ink", ink2: "--ink-2" }) as [keyof Colors, string][]) {
    probe.style.color = `var(${v})`;
    colors[k] = getComputedStyle(probe).color || s.color;
  }
  probe.remove();
}

/** Dove comincia, in secondi, ciò che ogni tela ha disegnato; quanto è larga, e a quale zoom. */
const laid = new WeakMap<HTMLCanvasElement, { t0: number; width: number; pps: number; ahead: number }>();
/** Disegna una tela, più larga della vista se si sta scorrendo. Dentro a `f` la vista è quella larga. */
export function lay<T>(canvas: HTMLCanvasElement, f: () => T): T {
  const lo = view.way < 0 ? view.ahead : 0;
  canvas.style.width = view.ahead ? `${view.width + view.ahead}px` : "";
  canvas.style.transform = view.ahead ? `translate3d(${-lo}px,0,0)` : "";
  canvas.style.willChange = view.ahead ? "transform" : "";
  return view.widened(() => { laid.set(canvas, { t0: view.t0, width: view.width, pps: view.pps, ahead: view.ahead }); return f(); });
}
/** Se la vista è solo scorsa e la tela copre ancora tutto, basta spostarla. */
export function glide(canvas: HTMLCanvasElement): boolean {
  const l = laid.get(canvas);
  if (!l?.ahead || l.pps !== view.pps) return false;
  const x = (view.t0 - l.t0) * l.pps, at = Math.round(x * view.dpr) / view.dpr;
  if (Math.abs(x - at) > 0.01 || at < 0 || at + view.width > l.width) return false;
  canvas.style.transform = `translate3d(${-at}px,0,0)`;
  return true;
}

/** Prepara il canvas alla misura giusta e restituisce il contesto in pixel CSS. */
export function begin(canvas: HTMLCanvasElement, w: number, h: number): CanvasRenderingContext2D | null {
  const d = view.dpr, W = Math.round(w * d), H = Math.round(h * d);
  if (W <= 0 || H <= 0) return null;
  if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
  const c = canvas.getContext("2d");
  if (!c) return null;
  c.setTransform(d, 0, 0, d, 0, 0);
  c.clearRect(0, 0, w, h);
  return c;
}

let raster = 0, before = 0;
/** Da chiamare una volta per fotogramma, prima delle tracce. */
function beginFrame(): void {
  const want = view.pps * view.dpr;
  if (!raster) raster = want;
  if (want !== raster) {
    const settled = performance.now() - view.zoomedAt > 110, k = want / raster;
    if (settled || k > 2.2 || k < 0.45) { before = raster; raster = want; keepTiles(raster, before); }
  }
  budget(6);
}
view.prepare = beginFrame;
/** Tutto disegnato allo zoom giusto: le mattonelle di quello di prima non servono più. */
view.rested = () => { if (before && raster === view.pps * view.dpr) { before = 0; keepTiles(raster); } };

export const clipNow = (c: Clip): Clip => {
  const o = view.over.get(c.id);
  return o ? { ...c, ...o } : c;
};

/** Quanto è alta l'onda a `t` secondi dall'inizio della clip (volume e dissolvenze). */
const envelope = (c: Clip, t: number): number => {
  let g = 10 ** (c.gainDb / 20);
  if (c.fadeIn > 0 && t < c.fadeIn) g *= t / c.fadeIn;
  if (c.fadeOut > 0 && t > c.duration - c.fadeOut) g *= (c.duration - t) / c.fadeOut;
  return Math.max(0, g) ** 0.82;
};

function wave(c2: CanvasRenderingContext2D, projectId: string, c: Clip, y: number, h: number, tn: Tone, dark: boolean, quiet: boolean, grown: number): boolean {
  const asset = playableAsset(c);
  if (!asset) return true;
  const p = wantPeaks(projectId, asset);
  const d = view.dpr, H = Math.round(h * d), Y = Math.round(y * d);
  const x0 = Math.max(0, view.x(c.start)) * d, x1 = Math.min(view.width, view.x(c.start + c.duration)) * d;
  c2.setTransform(1, 0, 0, 1, 0, 0);
  if (!p) {
    c2.fillStyle = tn.css; c2.globalAlpha = 0.35;
    c2.fillRect(x0, Y + H / 2 - d / 2, x1 - x0, d);
    c2.globalAlpha = 1;
    return true;
  }
  const origin = view.x(c.start - c.offset) * d;
  const cut = (R: number) => {
    const k = (view.pps * d) / R, exact = k === 1, base = exact ? Math.round(origin) : origin;
    const a = Math.max(0, Math.floor((x0 - base) / k / TILE)), z = Math.floor((x1 - base - 1e-3) / k / TILE);
    const list = [];
    for (let i = a; i <= z; i++) list.push(tile(asset, p, i, R, H, tn, dark, quiet));
    return { k, base, a, list, ready: list.length ? list.filter(Boolean).length / list.length : 1 };
  };
  const draw = ({ k, base, a, list }: ReturnType<typeof cut>): void => {
    const fade0 = c.fadeIn > 0 || c.fadeOut > 0 || c.gainDb !== 0 || grown < 1;
    list.forEach((t, n) => {
      if (!t) return;
      const X = base + (a + n) * TILE * k, W = TILE * k;
      if (!fade0) { c2.drawImage(t, 0, 0, TILE, H, X, Y, W, H); return; }
      const step = 3;
      const s0 = Math.max(X, x0), s1 = Math.min(X + W, x1);
      let sx = s0;
      while (sx < s1) {
        const sec = view.time(sx / d) - c.start;
        const flat = grown >= 1 && sec >= c.fadeIn && sec < c.duration - c.fadeOut;
        const e = flat ? Math.min(s1, view.x(c.start + c.duration - c.fadeOut) * d) : Math.min(s1, sx + step);
        const w = Math.max(0.5, e - sx);
        let g = Math.min(1.6, envelope(c, sec));
        if (grown < 1) { const q = Math.max(0, Math.min(1, grown * 1.7 - (sx / (view.width * d)) * 0.7)); g *= 1 - (1 - q) ** 4; }
        const hh = Math.max(d, H * g);
        c2.drawImage(t, (sx - X) / k, 0, w / k, H, sx, Y + (H - hh) / 2, w, hh);
        sx += w;
      }
    });
  };
  const now = cut(raster);
  if (now.ready === 1) { draw(now); return true; }
  // Le mattonelle nuove non sono ancora tutte pronte: intanto quelle di prima, stirate, se coprono di più.
  const old = before ? cut(before) : now;
  draw(old.ready > now.ready ? old : now);
  return false;
}

function notes(c2: CanvasRenderingContext2D, c: Clip, y: number, h: number, tn: Tone, quiet: boolean, grown: number, track: Track): void {
  const lane = track.automation.gainDb;
  const list = c.notes ?? [];
  if (!list.length) return;
  let lo = 127, hi = 0;
  for (const n of list) { lo = Math.min(lo, n.pitch); hi = Math.max(hi, n.pitch); }
  const span = Math.max(12, hi - lo + 1), pad = (span - (hi - lo + 1)) / 2;
  const unit = (h - 14) / span, bar = Math.max(2, Math.min(7, unit * 0.8));
  c2.fillStyle = tn.css;
  for (const n of list) {
    const x = view.x(c.start + n.start - c.offset), w = n.duration * view.pps;
    if (x + w < 0 || x > view.width || n.start - c.offset >= c.duration || n.start + n.duration <= c.offset) continue;
    const alpha = (quiet ? 0.35 : 0.5 + n.velocity * 0.5) * Math.min(1, grown * 1.4), wide = Math.max(1.5, w - 1);
    const cy = y + 7 + (hi + pad - n.pitch + 0.5) * unit, top = y + h / 2 + (cy - y - h / 2) * (grown < 1 ? 1 - (1 - grown) ** 4 : 1) - bar / 2;
    if (!lane?.length) { c2.globalAlpha = alpha; c2.fillRect(x, top, wide, bar); continue; }
    // Dove il volume è automatizzato la nota si schiarisce, a tratti di pochi pixel.
    const snap = (v: number) => Math.round(v * view.dpr) / view.dpr, z = Math.min(view.width + 8, x + wide);
    const shade = (at: number) => Math.max(0.16, Math.min(1, 10 ** ((laneAt(lane, view.time(at), track.gainDb) - track.gainDb) / 24)));
    let from = Math.max(-8, x), now = shade(from + 1);
    const a = view.time(from + 1), b = view.time(z), flat = now === shade(z) && !lane.some((p) => p.time > a && p.time < b);
    if (!flat) for (let at = from; at < z; at += 4) {
      const next = shade(Math.min(at + 1, z));
      if (Math.abs(next - now) < 0.02) continue;
      c2.globalAlpha = alpha * now;
      c2.fillRect(snap(from), top, snap(at) - snap(from), bar);
      from = at; now = next;
    }
    c2.globalAlpha = alpha * now;
    c2.fillRect(snap(from), top, Math.max(1, snap(z) - snap(from)), bar);
  }
  c2.globalAlpha = 1;
}

export function gridLines(c2: CanvasRenderingContext2D, h: number, fine = 0): void {
  const { grid, width } = view;
  const b0 = grid.at(view.t0) - grid.origin, b1 = grid.at(view.time(width)) - grid.origin;
  const beatPx = width / Math.max(1e-6, b1 - b0), barPx = beatPx * grid.perBar;
  const line = (b: number, alpha: number) => {
    const x = Math.round(view.x(grid.beat(b + grid.origin)) * view.dpr) / view.dpr;
    c2.globalAlpha = alpha;
    c2.fillRect(x, 0, 1 / Math.min(2, view.dpr), h);
  };
  c2.fillStyle = colors.ink;
  let every = 1;
  while (barPx * every < 30) every *= 2;
  if (fine > 0 && beatPx * fine > 7) for (let b = Math.floor(b0 / fine); b * fine <= b1; b++) if ((b * fine) % 1) line(b * fine, 0.06);
  if (beatPx > 12) for (let b = Math.floor(b0); b <= b1; b++) if (b % grid.perBar) line(b, 0.07);
  for (let k = Math.floor(b0 / grid.perBar / every) * every; k * grid.perBar <= b1; k += every) line(k * grid.perBar, 0.13);
  c2.globalAlpha = 1;
}

export function loopWash(c2: CanvasRenderingContext2D, h: number): void {
  const { loop, looping } = get();
  if (!loop || !looping) return;
  c2.fillStyle = colors.bg;
  c2.globalAlpha = 0.66;
  const a = view.x(loop.start), z = view.x(loop.end);
  if (a > 0) c2.fillRect(0, 0, a, h);
  if (z < view.width) c2.fillRect(z, 0, view.width - z, h);
  c2.globalAlpha = 1;
}

export interface Lane { track: Track; projectId: string; quiet: boolean; height: number }

/** Le clip della traccia come si vedono adesso, anche a metà di un gesto. */
const shown = (track: Track): Clip[] => {
  const guests = view.carried.filter((g) => g.track === track.id).map((g) => g.clip);
  return guests.length || view.lifted.size ? [...track.clips.filter((c) => !view.lifted.has(c.id)), ...guests] : track.clips;
};

/** Il nome di una clip: dove sta e che cosa si legge. Al bordo sinistro resta fermo mentre la clip scorre. */
function label(c2: CanvasRenderingContext2D, track: Track, c: Clip, x: number, cw: number): { text: string; left: number; wide: number } | null {
  const own = track.clips.length > 1 && c.name !== track.name ? c.name : "";
  const name = !c.muted ? own : own ? t("{name} · off", { name: own }) : t("Off##clip");
  if (!name || cw <= 60) return null;
  c2.font = `500 12px ${FONT}`;
  // Sotto il puntatore si sposta quel tanto che serve alla maniglia della dissolvenza.
  const grip = view.hover?.clip === c.id && !view.over.size && x > -20 && c.fadeIn * view.pps < 24 ? Math.max(9, c.fadeIn * view.pps) + 4 : 0;
  const text = ellipsis(c2, name, cw - 24 - grip);
  return { text, left: Math.max(x, 0) + 5 + grip, wide: c2.measureText(text).width + 12 };
}
function drawLabel(c2: CanvasRenderingContext2D, l: { text: string; left: number; wide: number }, tn: Tone): void {
  // Il nome resta leggibile anche dove l'onda è piena.
  c2.fillStyle = colors.bg; c2.globalAlpha = 0.86;
  c2.beginPath(); c2.roundRect(l.left, PAD + 4, l.wide, 18, 6); c2.fill();
  c2.globalAlpha = 1;
  c2.fillStyle = tn.ink;
  c2.font = `500 12px ${FONT}`;
  c2.textBaseline = "middle";
  c2.fillText(l.text, l.left + 6, PAD + 13.5);
}
const box = (c2: CanvasRenderingContext2D, x: number, cw: number, H: number): void => { c2.beginPath(); c2.roundRect(x, PAD, Math.max(2, cw), H, Math.min(RADIUS, cw / 2)); };
/** Colorato vuol dire che suona: grigie la traccia che tace e la clip spenta. */
const toneOf = (lane: Lane, c?: Clip): Tone => { const { dark } = get(); return tone(lane.quiet || c?.muted ? (dark ? "#6A6A6A" : "#B2B2B2") : lane.track.color, dark); };

/** Una traccia: a vista ferma una tela sola; mentre si scorre quella larga, che si sposta, e sopra i nomi che restano al bordo.
 *  Restituisce true se serve un altro fotogramma (mattonelle o animazioni in corso). */
export function paintLane(canvas: HTMLCanvasElement, names: HTMLCanvasElement, lane: Lane, slid: boolean): boolean {
  if (slid && glide(canvas)) { paintNames(canvas, names, lane, false); return false; }
  const more = lay(canvas, () => drawLane(canvas, lane));
  paintNames(canvas, names, lane, true);
  return more;
}

/** I nomi che la tela larga non può portare con sé: quelli delle clip che toccano, o toccheranno presto, il bordo sinistro. */
const held = new WeakMap<HTMLCanvasElement, { still: string; to: number }>();
function paintNames(canvas: HTMLCanvasElement, el: HTMLCanvasElement, lane: Lane, fresh: boolean): void {
  const l = laid.get(canvas), { track, height: h } = lane;
  const list = l?.ahead && (track.clips.length > 1 || track.clips[0]?.muted) ? shown(track).map(clipNow).filter((c) => (c.start - l.t0) * l.pps < l.ahead && view.x(c.start) < view.width && view.x(c.start + c.duration) > 0) : [];
  if (el.hidden === !!list.length) el.hidden = !list.length;
  if (!list.length) { held.delete(el); return; }
  // Un nome fermo al bordo, con la sua clip ancora ben larga, non cambia: non si ridisegna.
  const was = held.get(el), { loop, looping, selection } = get(), to = was?.to ?? 0;
  const still = !(loop && looping) && !selection && !useExcerpt.getState().now && list.every((c) => view.x(c.start) < -20 && view.x(c.start + c.duration) > to) ? list.map((c) => c.id).join() : "";
  if (!fresh && still && was?.still === still) return;
  const c2 = el.getContext("2d");
  if (!c2) return;
  const tags = list.map((c) => label(c2, track, c, view.x(c.start), c.duration * view.pps));
  const end = Math.min(view.width, Math.ceil(Math.max(0, ...tags.map((t) => (t ? t.left + t.wide : 0)))));
  held.set(el, { still, to: end + RADIUS });
  if (!begin(el, end, 28)) return;
  el.style.width = `${end}px`;
  list.forEach((c, i) => {
    const x = view.x(c.start), cw = c.duration * view.pps, t = tags[i];
    c2.clearRect(x, 0, cw, 28);
    if (!t) return;
    c2.save();
    box(c2, x, cw, h - PAD * 2);
    c2.clip();
    drawLabel(c2, t, toneOf(lane, c));
    c2.restore();
  });
  c2.globalCompositeOperation = "source-atop";
  washes(c2, lane);
  c2.globalCompositeOperation = "source-over";
}

/** Ciò che sta sopra a tutto: l'intervallo scelto, il fuori dal loop, il pezzo che si ascolta. */
function washes(c2: CanvasRenderingContext2D, { track, height: h }: Lane): void {
  const sel = get().selection;
  if (sel?.tracks.includes(track.id)) {
    const a = view.x(sel.start), z = view.x(sel.end);
    c2.fillStyle = colors.ink;
    c2.globalAlpha = 0.1; c2.fillRect(a, 0, z - a, h);
    c2.globalAlpha = 0.8; c2.fillRect(a, 0, 1, h); c2.fillRect(z - 1, 0, 1, h);
    c2.globalAlpha = 1;
  }
  loopWash(c2, h);
  // Il pezzo che un rimando di Claude sta facendo sentire, sulle tracce che si sentono.
  const { now: part } = useExcerpt.getState();
  if (part && (!part.only || part.only.includes(track.id))) {
    const a = view.x(part.start), z = view.x(part.end);
    c2.fillStyle = colors.ink;
    c2.globalAlpha = 0.08; c2.fillRect(a, 0, z - a, h);
    c2.globalAlpha = 0.5; c2.fillRect(a, 0, 1, h); c2.fillRect(z - 1, 0, 1, h);
    c2.globalAlpha = 1;
  }
}

function drawLane(canvas: HTMLCanvasElement, lane: Lane): boolean {
  const { track, projectId, quiet, height: h } = lane, w = view.width;
  const c2 = begin(canvas, w, h);
  if (!c2) return false;
  const s = get(), now = performance.now(), d = view.dpr;
  const back = () => c2.setTransform(d, 0, 0, d, 0, 0);
  let more = false;
  gridLines(c2, h);

  const born = s.arrived[track.id];
  const grown = born && !reduced.matches ? Math.min(1, (now - born) / 750) : 1;
  if (grown < 1) more = true;
  const H = h - PAD * 2;
  for (const raw of shown(track)) {
    const c = clipNow(raw), tn = toneOf(lane, c);
    const x = view.x(c.start), cw = c.duration * view.pps;
    if (x > w || x + cw < 0) continue;
    const selected = s.clips.includes(c.id) || view.carried.some((g) => g.clip === raw), hover = view.hover?.clip === c.id;
    c2.save();
    box(c2, x, cw, H);
    c2.fillStyle = colors.bg;
    c2.fill();
    c2.fillStyle = tn.css;
    c2.globalAlpha = selected ? (s.dark ? 0.2 : 0.13) : hover ? (s.dark ? 0.15 : 0.1) : s.dark ? 0.1 : 0.06;
    c2.fill();
    c2.globalAlpha = 1;
    c2.clip();
    const dim = quiet || c.muted;
    if (raw.notes) notes(c2, c, PAD, H, tn, dim, grown, track);
    else if (!wave(c2, projectId, c, PAD + 1, H - 2, tn, s.dark, dim, grown)) more = true;
    back();
    if ((hover || selected) && (c.fadeIn > 0 || c.fadeOut > 0)) {
      c2.strokeStyle = tn.ink; c2.lineWidth = 1; c2.globalAlpha = 0.7;
      c2.beginPath();
      if (c.fadeIn > 0) { c2.moveTo(x, PAD + H); c2.lineTo(x + c.fadeIn * view.pps, PAD); }
      if (c.fadeOut > 0) { c2.moveTo(x + cw, PAD + H); c2.lineTo(x + cw - c.fadeOut * view.pps, PAD); }
      c2.stroke();
      c2.globalAlpha = 1;
    }
    // Mentre si scorre, i nomi che il bordo può trattenere stanno nella loro tela.
    const name = view.ahead && x < view.ahead ? null : label(c2, track, c, x, cw);
    if (name) drawLabel(c2, name, tn);
    c2.restore();
    if (selected) {
      c2.strokeStyle = tn.ink; c2.lineWidth = 1.5;
      c2.beginPath();
      c2.roundRect(x + 0.75, PAD + 0.75, Math.max(2, cw - 1.5), H - 1.5, Math.min(RADIUS - 0.75, cw / 2));
      c2.stroke();
    }
    if (hover && cw > 44 && !view.over.size) handles(c2, c, x, cw, H, tn);
    if (raw.renderStatus === "pending") {
      // La resa è in corso: un tratto che scorre sul bordo basso, senza coprire l'onda.
      const k = (now / 1100) % 1;
      c2.fillStyle = tn.ink;
      c2.globalAlpha = 0.8;
      c2.fillRect(Math.max(0, x) + (Math.min(w, x + cw) - Math.max(0, x)) * k * 0.8, PAD + H - 2, Math.min(cw, w) * 0.2, 2);
      c2.globalAlpha = 1;
      more = true;
    }
  }

  washes(c2, lane);

  const touched = s.touched[track.id];
  if (touched && now - touched < 1600) {
    const k = (now - touched) / 1600;
    c2.fillStyle = tone(track.color, s.dark).css;
    c2.globalAlpha = 0.24 * (1 - k) ** 2;
    c2.fillRect(0, 0, w, h);
    c2.globalAlpha = 1;
    more = true;
  }
  return more;
}

function handles(c2: CanvasRenderingContext2D, c: Clip, x: number, cw: number, H: number, tn: Tone): void {
  const zone = view.hover?.zone;
  for (const [side, fx] of [["fadeIn", x + c.fadeIn * view.pps], ["fadeOut", x + cw - c.fadeOut * view.pps]] as const) {
    const cx = Math.max(x + 9, Math.min(x + cw - 9, fx));
    c2.beginPath();
    c2.arc(cx, PAD + 9, zone === side ? 5.5 : 4.5, 0, 7);
    c2.fillStyle = colors.bg; c2.fill();
    c2.strokeStyle = tn.ink; c2.lineWidth = 1.5; c2.stroke();
  }
  c2.fillStyle = tn.ink;
  for (const [side, ex] of [["left", x + 3], ["right", x + cw - 6]] as const) {
    c2.globalAlpha = zone === side ? 1 : 0.45;
    c2.beginPath();
    c2.roundRect(ex, PAD + H / 2 - 10, 3, 20, 1.5);
    c2.fill();
  }
  c2.globalAlpha = 1;
}

const cut = new Map<string, string>();
function ellipsis(c2: CanvasRenderingContext2D, s: string, w: number): string {
  const key = `${s}|${Math.round(w / 6)}`;
  const hit = cut.get(key);
  if (hit !== undefined) return hit;
  let out = s;
  if (c2.measureText(s).width > w) {
    let n = s.length;
    while (n > 1 && c2.measureText(`${s.slice(0, n)}…`).width > w) n--;
    out = n > 1 ? `${s.slice(0, n).trimEnd()}…` : "";
  }
  if (cut.size > 800) cut.clear();
  cut.set(key, out);
  return out;
}

// --- righello --------------------------------------------------------------------
export const RULER = { sections: 24, marks: 0, bars: 24, chords: 27 };
/** Le righe di sezioni, segnaposti e accordi ci sono solo se il brano le ha. Restituisce l'altezza del righello. */
export function layoutRuler(p: { sections: unknown[]; markers: unknown[]; chords: unknown[] }, marking: boolean): number {
  RULER.sections = p.sections.length ? 24 : 4;
  RULER.marks = p.markers.length || marking ? 22 : 0;
  RULER.chords = p.chords.length ? 27 : 14;
  return rulerH();
}
const rulerH = (): number => RULER.sections + RULER.marks + RULER.bars + RULER.chords;

/** I punti: un pallino che si stringe in una linea fine, col nome accanto, e una linea sotto se è un tratto. Nero: il colore è solo del suono. */
function paintMarks(c2: CanvasRenderingContext2D, list: Marker[], y: number, position: number): void {
  const { over, ring, moved, boxes } = view.mark, { live, edit } = useMarks.getState(), low = y + RULER.marks - 3;
  const snap = (x: number) => Math.round(x * view.dpr) / view.dpr, r = 4.5;
  const lean = (x: number) => Math.max(0, Math.min(r, r - x - 0.5));
  const shape = (x: number, z: number | null, close = false) => {
    c2.fillStyle = colors.ink;
    // Al bordo sinistro il pallino resta intero e si piega verso la sua linea.
    const mid = x + 0.5, cx = mid + lean(x), cy = y + RULER.marks / 2 - 1.5;
    c2.beginPath(); c2.arc(cx, cy, r, Math.PI * 0.86, Math.PI * 0.14);
    c2.quadraticCurveTo(mid + 0.8, cy + r + 1, mid + 0.5, low + 2); c2.lineTo(mid - 0.5, low + 2);
    c2.quadraticCurveTo(mid - 0.8, cy + r + 1, cx + r * Math.cos(Math.PI * 0.86), cy + r * Math.sin(Math.PI * 0.86));
    // Fra due che si toccano, un filo di fondo li tiene distinti.
    if (close) { c2.strokeStyle = colors.bg; c2.lineWidth = 2.5; c2.stroke(); }
    c2.fill();
    if (z !== null) { c2.fillRect(x, low - 1.5, Math.max(1.5, z - x + 1), 1.5); c2.fillRect(z, low - 6, 1, 6); }
    c2.globalAlpha = 0.32;
    c2.fillRect(x, low + 2, 1, rulerH() - low - 2);
    if (z !== null) c2.fillRect(z, low, 1, rulerH() - low);
    c2.globalAlpha = 1;
  };
  boxes.length = 0;
  c2.font = `500 12px ${FONT}`;
  const now = moved ? list.map((m) => (m.id === moved.id ? { ...m, ...moved } : m)).sort((a, b) => a.start - b.start) : list;
  now.forEach((m, i) => {
    const x = snap(view.x(m.start)), z = m.end === null ? null : snap(view.x(m.end)), next = now[i + 1], held = moved?.id === m.id;
    if (x > view.width) return;
    // Il testo arriva fino al punto dopo; di un tratto cominciato prima del bordo si legge ancora.
    const left = Math.max(x, z !== null && z > 40 ? 0 : x) + 12 + lean(Math.max(0, x)), room = Math.min(280, (next ? view.x(next.start) : view.width) - left - 6);
    const text = edit === m.id || room < 14 ? "" : ellipsis(c2, held ? clock(m.start, true) + (m.end === null ? "" : ` – ${clock(m.end, true)}`) : m.text, room);
    const to = Math.max(text ? left + c2.measureText(text).width : x + 8, z ?? 0);
    if (to < 0) return;
    boxes.push({ id: m.id, x, to });
    if (over === m.id || held) {
      c2.fillStyle = colors.ink; c2.globalAlpha = 0.08;
      c2.beginPath(); c2.roundRect(x - 7, y + 1, to - x + 12, RULER.marks - 3, 6); c2.fill();
      c2.globalAlpha = 1;
      if (ring && !held) { c2.strokeStyle = colors.ink; c2.lineWidth = 1.5; c2.stroke(); }
    }
    shape(x, z, i > 0 && x - view.x((now[i - 1] as Marker).start) < 12);
    if (text) c2.fillText(text, left, y + RULER.marks / 2 - 1);
  });
  if (live !== null) shape(snap(view.x(live)), position - live > 0.05 ? snap(view.x(position)) : null);
}

/** Restituisce true finché si tiene premuto N: il tratto cresce col cursore. */
export function paintRuler(canvas: HTMLCanvasElement, position: number): boolean {
  const w = view.width, p = get().project;
  const c2 = begin(canvas, w, rulerH());
  if (!c2 || !p) return false;
  const { grid } = view, { loop, looping } = get();
  c2.textBaseline = "middle";

  // sezioni
  c2.font = `500 12px ${FONT}`;
  for (const s of p.sections) {
    const x = view.x(s.start), sw = (s.end - s.start) * view.pps;
    if (x > w || x + sw < 0) continue;
    const on = position >= s.start && position < s.end;
    c2.fillStyle = colors.ink;
    c2.globalAlpha = on ? 0.1 : 0.045;
    c2.beginPath();
    c2.roundRect(x + 1, 2, Math.max(2, sw - 2), RULER.sections - 5, 6);
    c2.fill();
    c2.globalAlpha = 1;
    c2.fillStyle = on ? colors.ink : colors.ink2;
    const left = Math.max(x, 0) + 9, room = x + sw - left - 6;
    if (room > 18) c2.fillText(ellipsis(c2, s.label, room), left, RULER.sections / 2);
  }

  if (RULER.marks) paintMarks(c2, p.markers, RULER.sections, position);

  // loop
  const y = RULER.sections + RULER.marks;
  if (loop) {
    const a = view.x(loop.start), z = view.x(loop.end);
    c2.fillStyle = colors.ink;
    c2.globalAlpha = looping ? 1 : 0.14;
    c2.beginPath();
    c2.roundRect(a, y + 2, Math.max(3, z - a), RULER.bars - 4, 6);
    c2.fill();
    c2.globalAlpha = 1;
  }

  // battute e tempo
  const b0 = grid.at(view.t0) - grid.origin, b1 = grid.at(view.time(w)) - grid.origin;
  const barPx = (w / Math.max(1e-6, b1 - b0)) * grid.perBar;
  let every = 1;
  while (barPx * every < 46) every *= 2;
  const roomy = barPx * every > 84;
  c2.font = `500 12px ${FONT}`;
  for (let k = Math.floor(b0 / grid.perBar / every) * every; k * grid.perBar <= b1; k += every) {
    if (k < 0) continue;
    const t = grid.beat(k * grid.perBar + grid.origin), x = view.x(t);
    const inside = looping && loop && t >= loop.start - 1e-3 && t < loop.end - 1e-3;
    c2.fillStyle = inside ? colors.bg : colors.ink;
    const label = String(k + 1);
    const lw = c2.measureText(label).width;
    // Un numero tagliato a metà direbbe un'altra battuta.
    if (x + 6 + lw <= w) c2.fillText(label, x + 6, y + RULER.bars / 2 + 0.5);
    if (roomy && x + 44 + lw <= w) {
      c2.font = `400 12px ${FONT}`;
      c2.globalAlpha = 1;
      c2.fillStyle = inside ? colors.bg : colors.ink2;
      c2.fillText(clock(t), x + 12 + lw, y + RULER.bars / 2 + 0.5);
      c2.font = `500 12px ${FONT}`;
    }
    c2.fillStyle = inside ? colors.bg : colors.ink;
    c2.globalAlpha = 0.25;
    c2.fillRect(Math.round(x * view.dpr) / view.dpr, y + 5, 1, RULER.bars - 10);
    c2.globalAlpha = 1;
  }

  // accordi: solo quando c'è posto per leggerli
  const cy = y + RULER.bars + RULER.chords / 2 - 4;
  c2.font = `400 12px ${FONT}`;
  let edge = -Infinity;
  for (const c of p.chords) {
    const x = view.x(c.start), cw = (c.end - c.start) * view.pps;
    if (x + cw < 0) continue;
    if (x > w) break;
    const on = position >= c.start && position < c.end, name = chordName(c.name);
    if (!name) continue;
    const tw = c2.measureText(name).width;
    const left = Math.max(x, 0) + 6;
    if (tw + 8 > x + cw - left + 4 || left < edge) {
      c2.fillStyle = colors.ink; c2.globalAlpha = on ? 0.9 : 0.16;
      c2.beginPath(); c2.roundRect(x + 1, cy - 1.5, Math.max(1, cw - 2), 3, 1.5); c2.fill();
      c2.globalAlpha = 1;
      continue;
    }
    c2.fillStyle = on ? colors.ink : colors.ink2;
    c2.fillText(name, left, cy);
    edge = left + tw + 4;
  }
  return useMarks.getState().live !== null;
}
