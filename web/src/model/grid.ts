/** Griglia musicale: usa i battiti rilevati, o quella regolare dai bpm se non ce ne sono. */
import type { Project } from "../types.ts";

export interface Grid {
  /** istante del battito i, anche fuori dai battiti rilevati */
  beat(i: number): number;
  /** battito, frazionario, all'istante t */
  at(t: number): number;
  /** indice del battito da cui parte la battuta 1 */
  origin: number;
  perBar: number;
}

export function makeGrid(p: Pick<Project, "bpm" | "beats" | "downbeats" | "timeSignature">): Grid {
  const perBar = p.timeSignature[0] || 4;
  const step = 60 / (p.bpm || 120);
  const b = p.beats;
  const n = b.length;
  if (n < 2) return { beat: (i) => i * step, at: (t) => t / step, origin: 0, perBar };
  const first = b[0] as number, last = b[n - 1] as number;
  const down = p.downbeats[0];
  let origin = 0;
  if (down !== undefined) {
    let best = Infinity;
    for (let i = 0; i < Math.min(n, perBar * 2); i++) {
      const d = Math.abs((b[i] as number) - down);
      if (d < best) { best = d; origin = i; }
    }
  }
  return {
    perBar, origin,
    beat(i) {
      if (i < 0) return first + i * step;
      if (i >= n - 1) return last + (i - (n - 1)) * step;
      const k = Math.floor(i), f = i - k;
      const a = b[k] as number;
      return f === 0 ? a : a + ((b[k + 1] as number) - a) * f;
    },
    at(t) {
      if (t <= first) return (t - first) / step;
      if (t >= last) return n - 1 + (t - last) / step;
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) {
        const m = (lo + hi) >> 1;
        if ((b[m] as number) <= t) lo = m; else hi = m;
      }
      const a = b[lo] as number;
      return lo + (t - a) / ((b[hi] as number) - a);
    },
  };
}

/** Aggancia alla suddivisione più vicina. `div` in battiti: 4 = battuta, 1 = battito, 0.25 = sedicesimo. */
export function snapTime(g: Grid, t: number, div: number): number {
  if (div <= 0) return Math.max(0, t);
  const b = g.at(t) - g.origin;
  return Math.max(0, g.beat(g.origin + Math.round(b / div) * div));
}

export function floorTime(g: Grid, t: number, div: number): number {
  if (div <= 0) return Math.max(0, t);
  return Math.max(0, g.beat(g.origin + Math.floor((g.at(t) - g.origin) / div + 1e-6) * div));
}

/** Battuta e battito (da 1) all'istante t. */
export function barBeat(g: Grid, t: number): { bar: number; beat: number } {
  const b = Math.floor(g.at(t) - g.origin + 1e-4);
  const bar = Math.floor(b / g.perBar);
  return { bar: bar + 1, beat: b - bar * g.perBar + 1 };
}
