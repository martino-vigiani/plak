import { useEffect, useRef } from "react";
import { tone } from "../model/color.ts";
import { useStore } from "../state/store.ts";

/**
 * La riga del silenzio. Piatta quando non c'è niente; si apre in un'onda quando il link è buono;
 * durante l'import si riempie con l'avanzamento vero e si divide nelle sue voci mentre vengono separate.
 */
export const STEMS = ["#FF5A5F", "#0A0A0A", "#3B5BFF", "#F59E0B", "#10B981", "#8B5CF6"];
const N = 220;
const still = matchMedia("(prefers-reduced-motion: reduce)");

const hash = (s: string): number => { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };
function shapes(seed: number): Float32Array[] {
  let x = seed || 1;
  const rnd = () => ((x = Math.imul(x, 48271) % 2147483647), Math.abs(x) / 2147483647);
  return STEMS.map((_, k) => {
    const a = new Float32Array(N), p1 = rnd() * 6, p2 = rnd() * 6;
    let env = 0.5, want = 0.5;
    for (let i = 0; i < N; i++) {
      if (i % (9 + k * 2) === 0) want = 0.18 + rnd() * 0.82;
      env += (want - env) * 0.16;
      const beat = k === 1 ? (i % 6 === 0 ? 1 : 0.32) : 0.55 + 0.45 * rnd();
      const song = 0.5 + 0.5 * Math.sin((i / N) * Math.PI) + 0.15 * Math.sin(i * 0.11 + p1) + 0.1 * Math.sin(i * 0.05 + p2);
      a[i] = Math.max(0.05, Math.min(1, env * beat * song));
    }
    return a;
  });
}

/** `voices`: le voci in cui si divide, `from`: a che punto comincia a dividersi (prima è una riga sola). */
export function Line(p: { seed: string; open: boolean; progress: number | null; pulse?: number; voices?: string[]; from?: number }) {
  const voices = p.voices ?? STEMS, first = p.from ?? 0.3;
  const ref = useRef<HTMLCanvasElement>(null);
  const dark = useStore((s) => s.dark);
  const now = useRef(p);
  now.current = p;
  const wake = useRef(() => {});
  useEffect(() => {
    const canvas = ref.current, c = canvas?.getContext("2d");
    if (!canvas || !c) return;
    const waves = shapes(hash(p.seed || "plak"));
    let raf = 0, last = 0, bloom = 0, split = 0, fill = 0, ripple = 0, seen = now.current.pulse ?? 0, w = 0, h = 0;
    const d = Math.min(3, devicePixelRatio || 1);
    const size = () => { w = canvas.clientWidth; h = canvas.clientHeight; canvas.width = w * d; canvas.height = h * d; go(); };
    const ink = tone("#0A0A0A", dark).css, colors = voices.map((s) => tone(s, dark).css), many = colors.length, each = (0.99 - first) / many;
    const near = (a: number, b: number, k: number) => (Math.abs(a - b) < 0.002 ? b : a + (b - a) * k);
    const draw = (t: number) => {
      raf = 0;
      const dt = Math.min(50, t - last) / 1000; last = t;
      const { open, progress, pulse = 0 } = now.current;
      if (pulse !== seen) { seen = pulse; ripple = 1; }
      const k = still.matches ? 1 : 1 - Math.exp(-dt * 9), slow = still.matches ? 1 : 1 - Math.exp(-dt * 3.2);
      const busy = progress !== null;
      const goalBloom = open || busy ? 1 : 0, goalSplit = busy && (progress ?? 0) >= first ? 1 : 0, goalFill = busy ? (progress ?? 0) : 0;
      bloom = near(bloom, goalBloom, k); split = near(split, goalSplit, slow); fill = near(fill, goalFill, k);
      ripple = still.matches ? 0 : near(ripple, 0, 1 - Math.exp(-dt * 6));
      c.setTransform(d, 0, 0, d, 0, 0);
      c.clearRect(0, 0, w, h);
      const mid = h / 2, step = w / N, bw = Math.max(1.5, Math.min(3, step * 0.62)), gap = h / (many + 0.4);
      const lane = (k6: number, y: number, amp: number, color: string, shown: number, faint: number) => {
        const a = waves[k6] as Float32Array;
        for (const pass of [0, 1]) {
          c.beginPath();
          for (let i = 0; i < N; i++) {
            const u = i / N;
            if ((u <= shown) !== (pass === 1)) continue;
            const rip = ripple * Math.sin(u * 46 - t / 70) * Math.exp(-((u - 0.16) ** 2) * 26) * 7;
            const v = Math.max(0.75, (a[i] as number) * amp * bloom + Math.abs(rip) * (1 - bloom));
            c.roundRect(i * step, y - v, bw, v * 2, bw / 2);
          }
          c.fillStyle = color; c.globalAlpha = pass ? 1 : faint;
          c.fill();
        }
        c.globalAlpha = 1;
      };
      if (split < 0.01) {
        const shown = busy ? fill / Math.max(0.01, first) : 1;
        lane(0, mid, mid * 0.86, ink, shown, bloom > 0.02 ? 0.16 : 0.4);
        if (!busy && bloom < 0.02) { /* a riposo resta solo la riga */ }
      } else {
        for (let i = 0; i < many; i++) {
          const from = first + i * each;
          const shown = Math.max(0, Math.min(1, (fill - from) / each));
          lane(i, mid + (i - (many - 1) / 2) * gap * split, (mid * 0.86) * (1 - split) + gap * 0.46 * split, colors[i] as string, shown, 0.18);
        }
      }
      if (bloom !== goalBloom || split !== goalSplit || fill !== goalFill || ripple > 0.004) go();
    };
    const go = () => { if (!raf) { raf = requestAnimationFrame(draw); } };
    wake.current = go;
    const ro = new ResizeObserver(size);
    ro.observe(canvas);
    return () => { ro.disconnect(); cancelAnimationFrame(raf); };
  }, [p.seed, dark, voices.join(), first]);
  useEffect(() => wake.current(), [p.open, p.progress, p.pulse]);
  return <canvas ref={ref} className="line-canvas" aria-hidden />;
}
