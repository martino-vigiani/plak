/** Accesso al motore audio: si carica a parte e nel frattempo la dashboard è già usabile. */
import type { AudioEngine } from "../engine/types.ts";
import { t } from "../i18n.ts";
import type { Project } from "../types.ts";
import { get, oops, set } from "../state/store.ts";

let engine: AudioEngine | null = null;
let parked = 0;
let loading: Promise<AudioEngine> | null = null;
let project: Project | null = null;
/** Le sole tracce da far sentire per un momento: lo sa il motore, il progetto resta com'è. */
let only: Set<string> | null = null;
const heard = (p: Project): Project => only ? { ...p, tracks: p.tracks.map((t) => ({ ...t, mute: !only?.has(t.id), solo: false })) } : p;

async function build(): Promise<AudioEngine> {
  if (import.meta.env.DEV && new URLSearchParams(location.search).has("silent")) return (await import("./fakeEngine.ts")).createFakeEngine();
  return (await import("../engine/index.ts")).createAudioEngine();
}
/** Senza motore non si finge di suonare: la riproduzione si ferma e un avviso resta finché non si ricarica. */
function broken(e: unknown): void {
  console.error(e);
  const why = e instanceof Error && e.name === "EngineFailure" ? e.message : t("The audio engine won’t start.");
  set({ playing: false, buffering: false, engineError: why });
}

export function loadEngine(): Promise<AudioEngine> {
  loading ??= build().then((e) => {
    engine = e;
    e.on("state", () => set({ playing: e.playing, buffering: e.buffering }));
    e.on("ended", () => set({ playing: false }));
    e.on("error", (d) => d instanceof Error && d.name === "EngineFailure" ? broken(d) : get().conn !== "offline" && oops(d instanceof Error ? d : typeof d === "string" ? d : t("The audio cut out")));
    if (project) e.setProject(heard(project));
    if (parked) e.seek(parked);
    applyLoop();
    return e;
  }).catch((e) => { loading = null; broken(e); throw e; });
  return loading;
}

export function setEngineProject(p: Project | null): void {
  if (p?.id !== project?.id) only = null;
  project = p;
  if (p) engine?.setProject(heard(p));
}
function applyLoop(): void {
  const { loop, looping } = get();
  engine?.setLoop(looping && loop ? loop : null);
}

export const player = {
  get position(): number { return engine ? engine.position : parked; },
  get playing(): boolean { return engine?.playing ?? false; },
  get engine(): AudioEngine | null { return engine; },
  async play(from?: number): Promise<void> {
    const e = await loadEngine();
    try { await e.resume(); } catch (x) { broken(x); throw x; }
    set({ engineError: null });
    const { project: p, looping, loop } = get();
    // Dalla fine si riparte dall'inizio; fuori dal loop si parte dal loop.
    const end = p?.duration ?? 0;
    let at = from ?? (end && e.position >= end - 0.05 ? 0 : undefined);
    if (looping && loop && ((at ?? e.position) < loop.start || (at ?? e.position) >= loop.end)) at = loop.start;
    e.play(at);
    set({ playing: true });
  },
  pause(): void { engine?.pause(); set({ playing: false }); },
  toggle(): void { if (player.playing) player.pause(); else void player.play().catch(() => {}); },
  seek(t: number): void {
    const s = Math.max(0, Math.min(t, Math.max(0, get().project?.duration ?? 0)));
    parked = s;
    engine?.seek(s);
  },
  setLoop(range: { start: number; end: number } | null, on = true): void {
    set({ loop: range, looping: !!range && on });
    applyLoop();
  },
  toggleLoop(): void {
    const { loop, looping, project: p, selection } = get();
    if (looping) return player.setLoop(loop, false);
    const r = selection ?? loop ?? (p?.duration ? { start: 0, end: p.duration } : null);
    if (r) player.setLoop({ start: r.start, end: r.end });
  },
  /** Un tratto e basta, anche fuori dal loop: chi lo chiede poi rimette il loop con `reloop`. */
  async stretch(from: number): Promise<void> {
    const e = await loadEngine();
    try { await e.resume(); } catch (x) { broken(x); throw x; }
    e.setLoop(null);
    e.play(from);
    set({ playing: true, engineError: null });
  },
  reloop: applyLoop,
  only(ids: string[] | null): void {
    if (!ids && !only) return;
    only = ids && new Set(ids);
    if (project) engine?.setProject(heard(project));
  },
  async audition(url: string, started?: () => void): Promise<void> {
    const e = await loadEngine();
    await e.resume();
    await e.audition(url, started);
  },
  stopAudition(): void { engine?.stopAudition(); },
};
