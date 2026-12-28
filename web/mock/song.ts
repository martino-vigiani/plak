/** Brano di prova sintetico: sei tracce da tre minuti, PCM e picchi veri, tenuti in una cache su disco. */
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync, writeFileSync, writeSync } from "node:fs";
import { join } from "node:path";
import type { Note } from "../src/types.ts";

export const SR = 48000;
export const BPM = 104;
const BEAT = 60 / BPM, BAR = BEAT * 4;
export const sections: [string, number][] = [
  ["Intro", 4], ["Strofa", 12], ["Ritornello", 12], ["Strofa", 12], ["Ritornello", 12], ["Ponte", 8], ["Ritornello", 12], ["Finale", 6],
];
export const BARS = sections.reduce((n, s) => n + s[1], 0);
export const DURATION = BARS * BAR + 1.5;
const CHORDS: Record<string, [string, number[]][]> = {
  Intro: [["Am7", [57, 60, 64, 67]], ["Fmaj7", [53, 57, 60, 64]]],
  Strofa: [["Am7", [57, 60, 64, 67]], ["Fmaj7", [53, 57, 60, 64]], ["C", [48, 55, 60, 64]], ["G", [55, 59, 62, 67]]],
  Ritornello: [["F", [53, 57, 60, 65]], ["G", [55, 59, 62, 67]], ["Am", [57, 60, 64, 69]], ["Em7", [52, 55, 59, 62]]],
  Ponte: [["Dm7", [50, 53, 57, 60]], ["Am7", [57, 60, 64, 67]], ["Bbmaj7", [58, 62, 65, 69]], ["E7", [52, 56, 59, 62]]],
  Finale: [["Am7", [57, 60, 64, 67]], ["Fmaj7", [53, 57, 60, 64]]],
};

export const bars = sections.flatMap(([name, n]) => Array.from({ length: n }, (_, i) => {
  const c = CHORDS[name] as [string, number[]][];
  return { section: name, inSection: i, of: n, chord: c[i % c.length] as [string, number[]] };
}));
// Un esecutore vero respira: i battiti rilevati non cadono mai in griglia perfetta.
export const beats = Array.from({ length: BARS * 4 + 1 }, (_, i) => i * BEAT + (i === 0 ? 0 : Math.sin(i * 0.7) * 0.004));
export const downbeats = beats.filter((_, i) => i % 4 === 0);

let seed = 7;
const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const hz = (m: number) => 440 * 2 ** ((m - 69) / 12);

type Buf = Float32Array;
function tonal(b: Buf, t: number, d: number, f: number, amp: number, o: { a?: number; r?: number; h?: number[]; pan?: number; vib?: number; decay?: number }): void {
  const s = Math.max(0, Math.round(t * SR)), n = Math.min(b.length / 2 - s, Math.round((d + (o.r ?? 0.05)) * SR));
  const h = o.h ?? [1, 0.4, 0.2], a = (o.a ?? 0.005) * SR, rel = (o.r ?? 0.05) * SR, body = d * SR;
  const L = amp * Math.cos(((o.pan ?? 0) + 1) * Math.PI / 4), R = amp * Math.sin(((o.pan ?? 0) + 1) * Math.PI / 4);
  const w = (2 * Math.PI * f) / SR, vib = o.vib ?? 0, k = o.decay ? 1 / (o.decay * SR) : 0;
  let ph = 0;
  for (let i = 0; i < n; i++) {
    ph += vib ? w * (1 + vib * Math.sin((i * 2 * Math.PI * 5.4) / SR)) : w;
    let env = i < a ? i / a : 1;
    if (k) env *= Math.exp(-i * k);
    if (i > body) env *= Math.max(0, 1 - (i - body) / rel) ** 2;
    let v = 0;
    for (let j = 0; j < h.length; j++) v += (h[j] as number) * Math.sin(ph * (j + 1));
    v *= env;
    b[(s + i) * 2] = (b[(s + i) * 2] as number) + v * L;
    b[(s + i) * 2 + 1] = (b[(s + i) * 2 + 1] as number) + v * R;
  }
}
function noise(b: Buf, t: number, d: number, amp: number, hp: number, pan = 0): void {
  const s = Math.max(0, Math.round(t * SR)), n = Math.min(b.length / 2 - s, Math.round(d * 5 * SR));
  let lp = 0;
  for (let i = 0; i < n; i++) {
    const x = rnd() * 2 - 1;
    lp += (x - lp) * hp;
    const v = (x - lp) * amp * Math.exp(-i / (d * SR));
    b[(s + i) * 2] = (b[(s + i) * 2] as number) + v * (1 - pan) * 0.7;
    b[(s + i) * 2 + 1] = (b[(s + i) * 2 + 1] as number) + v * (1 + pan) * 0.7;
  }
}
function kick(b: Buf, t: number, amp: number): void {
  const s = Math.round(t * SR), n = Math.min(b.length / 2 - s, SR * 0.35);
  let ph = 0;
  for (let i = 0; i < n; i++) {
    ph += (2 * Math.PI * (48 + 120 * Math.exp(-i / 900))) / SR;
    const v = Math.sin(ph) * amp * Math.exp(-i / 5200);
    b[(s + i) * 2] = (b[(s + i) * 2] as number) + v;
    b[(s + i) * 2 + 1] = (b[(s + i) * 2 + 1] as number) + v;
  }
}

const loud = (s: string) => (s === "Ritornello" ? 1 : s === "Ponte" ? 0.6 : s === "Strofa" ? 0.78 : 0.55);
const make: Record<string, (b: Buf) => void> = {
  drums(b) {
    bars.forEach((bar, i) => {
      if (bar.section === "Intro" || (bar.section === "Ponte" && bar.inSection < 4)) {
        if (bar.section === "Ponte") for (let k = 0; k < 4; k++) noise(b, i * BAR + k * BEAT, 0.02, 0.12, 0.7, 0.2);
        return;
      }
      const g = loud(bar.section), t = i * BAR;
      const fill = bar.inSection === bar.of - 1;
      for (const k of bar.section === "Ritornello" ? [0, 1.5, 2, 2.75] : [0, 1.75, 2.5]) kick(b, t + k * BEAT, 0.72 * g);
      for (const k of fill ? [1, 3, 3.25, 3.5, 3.75] : [1, 3]) {
        noise(b, t + k * BEAT, 0.055, 0.42 * g, 0.12);
        tonal(b, t + k * BEAT, 0.06, 185, 0.26 * g, { decay: 0.04, h: [1, 0.3] });
      }
      for (let k = 0; k < 8; k++) noise(b, t + k * BEAT * 0.5 + (k % 2) * 0.012, k === 7 ? 0.07 : 0.018, (k % 2 ? 0.1 : 0.17) * g, 0.8, 0.3);
      if (bar.inSection === 0) noise(b, t, 0.7, 0.32 * g, 0.6, -0.25);
    });
  },
  bass(b) {
    bars.forEach((bar, i) => {
      if (bar.section === "Intro") return;
      const root = (bar.chord[1][0] as number) - 12 - ((bar.chord[1][0] as number) > 56 ? 12 : 0);
      const g = 0.4 * (0.6 + 0.4 * loud(bar.section));
      const pat = bar.section === "Ponte" ? [[0, 3.6, 0]] : [[0, 0.9, 0], [1.5, 0.4, 0], [2, 0.8, 7], [3, 0.45, 12], [3.5, 0.4, 10]];
      for (const [at, len, up] of pat as [number, number, number][])
        tonal(b, i * BAR + at * BEAT, len * BEAT, hz(root + up), g, { h: [1, 0.5, 0.25, 0.1], decay: 1.1, a: 0.004 });
    });
  },
  vocals(b) {
    const scale = [69, 71, 72, 74, 76, 79, 81];
    let at = 2;
    bars.forEach((bar, i) => {
      if (bar.section === "Intro" || bar.section === "Finale" || i % 4 === 3) return;
      let t = i * BAR + (rnd() < 0.5 ? BEAT / 2 : 0);
      while (t < (i + 1) * BAR - BEAT * 0.4) {
        const d = BEAT * ([0.5, 0.5, 1, 0.75, 1.6][Math.floor(rnd() * 5)] as number);
        at = Math.max(0, Math.min(6, at + Math.round(rnd() * 4 - 2)));
        const g = (bar.section === "Ritornello" ? 0.36 : 0.22) * (0.55 + rnd() * 0.6);
        tonal(b, t, d * 0.82, hz((scale[at] as number) - (bar.section === "Strofa" ? 12 : 0)), g, { a: 0.03, r: 0.12, vib: 0.006, h: [1, 0.7, 0.9, 0.45, 0.2, 0.12] });
        if (rnd() < 0.4) noise(b, t - 0.03, 0.02, 0.07, 0.8);
        t += d + (rnd() < 0.18 ? BEAT * 0.5 : 0);
      }
    });
  },
  guitar(b) {
    bars.forEach((bar, i) => {
      const g = 0.075 + 0.06 * loud(bar.section);
      const steps = bar.section === "Ritornello" ? [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5] : [0, 0.75, 1.5, 2.25, 3];
      steps.forEach((s, k) => {
        const notes = bar.section === "Ritornello" ? bar.chord[1] : [bar.chord[1][k % 4] as number];
        notes.forEach((m, j) => tonal(b, i * BAR + s * BEAT + j * 0.009, BEAT * 0.5, hz(m + 12), g * (k % 2 ? 0.7 : 1), { decay: 0.35, h: [1, 0.6, 0.45, 0.3, 0.18, 0.1], pan: -0.45 }));
      });
    });
  },
  piano(b) {
    bars.forEach((bar, i) => {
      if (bar.section === "Strofa" && bar.inSection < 4) return;
      for (const s of bar.section === "Ponte" ? [0] : [0, 1.5, 2.5])
        bar.chord[1].forEach((m, j) => tonal(b, i * BAR + s * BEAT + j * 0.004, BEAT * (bar.section === "Ponte" ? 3.6 : 0.9), hz(m + 12), 0.1 * loud(bar.section), { decay: 0.9, h: [1, 0.35, 0.18, 0.08], pan: 0.3 }));
    });
  },
  other(b) {
    bars.forEach((bar, i) => {
      if (bar.section === "Strofa" && bar.inSection < 8) return;
      bar.chord[1].forEach((m, j) => tonal(b, i * BAR, BAR * 0.97, hz(m + 12), 0.055 * loud(bar.section) + 0.02, { a: 0.5, r: 0.5, vib: 0.002, h: [1, 0.5, 0.3, 0.2], pan: j % 2 ? 0.7 : -0.7 }));
    });
  },
};

function peaksOf(b: Buf): Buffer {
  const frames = b.length / 2, levels = [256, 1024, 4096, 16384];
  const n0 = Math.ceil(frames / 256);
  const mn = new Float32Array(n0).fill(1), mx = new Float32Array(n0).fill(-1), e = [0, 1, 2, 3].map(() => new Float64Array(n0));
  let l1 = 0, l2 = 0;
  for (let i = 0; i < frames; i++) {
    const k = i >> 8, L = b[i * 2] as number, R = b[i * 2 + 1] as number, v = (L + R) / 2;
    if (Math.min(L, R) < (mn[k] as number)) mn[k] = Math.min(L, R);
    if (Math.max(L, R) > (mx[k] as number)) mx[k] = Math.max(L, R);
    l1 += (v - l1) * 0.026; l2 += (v - l2) * 0.33;
    const hi = v - l2, mid = l2 - l1;
    (e[0] as Float64Array)[k]! += (L * L + R * R) / 2; (e[1] as Float64Array)[k]! += l1 * l1;
    (e[2] as Float64Array)[k]! += mid * mid; (e[3] as Float64Array)[k]! += hi * hi;
  }
  const head = Buffer.alloc(12 + levels.length * 8);
  head.write("OTPK", 0, "ascii"); head.writeUInt32LE(1, 4); head.writeUInt32LE(levels.length, 8);
  const parts: Buffer[] = [head];
  levels.forEach((f, li) => {
    const step = f / 256, n = Math.ceil(n0 / step), out = Buffer.alloc(n * 6);
    head.writeUInt32LE(f, 12 + li * 8); head.writeUInt32LE(n, 16 + li * 8);
    for (let i = 0; i < n; i++) {
      let a = 1, z = -1; const s = [0, 0, 0, 0]; let c = 0;
      for (let k = i * step; k < Math.min(n0, (i + 1) * step); k++, c++) {
        a = Math.min(a, mn[k] as number); z = Math.max(z, mx[k] as number);
        for (let q = 0; q < 4; q++) s[q]! += (e[q] as Float64Array)[k] as number;
      }
      out.writeInt8(Math.max(-127, Math.min(127, Math.round(a * 127))), i * 6);
      out.writeInt8(Math.max(-127, Math.min(127, Math.round(z * 127))), i * 6 + 1);
      s.forEach((x, q) => out.writeUInt8(Math.min(255, Math.round(Math.sqrt(x / (c * 256)) * 255)), i * 6 + 2 + q));
    }
    parts.push(out);
  });
  return Buffer.concat(parts);
}

export const stems = ["vocals", "drums", "bass", "guitar", "piano", "other"] as const;

function write(dir: string, id: string, b: Buf): void {
  let peak = 0;
  for (const v of b) peak = Math.max(peak, Math.abs(v));
  if (peak > 0.95) for (let i = 0; i < b.length; i++) b[i] = (b[i] as number) * (0.95 / peak);
  const tmp = join(dir, `${id}.tmp`), fd = openSync(tmp, "w");
  writeSync(fd, Buffer.from(b.buffer));
  closeSync(fd);
  writeFileSync(join(dir, `${id}.peaks`), peaksOf(b));
  renameSync(tmp, join(dir, `${id}.f32`));
}

/** Prepara gli asset (una volta sola) e restituisce la cartella. */
export function prepare(dir: string): void {
  mkdirSync(dir, { recursive: true });
  const frames = Math.round(DURATION * SR);
  if (stems.every((s) => existsSync(join(dir, `${s}.f32`))) && existsSync(join(dir, "mix.f32"))) return;
  const mix = new Float32Array(frames * 2);
  for (const s of stems) {
    const b = new Float32Array(frames * 2);
    (make[s] as (b: Buf) => void)(b);
    for (let i = 0; i < b.length; i++) mix[i]! += b[i] as number;
    write(dir, s, b);
    console.log(`  ${s} pronto`);
  }
  write(dir, "mix", mix);
}

export const overview = (dir: string, id: string, n = 200): number[] => {
  const p = readFileSync(join(dir, `${id}.peaks`));
  const count = p.readUInt32LE(12 + 3 * 8 + 4), at = p.length - count * 6;
  return Array.from({ length: n }, (_, i) => {
    const k = Math.floor((i / n) * count);
    return Math.min(1, ((p[at + k * 6 + 2] as number) / 255) * 2.6);
  });
};

/** Le note che suonerebbe uno strumento di accompagnamento sugli accordi del brano. */
export function accompaniment(kind: "pad" | "bass" | "arp" | "drums"): Note[] {
  const out: Note[] = [];
  const add = (pitch: number, start: number, duration: number, velocity: number) =>
    out.push({ id: `n_${out.length.toString(36)}`, pitch, start, duration, velocity });
  bars.forEach((bar, i) => {
    const t = i * BAR;
    if (kind === "pad") for (const m of bar.chord[1]) add(m, t, BAR * 0.96, 0.6 + (m % 3) * 0.08);
    else if (kind === "bass") add((bar.chord[1][0] as number) - 12, t, BAR * 0.9, 0.8);
    else if (kind === "arp") for (let k = 0; k < 8; k++) add((bar.chord[1][k % 4] as number) + (k > 3 ? 12 : 0), t + k * BEAT * 0.5, BEAT * 0.45, 0.55 + ((k * 7) % 5) * 0.08);
    else {
      for (const k of [0, 1.5, 2.5]) add(36, t + k * BEAT, 0.1, 0.9);
      for (const k of [1, 3]) add(38, t + k * BEAT, 0.1, 0.85);
      for (let k = 0; k < 8; k++) add(k === 7 ? 46 : 42, t + k * BEAT * 0.5, 0.08, k % 2 ? 0.45 : 0.7);
    }
  });
  return out;
}
