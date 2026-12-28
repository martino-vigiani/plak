/**
 * Forme d'onda disegnate a mattonelle, pixel per pixel: la sagoma tenue sono i picchi, il corpo pieno è
 * l'energia media, la tinta si scurisce sui bassi e si schiarisce sugli acuti.
 * Le mattonelle vivono nel tempo dell'asset: spostare o tagliare una clip non le ridisegna.
 */
import type { Tone } from "../model/color.ts";
import type { PeakLevel, Peaks } from "../model/peaks.ts";

export const TILE = 512;
/** Tetto in memoria, non in numero: con righe alte una mattonella pesa mezzo MB. Una vista piena ne usa meno di 70 MB. */
const MAX_PIXELS = 28e6;
let pixels = 0;
type Tile = OffscreenCanvas;
const tiles = new Map<string, Tile>();
let spare: Tile[] = [];

const shape = (v: number): number => (v <= 0 ? 0 : v ** 0.82);

function columns(p: Peaks, from: number, count: number, framesPerCol: number, out: Float32Array): void {
  const { levels, bytes, signed, gain } = p;
  let level = levels[0] as PeakLevel;
  for (const l of levels) if (l.framesPerBucket <= framesPerCol) level = l;
  const ratio = framesPerCol / level.framesPerBucket;
  for (let c = 0; c < count; c++) {
    let peak = 0, rms = 0, low = 0, mid = 0, high = 0;
    if (ratio >= 1) {
      const a = Math.floor((from + c) * ratio), z = Math.min(level.count, Math.max(a + 1, Math.floor((from + c + 1) * ratio)));
      for (let i = Math.max(0, a); i < z; i++) {
        const o = level.at + i * 6;
        peak = Math.max(peak, -(signed[o] as number), signed[o + 1] as number);
        rms += bytes[o + 2] as number; low += bytes[o + 3] as number; mid += bytes[o + 4] as number; high += bytes[o + 5] as number;
      }
      const n = Math.max(1, z - a);
      rms /= n; low /= n; mid /= n; high /= n;
    } else {
      const f = (from + c + 0.5) * ratio - 0.5, i = Math.floor(f), k = f - i, w = k * k * (3 - 2 * k);
      if (i + 1 >= 0 && i < level.count) {
        const o = level.at + Math.max(0, i) * 6, q = level.at + Math.min(level.count - 1, i + 1) * 6;
        const at = (d: number) => (bytes[o + d] as number) * (1 - w) + (bytes[q + d] as number) * w;
        peak = Math.max(-(signed[o] as number), signed[o + 1] as number) * (1 - w) + Math.max(-(signed[q] as number), signed[q + 1] as number) * w;
        rms = at(2); low = at(3); mid = at(4); high = at(5);
      }
    }
    const sum = low + mid + high + 1e-6;
    out[c * 3] = Math.min(1, shape((peak / 127) * gain));
    out[c * 3 + 1] = Math.min(1, shape((rms / 255) * gain * 1.35));
    // −1 tutto bassi, +1 tutto acuti
    out[c * 3 + 2] = (high - low) / sum;
  }
}

const cols = new Float32Array(TILE * 3);
let image: ImageData | null = null;

function raster(p: Peaks, index: number, devPps: number, h: number, tone: Tone, dark: boolean, quiet: boolean): Tile {
  columns(p, index * TILE, TILE, 48000 / devPps, cols);
  if (!image || image.height !== h) image = new ImageData(TILE, h);
  const px = new Uint32Array(image.data.buffer);
  px.fill(0);
  const mid = h / 2, max = mid - 1;
  const [r, g, b] = tone.wave;
  const ink = Math.max(r, g, b) - Math.min(r, g, b) < 16;
  const edge = Math.round(255 * (quiet ? 0.45 : dark ? 0.42 : 0.36));
  for (let c = 0; c < TILE; c++) {
    const outer = Math.max(0.5, (cols[c * 3] as number) * max), body = Math.min(outer, (cols[c * 3 + 1] as number) * max);
    const tilt = cols[c * 3 + 2] as number;
    // acuti verso il chiaro, bassi verso lo scuro: poco, quanto basta a leggere il timbro
    const k = tilt > 0 ? tilt * (ink ? 0.42 : 0.3) : -tilt * (ink ? 0 : 0.16);
    const to = tilt > 0 ? (dark && ink ? 90 : 255) : 0;
    const rgb = Math.round(r + (to - r) * k) | (Math.round(g + (to - g) * k) << 8) | (Math.round(b + (to - b) * k) << 16);
    const top = Math.max(0, Math.floor(mid - outer)), bottom = Math.min(h - 1, Math.ceil(mid + outer) - 1);
    for (let y = top; y <= bottom; y++) {
      const d = Math.abs(y + 0.5 - mid);
      const o = Math.min(1, Math.max(0, outer - d + 0.5)), q = Math.min(1, Math.max(0, body - d + 0.5));
      const a = edge * o * (1 - q) + (quiet ? 200 : 255) * q;
      px[y * TILE + c] = (rgb | (Math.round(a) << 24)) >>> 0;
    }
  }
  const reuse = spare.findIndex((t) => t.height === h);
  const canvas = reuse >= 0 ? (spare.splice(reuse, 1)[0] as Tile) : new OffscreenCanvas(TILE, h);
  (canvas.getContext("2d") as OffscreenCanvasRenderingContext2D).putImageData(image, 0, 0);
  return canvas;
}

let deadline = 0;
/** Tempo concesso alle mattonelle nuove in questo disegno: il resto arriva al prossimo. */
export const budget = (ms: number): void => { deadline = performance.now() + ms; };

export function tile(asset: string, p: Peaks, index: number, devPps: number, h: number, tone: Tone, dark: boolean, quiet: boolean): Tile | null {
  const key = `${asset}|${index}|${devPps}|${h}|${tone.css}|${quiet ? 1 : 0}`;
  const hit = tiles.get(key);
  if (hit) { tiles.delete(key); tiles.set(key, hit); return hit; }
  if (performance.now() > deadline) return null;
  const t = raster(p, index, devPps, h, tone, dark, quiet);
  tiles.set(key, t);
  pixels += TILE * h;
  while (pixels > MAX_PIXELS && tiles.size > 1) {
    const [old, canvas] = tiles.entries().next().value as [string, Tile];
    drop(old, canvas);
  }
  return t;
}
function drop(key: string, canvas: Tile): void {
  tiles.delete(key);
  pixels -= TILE * canvas.height;
  if (spare.length < 16) spare.push(canvas);
  // Si libera subito: ad aspettare il netturbino del browser si accumulano centinaia di MB.
  else canvas.width = 0;
}
/** Restano solo le mattonelle di questi zoom. */
export function keepTiles(...pps: number[]): void {
  for (const [key, canvas] of tiles) if (!pps.includes(Number(key.split("|", 3)[2]))) drop(key, canvas);
}
export const forgetTiles = (): void => { tiles.clear(); spare = []; pixels = 0; };
