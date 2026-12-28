/**
 * Applica le operazioni del contratto a un progetto, senza mutarlo.
 * Serve per la risposta immediata: il server resta la fonte, e al suo ritorno il suo progetto vince.
 */
import type { AutomationPoint, Clip, Effect, Marker, Note, Project, Track } from "../types.ts";

export type NotePatch = Partial<Note> & { id: string };

export type Op =
  | { op: "project.update"; patch: Partial<Project> }
  | { op: "project.setTempo"; bpm: number }
  | { op: "project.transpose"; semitones: number }
  | { op: "marker.add"; marker: Marker }
  | { op: "marker.update"; markerId: string; patch: Partial<Pick<Marker, "start" | "end" | "text">> }
  | { op: "marker.remove"; markerId: string }
  | { op: "track.add"; track: Partial<Track> & { name: string; kind: Track["kind"] }; index?: number }
  | { op: "track.update"; trackId: string; patch: Partial<Track> }
  | { op: "track.remove"; trackId: string }
  | { op: "track.move"; trackId: string; index: number }
  | { op: "track.duplicate"; trackId: string }
  | { op: "clip.add"; trackId: string; clip: Partial<Clip> & { duration: number } }
  | { op: "clip.update"; trackId: string; clipId: string; patch: Partial<Clip> }
  | { op: "clip.remove"; trackId: string; clipId: string }
  | { op: "clip.split"; trackId: string; clipId: string; time: number }
  | { op: "clip.duplicate"; trackId: string; clipId: string; times: number; gap?: number }
  | { op: "notes.set"; trackId: string; clipId: string; notes: Note[] }
  | { op: "notes.edit"; trackId: string; clipId: string; add?: Note[]; update?: NotePatch[]; remove?: string[] }
  | { op: "effect.add"; target: string; effect: Effect; index?: number }
  | { op: "effect.update"; target: string; effectId: string; patch: Partial<Effect> }
  | { op: "effect.remove"; target: string; effectId: string }
  | { op: "effect.move"; target: string; effectId: string; index: number }
  | { op: "automation.set"; trackId: string; param: string; points: AutomationPoint[] }
  | { op: "master.update"; patch: Partial<Project["master"]> };

export const newId = (prefix: string): string => {
  const b = crypto.getRandomValues(new Uint8Array(5));
  return `${prefix}_${Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("")}`;
};

export const newClip = (c: Partial<Clip> & { duration: number }): Clip => ({
  id: newId("clip"), name: "", start: 0, offset: 0, gainDb: 0, fadeIn: 0, fadeOut: 0, muted: false,
  assetId: null, transpose: 0, stretch: 1, notes: null, renderAssetId: null, renderStatus: "ready", ...c,
});

export const newTrack = (t: Partial<Track> & { name: string; kind: Track["kind"] }): Track => ({
  id: newId("trk"), role: "other", color: "#111111", gainDb: 0, pan: 0, mute: false, solo: false,
  instrument: null, instrumentParams: {}, clips: [], effects: [], automation: {}, origin: "", ...t,
});

const mapTrack = (p: Project, id: string, f: (t: Track) => Track): Project => ({
  ...p, tracks: p.tracks.map((t) => (t.id === id ? f(t) : t)),
});
const mapClip = (p: Project, tid: string, cid: string, f: (c: Clip) => Clip): Project =>
  mapTrack(p, tid, (t) => ({ ...t, clips: t.clips.map((c) => (c.id === cid ? f(c) : c)) }));
const mapEffects = (p: Project, target: string, f: (e: Effect[]) => Effect[]): Project =>
  target === "master"
    ? { ...p, master: { ...p.master, effects: f(p.master.effects) } }
    : mapTrack(p, target, (t) => ({ ...t, effects: f(t.effects) }));
const insertAt = <T>(a: T[], x: T, i = a.length): T[] => [...a.slice(0, i), x, ...a.slice(i)];
const inTime = (l: Marker[]): Marker[] => [...l].sort((a, b) => a.start - b.start);
const pending = (c: Clip): Clip => ({ ...c, renderStatus: "pending" });

const EDGE = 0.01, SILENT = -80;
/** Volume automatizzato (dB) al secondo `t`; senza punti vale `base`. */
export function laneAt(points: AutomationPoint[] | undefined, t: number, base: number): number {
  if (!points?.length) return base;
  const i = points.findIndex((p) => p.time >= t), q = points[i], p = points[i - 1];
  if (!q) return points[points.length - 1]!.value;
  return p ? p.value + ((q.value - p.value) * (t - p.time)) / Math.max(1e-9, q.time - p.time) : q.value;
}
/** L'automazione di volume col tratto [a, b] cambiato di `by` dB (−Infinity = muto). Stessa regola di `slicing.lane` nel server:
 *  sulle parti a note si fa così invece di tagliare la clip, o le note tenute si spezzerebbero. */
export function laneRange(old: AutomationPoint[], base: number, a: number, b: number, by: number): AutomationPoint[] {
  const points = [...old].sort((p, q) => p.time - q.time), at = (t: number) => laneAt(points, t, base);
  const before = Math.max(0, a - EDGE), after = b + EDGE, val = (v: number) => (by === -Infinity ? -100 : v <= SILENT ? v : Math.min(24, v + by));
  return [
    ...points.filter((p) => p.time < before || p.time > after),
    ...(before < a ? [{ time: before, value: at(before) }] : []), { time: after, value: at(after) },
    { time: a, value: val(at(a)) }, ...points.filter((p) => p.time > a && p.time < b).map((p) => ({ ...p, value: val(p.value) })), { time: b, value: val(at(b)) },
  ].sort((p, q) => p.time - q.time);
}

export const splitClip = (c: Clip, time: number): [Clip, Clip] | null => {
  const cut = time - c.start;
  if (cut <= 0.005 || cut >= c.duration - 0.005) return null;
  const left: Clip = { ...c, duration: cut, fadeOut: 0, fadeIn: Math.min(c.fadeIn, cut) };
  const right: Clip = {
    ...c, id: newId("clip"), start: time, offset: c.offset + cut, duration: c.duration - cut,
    fadeIn: 0, fadeOut: Math.min(c.fadeOut, c.duration - cut),
  };
  if (c.notes) {
    const at = c.offset + cut;
    right.offset = 0;
    right.renderAssetId = null;
    right.notes = c.notes.filter((n) => n.start >= at - 1e-6).map((n) => ({ ...n, start: Math.max(0, n.start - at) }));
    left.notes = c.notes.filter((n) => n.start < at - 1e-6)
      .map((n) => (n.start + n.duration <= at ? n : { ...n, duration: at - n.start }));
  }
  return [left, right];
};

export function applyOp(p: Project, o: Op): Project {
  switch (o.op) {
    case "project.update": return { ...p, ...o.patch };
    case "project.setTempo": {
      const r = p.bpm / o.bpm;
      const t = (x: number) => x * r;
      return {
        ...p, bpm: o.bpm, duration: t(p.duration), beats: p.beats.map(t), downbeats: p.downbeats.map(t),
        chords: p.chords.map((c) => ({ ...c, start: t(c.start), end: t(c.end) })),
        sections: p.sections.map((c) => ({ ...c, start: t(c.start), end: t(c.end) })),
        markers: p.markers.map((m) => ({ ...m, start: t(m.start), end: m.end === null ? null : t(m.end) })),
      };
    }
    case "project.transpose": return p;
    case "marker.add": return { ...p, markers: inTime([...p.markers, o.marker]) };
    case "marker.update": return { ...p, markers: inTime(p.markers.map((m) => (m.id === o.markerId ? { ...m, ...o.patch } : m))) };
    case "marker.remove": return { ...p, markers: p.markers.filter((m) => m.id !== o.markerId) };
    case "track.add": return { ...p, tracks: insertAt(p.tracks, newTrack(o.track), o.index) };
    case "track.update": return mapTrack(p, o.trackId, (t) => {
      const next = { ...t, ...o.patch }, lane = t.automation.gainDb, by = next.gainDb - t.gainDb;
      return lane?.length && by ? { ...next, automation: { ...next.automation, gainDb: lane.map((x) => ({ ...x, value: x.value + by })) } } : next;
    });
    case "track.remove": return { ...p, tracks: p.tracks.filter((t) => t.id !== o.trackId) };
    case "track.move": {
      const t = p.tracks.find((x) => x.id === o.trackId);
      return t ? { ...p, tracks: insertAt(p.tracks.filter((x) => x !== t), t, o.index) } : p;
    }
    case "track.duplicate": {
      const i = p.tracks.findIndex((x) => x.id === o.trackId);
      const t = p.tracks[i];
      if (!t) return p;
      const copy: Track = {
        // The real name comes from the server (`predictable` leaves this op out): only the mock server gets here.
        ...t, id: newId("trk"), name: `${t.name} copy`,
        clips: t.clips.map((c) => ({ ...c, id: newId("clip") })),
        effects: t.effects.map((e) => ({ ...e, id: newId("fx") })),
      };
      return { ...p, tracks: insertAt(p.tracks, copy, i + 1) };
    }
    case "clip.add": return mapTrack(p, o.trackId, (t) => ({ ...t, clips: [...t.clips, newClip(o.clip)] }));
    case "clip.update": return mapClip(p, o.trackId, o.clipId, (c) => {
      const next = { ...c, ...o.patch };
      if (o.patch.stretch !== undefined && o.patch.stretch !== c.stretch) {
        const r = o.patch.stretch / c.stretch;
        if (o.patch.duration === undefined) next.duration = c.duration * r;
        if (o.patch.offset === undefined) next.offset = c.offset * r;
      }
      return next.transpose !== c.transpose || next.stretch !== c.stretch ? pending(next) : next;
    });
    case "clip.remove": return mapTrack(p, o.trackId, (t) => ({ ...t, clips: t.clips.filter((c) => c.id !== o.clipId) }));
    case "clip.split": return mapTrack(p, o.trackId, (t) => ({
      ...t, clips: t.clips.flatMap((c) => (c.id === o.clipId ? splitClip(c, o.time) ?? [c] : [c])),
    }));
    case "clip.duplicate": return mapTrack(p, o.trackId, (t) => {
      const c = t.clips.find((x) => x.id === o.clipId);
      if (!c) return t;
      const step = c.duration + (o.gap ?? 0);
      const copies = Array.from({ length: o.times }, (_, i) => ({ ...c, id: newId("clip"), start: c.start + step * (i + 1) }));
      return { ...t, clips: [...t.clips, ...copies] };
    });
    case "notes.set": return mapClip(p, o.trackId, o.clipId, (c) => pending({ ...c, notes: o.notes }));
    case "notes.edit": return mapClip(p, o.trackId, o.clipId, (c) => {
      const gone = new Set(o.remove);
      const patch = new Map(o.update?.map((n) => [n.id, n]));
      const kept = (c.notes ?? []).filter((n) => !gone.has(n.id)).map((n) => (patch.has(n.id) ? { ...n, ...patch.get(n.id) } : n));
      return pending({ ...c, notes: [...kept, ...(o.add ?? [])] });
    });
    case "effect.add": return mapEffects(p, o.target, (e) => insertAt(e, o.effect, o.index));
    case "effect.update": return mapEffects(p, o.target, (l) => l.map((e) => (e.id === o.effectId
      ? { ...e, ...o.patch, params: { ...e.params, ...o.patch.params } } : e)));
    case "effect.remove": return mapEffects(p, o.target, (l) => l.filter((e) => e.id !== o.effectId));
    case "effect.move": return mapEffects(p, o.target, (l) => {
      const e = l.find((x) => x.id === o.effectId);
      return e ? insertAt(l.filter((x) => x !== e), e, o.index) : l;
    });
    case "automation.set": return mapTrack(p, o.trackId, (t) => ({ ...t, automation: { ...t.automation, [o.param]: o.points } }));
    case "master.update": return { ...p, master: { ...p.master, ...o.patch } };
  }
}

export const contentEnd = (p: Pick<Project, "tracks">): number =>
  p.tracks.reduce((m, t) => t.clips.reduce((n, c) => Math.max(n, c.start + c.duration), m), 0);

export const applyOps = (p: Project, ops: Op[]): Project => {
  const next = ops.reduce(applyOp, p);
  return { ...next, duration: contentEnd(next) };
};

/** Operazioni il cui esito dipende dal server (id nuovi, resa): non si anticipano. */
export const predictable = (o: Op): boolean =>
  !["clip.split", "clip.duplicate", "track.duplicate", "project.setTempo", "project.transpose"].includes(o.op);

/** Mantiene i riferimenti vecchi dove il contenuto è uguale: così React ridisegna solo ciò che cambia. */
export function reconcile<T>(old: T, next: T): T {
  if (Object.is(old, next)) return old;
  if (typeof old !== "object" || typeof next !== "object" || old === null || next === null) return next;
  if (Array.isArray(next)) {
    if (!Array.isArray(old)) return next;
    const byId = typeof next[0] === "object" && next[0] && "id" in next[0]
      ? new Map((old as { id: string }[]).map((x) => [x.id, x])) : null;
    let same = old.length === next.length;
    const out = next.map((x, i) => {
      const prev = byId ? byId.get((x as { id: string }).id) : (old as unknown[])[i];
      const r = prev === undefined ? x : reconcile(prev as unknown, x);
      if (r !== (old as unknown[])[i]) same = false;
      return r;
    });
    return (same ? old : out) as T;
  }
  const a = old as Record<string, unknown>, b = next as Record<string, unknown>;
  const keys = Object.keys(b);
  let same = keys.length === Object.keys(a).length;
  const out: Record<string, unknown> = {};
  for (const k of keys) {
    out[k] = k in a ? reconcile(a[k], b[k]) : b[k];
    if (out[k] !== a[k]) same = false;
  }
  return (same ? old : out) as T;
}
