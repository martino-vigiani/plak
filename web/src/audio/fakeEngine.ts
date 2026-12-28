/** Motore finto, solo in sviluppo e solo con `?silent`: l'orologio e i livelli letti dai picchi, nessun suono. */
import type { AudioEngine, Meter } from "../engine/types.ts";
import { rmsAt } from "../model/peaks.ts";
import { peaksNow } from "./peaksCache.ts";
import { playableAsset, type Project } from "../types.ts";

export function createFakeEngine(): AudioEngine {
  let project: Project | null = null, playing = false, at = 0, since = 0;
  let loop: { start: number; end: number } | null = null;
  const live = new Map<string, number | boolean>();
  const cbs = new Map<string, Set<(d?: unknown) => void>>();
  const fire = (e: string) => cbs.get(e)?.forEach((f) => f());
  const position = (): number => {
    if (!playing) return at;
    let p = at + (performance.now() - since) / 1000;
    if (loop && p >= loop.end && at < loop.end) p = loop.start + ((p - loop.start) % (loop.end - loop.start));
    const end = project?.duration ?? 0;
    if (!loop && end && p >= end) { playing = false; at = end; queueMicrotask(() => { fire("ended"); fire("state"); }); return end; }
    return p;
  };
  const jump = (p: number) => { at = p; since = performance.now(); };
  const level = (id: string): number => {
    const t = project?.tracks.find((x) => x.id === id);
    if (!t || !playing) return 0;
    const solo = project?.tracks.some((x) => x.solo);
    if (t.mute || (solo && !t.solo)) return 0;
    const p = position(), db = (live.get(`${id}.gainDb`) as number | undefined) ?? t.gainDb;
    let v = 0;
    for (const c of t.clips) {
      const a = playableAsset(c), pk = a ? peaksNow(a) : null;
      if (pk && p >= c.start && p < c.start + c.duration) v = Math.max(v, rmsAt(pk, p - c.start + c.offset));
    }
    return v * 10 ** (db / 20);
  };
  const audio = new Audio();
  return {
    resume: async () => {},
    setProject(p) { project = p; live.clear(); },
    play(from) { jump(from ?? position()); playing = true; fire("state"); },
    pause() { at = position(); playing = false; fire("state"); },
    seek(s) { jump(s); },
    setLoop(r) { const p = position(); loop = r; jump(p); },
    setTrackParam(id, k, v) { live.set(`${id}.${k}`, v); },
    setEffectParam() {}, setMasterGain() {},
    get position() { return position(); },
    get playing() { return playing; },
    buffering: false,
    trackMeter(id): Meter { const v = level(id); return { peakL: v * 1.6, peakR: v * 1.6, rms: v }; },
    masterMeter() {
      const v = Math.min(1, Math.sqrt((project?.tracks ?? []).reduce((s, t) => s + level(t.id) ** 2, 0)));
      return { peakL: Math.min(0.89, v * 2), peakR: Math.min(0.89, v * 1.9), rms: v, gainReductionDb: 0 };
    },
    spectrum(out) { out.fill(0); },
    async audition(url, started) {
      audio.src = url;
      await audio.play().then(() => { started?.(); return new Promise((end) => { audio.onended = audio.onpause = end; }); }, () => {});
    },
    stopAudition() { audio.pause(); },
    on(e, cb) { const s = cbs.get(e) ?? new Set(); s.add(cb); cbs.set(e, s); return () => s.delete(cb); },
  };
}
