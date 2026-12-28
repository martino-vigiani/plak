/** Le azioni dell'utente: ogni pulsante, menu, scorciatoia e comando di ⌘K passa di qui. */
import { player } from "../audio/player.ts";
import { snapTime } from "../model/grid.ts";
import { laneRange, newClip, newId, splitClip, type Op } from "../model/ops.ts";
import type { Clip, ProjectSummary, SavedTrack, Track } from "../types.ts";
import { view } from "../timeline/view.ts";
import { api } from "./api.ts";
import { get, oops, set, toast, trackById, type Panel, type Selection } from "./store.ts";
import { commit, doomed, openProject, refreshProjects, refreshSaved } from "./sync.ts";

export const selectTrack = (id: string | null, panel: Panel = id ? "track" : null): void =>
  set((s) => ({ track: id, clips: s.track === id ? s.clips : [], selection: null, panel }));

export const updateTrack = (t: Track, patch: Partial<Track>, label: string, undo?: string): Promise<void> =>
  commit([{ op: "track.update", trackId: t.id, patch },
    // Le clip che portano il nome della traccia lo cambiano con lei.
    ...(patch.name ? t.clips.filter((c) => c.name === t.name).map((c) => ({ op: "clip.update" as const, trackId: t.id, clipId: c.id, patch: { name: patch.name as string } })) : [])], label, undo ? { undo } : {});

export const toggleMute = (t: Track): void => {
  player.engine?.setTrackParam(t.id, "mute", !t.mute);
  void updateTrack(t, { mute: !t.mute }, t.mute ? `${t.name}: di nuovo in ascolto` : `${t.name}: muto`);
};
export const toggleSolo = (t: Track): void => {
  player.engine?.setTrackParam(t.id, "solo", !t.solo);
  void updateTrack(t, { solo: !t.solo }, t.solo ? `${t.name}: fine del solo` : `${t.name}: solo`);
};
export const removeTrack = (t: Track): void => void commit([{ op: "track.remove", trackId: t.id }], `Eliminata ${t.name}`, { undo: `«${t.name}» eliminata` });
export const duplicateTrack = (t: Track): void => void commit([{ op: "track.duplicate", trackId: t.id }], `Duplicata ${t.name}`);
export const moveTrack = (t: Track, by: number): void => moveTrackTo(t, (get().project?.tracks ?? []).findIndex((x) => x.id === t.id) + by);
export const moveTrackTo = (t: Track, index: number): void => {
  const list = get().project?.tracks ?? [], i = list.findIndex((x) => x.id === t.id), to = Math.max(0, Math.min(list.length - 1, index));
  if (i >= 0 && to !== i) void commit([{ op: "track.move", trackId: t.id, index: to }], `Spostata ${t.name}`);
};

// --- salvati ------------------------------------------------------------------------
export const savedOf = (list: SavedTrack[] | null, projectId: string | null, t: Track): SavedTrack | undefined => list?.find((s) => s.trackId === t.id && s.projectId === projectId);
export async function toggleSaved(t: Track): Promise<void> {
  const id = get().projectId, old = savedOf(get().saved, id, t);
  if (!id) return;
  try {
    if (old) await api.unsave(old.id); else await api.save(id, t.id);
    await refreshSaved();
    if (old) unsaved(old); else toast(`«${t.name}» è tra i salvati`, { ms: 4000 });
  } catch (e) { oops(e); }
}
export const unsaved = (s: SavedTrack): void => toast(`«${s.name}» ${s.pieces ? "tolto" : "tolta"} dai salvati`, { action: { label: "Annulla", run: () => void api.keepAgain(s.id).then(refreshSaved, oops) } });

const DRUMS = ["drums", "kick", "snare", "toms", "hihat", "cymbals"];
export const hasSheet = (t: Track): boolean => (t.kind === "midi" ? !DRUMS.includes(t.role) : t.role === "piano");
/** Un audio melodico che può averne dentro più d'uno: «Altro», o un pianoforte che non è solo un pianoforte. */
export const divisible = (t: Track): boolean => t.kind === "audio" && ["other", "piano", "guitar"].includes(t.role);
/** Lo spartito di una traccia. Da un audio si ricavano prima le note, e si apre quando ci sono. */
export async function openSheet(t: Track): Promise<void> {
  const made = t.kind === "midi" ? t : get().project?.tracks.find((x) => x.kind === "midi" && x.origin === `trascrizione di ${t.name}`);
  if (made) { set({ sheet: made.id, dialog: "sheet" }); return; }
  const id = await run("transcribe", { trackId: t.id });
  if (id) { set({ sheet: id }); toast(`Ricavo le note di «${t.name}», poi si apre lo spartito`); }
}
/** Riprende un salvato nel progetto aperto: solo il suono (su `onto` o una traccia nuova) o tutta la parte. Di un insieme, un pezzo o tutti. */
export async function useSaved(s: SavedTrack, how: "copy" | "sound", more: { onto?: string; fromTrack?: string; at?: number } = {}): Promise<void> {
  const id = get().projectId;
  if (!id) return;
  try { const { trackId } = await api.useSaved(id, s.id, how, more); set({ track: trackId, panel: "track" }); } catch (e) { oops(e); }
}

// --- clip ---------------------------------------------------------------------------
interface Found { track: Track; clip: Clip }
export function pickedClips(): Found[] {
  const { project, clips } = get();
  return project?.tracks.flatMap((track) => track.clips.filter((c) => clips.includes(c.id)).map((clip) => ({ track, clip }))) ?? [];
}
const n = (k: number, one: string, many: string) => (k === 1 ? one : `${k} ${many}`);

export function deletePicked(): void {
  const { selection } = get();
  if (selection) return deleteRange(selection);
  const list = pickedClips();
  if (!list.length) return;
  void commit(list.map(({ track, clip }) => ({ op: "clip.remove", trackId: track.id, clipId: clip.id })), n(list.length, "Clip eliminata", "clip eliminate"), {
    undo: n(list.length, "Clip eliminata", "clip eliminate"),
  });
  set({ clips: [] });
}

/** Toglie un intervallo di tempo, lasciando il vuoto al suo posto. */
export function deleteRange(sel: Selection): void {
  const p = get().project;
  if (!p) return;
  const ops: Op[] = [];
  for (const t of p.tracks) if (sel.tracks.includes(t.id)) for (const c of t.clips) {
    const end = c.start + c.duration;
    if (end <= sel.start + 1e-3 || c.start >= sel.end - 1e-3) continue;
    const at = { trackId: t.id, clipId: c.id };
    const left = c.start < sel.start - 0.005, right = end > sel.end + 0.005;
    if (!left && !right) { ops.push({ op: "clip.remove", ...at }); continue; }
    if (!left) { ops.push({ op: "clip.update", ...at, patch: { start: sel.end, offset: c.offset + sel.end - c.start, duration: end - sel.end, fadeIn: 0 } }); continue; }
    if (right) { const r = splitClip(c, sel.end)?.[1]; if (r) ops.push({ op: "clip.add", trackId: t.id, clip: r }); }
    ops.push({ op: "clip.update", ...at, patch: { duration: sel.start - c.start, fadeOut: 0 } });
  }
  set({ selection: null });
  if (ops.length) void commit(ops, "Intervallo eliminato", { undo: "Intervallo eliminato" });
}

/** Volume solo nell'intervallo scelto (−Infinity = silenzio). Nell'audio il pezzo diventa una clip a sé; nelle parti a note cambia
 *  l'automazione, così le note tenute restano intere. L'intervallo resta scelto, si può ripetere. */
function changeRange(sel: Selection, by: number, label: string): void {
  const edit = by === -Infinity ? (): Partial<Clip> => ({ muted: true }) : louder(by);
  const p = get().project, ops: Op[] = [];
  for (const t of p?.tracks ?? []) if (sel.tracks.includes(t.id) && t.kind === "midi") {
    if (t.clips.some((c) => c.start + c.duration > sel.start + 0.01 && c.start < sel.end - 0.01))
      ops.push({ op: "automation.set", trackId: t.id, param: "gainDb", points: laneRange(t.automation.gainDb ?? [], t.gainDb, sel.start, sel.end, by) });
  } else if (sel.tracks.includes(t.id)) for (const c of t.clips) {
    if (c.start + c.duration <= sel.start + 0.01 || c.start >= sel.end - 0.01) continue;
    const at = { trackId: t.id, clipId: c.id };
    const [rest, right] = splitClip(c, sel.end) ?? [c, null], [left, mid] = splitClip(rest, sel.start) ?? [null, rest];
    if (right) ops.push({ op: "clip.add", trackId: t.id, clip: right });
    const own = left ?? mid, cut = own.duration !== c.duration ? { duration: own.duration, fadeIn: own.fadeIn, fadeOut: own.fadeOut, ...(c.notes && { notes: own.notes }) } : {};
    if (left) ops.push({ op: "clip.add", trackId: t.id, clip: { ...mid, ...edit(mid) } }, { op: "clip.update", ...at, patch: cut });
    else ops.push({ op: "clip.update", ...at, patch: { ...cut, ...edit(mid) } });
  }
  if (ops.length) void commit(ops, label);
}
const louder = (by: number) => (c: Clip): Partial<Clip> => ({ gainDb: Math.max(-60, Math.min(24, Math.round((c.gainDb + by) * 10) / 10)) });
export const rangeVolume = (sel: Selection, by: number): void => changeRange(sel, by, by === -Infinity ? "Silenzio in un tratto" : by < 0 ? "Più piano in un tratto" : "Più forte in un tratto");
export function clipVolume(by: number): void {
  const list = pickedClips();
  if (list.length) void commit(list.map(({ track, clip }) => ({ op: "clip.update", trackId: track.id, clipId: clip.id, patch: louder(by)(clip) })), by < 0 ? "Clip più piano" : "Clip più forte");
}

export function splitAt(time: number, only?: Found[]): void {
  const { project, track, selection } = get();
  if (!project) return;
  const inside = (c: Clip, t: number) => t > c.start + 0.01 && t < c.start + c.duration - 0.01;
  if (selection && !only) {
    const ops: Op[] = [];
    for (const t of project.tracks) if (selection.tracks.includes(t.id)) for (const c of t.clips) {
      // Si taglia da destra: l'id della clip resta alla parte sinistra.
      for (const at of [selection.end, selection.start]) if (inside(c, at)) ops.push({ op: "clip.split", trackId: t.id, clipId: c.id, time: at });
    }
    if (ops.length) void commit(ops, "Tagliato ai bordi");
    return;
  }
  const t = trackById(project, track);
  const picked = only ?? pickedClips().filter((f) => inside(f.clip, time));
  const list = picked.length ? picked : t ? t.clips.filter((c) => inside(c, time)).map((clip) => ({ track: t, clip })) : [];
  const ops: Op[] = list.filter((f) => inside(f.clip, time)).map((f) => ({ op: "clip.split", trackId: f.track.id, clipId: f.clip.id, time }));
  if (ops.length) void commit(ops, "Tagliata");
}

export function duplicatePicked(): void {
  const list = pickedClips();
  if (!list.length) { const t = trackById(get().project, get().track); if (t) duplicateTrack(t); return; }
  const start = Math.min(...list.map((f) => f.clip.start)), end = Math.max(...list.map((f) => f.clip.start + f.clip.duration));
  const step = snapTime(view.grid, end, view.grid.perBar) - start;
  const by = step >= end - start - 0.05 ? step : end - start;
  const copies = list.map((f) => ({ trackId: f.track.id, clip: { ...f.clip, id: newId("clip"), start: f.clip.start + by } }));
  void commit(copies.map((c) => ({ op: "clip.add", ...c })), n(list.length, "Clip duplicata", "clip duplicate"));
  set({ clips: copies.map((c) => c.clip.id) });
}

/** Sposta le clip scelte di un battito o di una battuta. */
export function nudge(beats: number): void {
  const list = pickedClips();
  if (!list.length) return;
  const first = Math.min(...list.map((f) => f.clip.start)), g = view.grid;
  const by = Math.max(-first, g.beat(g.at(first) + beats) - first);
  void commit(list.map((f) => ({ op: "clip.update", trackId: f.track.id, clipId: f.clip.id, patch: { start: f.clip.start + by } })), n(list.length, "Clip spostata", "clip spostate"));
}

export function selectAll(): void {
  const p = get().project;
  if (p) set({ clips: p.tracks.flatMap((t) => t.clips.map((c) => c.id)), selection: null });
}

export function loopSelection(): void {
  const { selection } = get();
  if (selection) { player.setLoop({ start: selection.start, end: selection.end }); set({ selection: null }); return; }
  const list = pickedClips();
  if (list.length && !get().looping) {
    player.setLoop({ start: Math.min(...list.map((f) => f.clip.start)), end: Math.max(...list.map((f) => f.clip.start + f.clip.duration)) });
    return;
  }
  player.toggleLoop();
}

export function bar(by: number): void {
  const g = view.grid, b = (g.at(player.position) - g.origin) / g.perBar;
  const to = by < 0 ? Math.ceil(b - 0.12) - 1 : Math.floor(b + 0.001) + 1;
  const t = Math.max(0, g.beat(to * g.perBar + g.origin));
  player.seek(t);
  view.reveal(t);
  view.wake();
}

// --- lavori ---------------------------------------------------------------------------
export async function run(type: string, params: object): Promise<string | null> {
  try {
    const j = await api.job(type, get().projectId, params);
    set((s) => ({ jobs: { ...s.jobs, [j.id]: s.jobs[j.id] ?? j } }));
    return j.id;
  } catch (e) { oops(e); return null; }
}

export async function newProject(name = "Senza titolo"): Promise<string | null> {
  try { const p = await api.create(name); await openProject(p.id); return p.id; } catch (e) { oops(e); return null; }
}

let left: { t0: number; pps: number; whole: boolean; opened: number } | null = null;
/** Apre le note al posto della traccia; se sono troppo fitte per scriverci, avvicina la vista attorno ad `at`. */
export function openNotes(t: Track, clip = t.clips[0], at?: number): void {
  if (t.kind !== "midi") return;
  if (!clip) {
    const g = view.grid, c = newClip({ start: 0, duration: g.beat(g.origin + g.perBar * 8), notes: [] });
    void commit([{ op: "clip.add", trackId: t.id, clip: c }], "Clip nuova");
    clip = c;
  }
  // Su telefono il foglio dei controlli coprirebbe le note.
  const beside = get().panel === "track" && !matchMedia("(max-width: 760px)").matches;
  set({ roll: { trackId: t.id, clipId: clip.id }, track: t.id, panel: beside ? "track" : null, clips: [] });
  const g = view.grid, near = Math.max(clip.start, Math.min(clip.start + clip.duration, at ?? (clip.notes?.length ? view.time(view.width / 2) : clip.start)));
  const beat = Math.floor((g.at(near) - g.origin) / g.perBar) * g.perBar + g.origin;
  if ((g.beat(beat + 1) - g.beat(beat)) * view.pps < 22) {
    const t0 = view.t0, pps = view.pps, whole = view.whole;
    view.fit({ start: Math.max(0, g.beat(beat - 2 * g.perBar)), end: g.beat(beat + 6 * g.perBar) });
    left = { t0, pps, whole, opened: view.pps };
  } else left = null;
  view.touch();
}
export const closeNotes = (): void => {
  set({ roll: null });
  if (left && view.pps === left.opened) { if (left.whole) view.fit(); else view.restore(left.t0, left.pps); }
  left = null;
  view.touch();
};

/** Si toglie subito dalla vista e si elimina davvero solo quando l'avviso «Annulla» è passato. */
export function removeProject(p: ProjectSummary): void {
  const wait = 6000;
  doomed.add(p.id);
  set((s) => ({ projects: s.projects?.filter((x) => x.id !== p.id) ?? null }));
  const t = setTimeout(() => void api.remove(p.id).catch(oops).finally(() => doomed.delete(p.id)), wait);
  const kids = get().projects?.filter((x) => x.parent?.id === p.id).length ?? 0;
  toast(`«${p.name}» ${p.parent ? "eliminata" : "eliminato"}${kids ? `. ${kids === 1 ? "La sua variante resta" : `Le sue ${kids} varianti restano`}` : ""}`, { ms: wait - 300, action: { label: "Annulla", run: () => { clearTimeout(t); doomed.delete(p.id); void refreshProjects(); } } });
}
