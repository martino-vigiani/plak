/** Server finto: HTTP e WS del contratto con dati realistici. Si lancia con `npm run mock` (porta PLAK_PORT, 5189). */
import { createReadStream, readFileSync, statSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { WebSocketServer, type WebSocket } from "ws";
import { roleColor } from "../src/model/color.ts";
import { applyOps, newClip, newId, newTrack, type Op } from "../src/model/ops.ts";
import type { Job, Note, Project, Track } from "../src/types.ts";
import { instruments } from "./instruments.ts";
import * as song from "./song.ts";

const PORT = Number(process.env.PLAK_PORT ?? 5189);
const DIR = join(tmpdir(), "plak-mock-v2");
console.log("Preparing the test audio…");
song.prepare(DIR);

const NAMES: Record<string, string> = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other" };
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

// --- progetti -----------------------------------------------------------------
const projects = new Map<string, Project>();
const undoStack = new Map<string, Project[]>(), redoStack = new Map<string, Project[]>();
const log = new Map<string, { revision: number; label: string; author: string; time: number }[]>();

const blank = (name: string, over: Partial<Project> = {}): Project => ({
  id: newId("prj"), name, created: Date.now() / 1000, updated: Date.now() / 1000, revision: 0, bpm: 120, timeSignature: [4, 4], key: "",
  duration: 0, beats: [], downbeats: [], chords: [], sections: [], markers: [], source: { url: null, title: "", artist: "", thumbnail: null },
  master: { gainDb: 0, effects: [], limiter: true, ceilingDb: -1 }, tracks: [], ...over,
});
const analysis = (): Partial<Project> => {
  let bar = 0;
  const at = (b: number) => song.downbeats[b] ?? song.DURATION;
  return {
    bpm: song.BPM, key: "A minor", beats: song.beats, downbeats: song.downbeats,
    sections: song.sections.map(([label, n]) => ({ label, start: at(bar), end: at((bar += n)) })),
    chords: song.bars.map((b, i) => ({ name: b.chord[0], start: at(i), end: at(i + 1) })),
  };
};
const audioTrack = (role: string, name = NAMES[role] ?? role, over: Partial<Track> = {}): Track => newTrack({
  name, kind: "audio", role: role as Track["role"], color: roleColor(role), origin: "separation",
  clips: [newClip({ assetId: role, duration: song.DURATION })], ...over,
});
const midiTrack = (name: string, notes: Note[], over: Partial<Track> = {}): Track => newTrack({
  name, kind: "midi", role: "pad", color: "#EC4899", instrument: "synth.warm-pad", origin: "accompaniment",
  clips: [newClip({ notes, duration: song.DURATION, renderAssetId: "other", assetId: null })], ...over,
});
const put = (p: Project): Project => {
  p.duration = p.tracks.reduce((m, t) => t.clips.reduce((n, c) => Math.max(n, c.start + c.duration), m), 0);
  projects.set(p.id, p);
  log.set(p.id, []);
  return p;
};

const main = put(blank("Windows on the harbor", {
  id: "prj_demo", ...analysis(), updated: Date.now() / 1000 - 540,
  source: { url: "https://youtu.be/dQw4w9WgXcQ", title: "Windows on the harbor", artist: "The Tides", thumbnail: null },
  tracks: song.stems.map((s) => audioTrack(s)),
}));
main.tracks.push(midiTrack("Organ", song.accompaniment("pad"), { role: "keys", instrument: "organs.pipe-organ-flutes", gainDb: -5 }));
for (const [name, h, key, bpm] of [["Lo-fi sketch no. 3", 5, "D minor", 82], ["Theme for strings", 26, "G major", 96], ["Choir rehearsal, second draft with the new ending", 24 * 6, "Eb major", 71]] as const)
  put(blank(name, { ...analysis(), id: newId("prj"), key, bpm, updated: Date.now() / 1000 - h * 3600, tracks: song.stems.slice(h % 3, 3 + (h % 4)).map((s) => audioTrack(s)) }));
put(blank("Empty project", { id: "prj_empty", updated: Date.now() / 1000 - 86400 * 9 }));
// Il caso peggiore: 24 tracce, 12 minuti, nomi lunghissimi, clip spezzate.
const worst = put(blank("Piano Concerto No. 2 in C minor, Op. 18, III. Allegro scherzando (live recording, 2026 remaster)", {
  id: "prj_worst", bpm: 116, key: "C minor", updated: Date.now() / 1000 - 86400 * 40,
  source: { url: null, title: "", artist: "Vestmannaeyjar Radio and Television Philharmonic Orchestra", thumbnail: null },
  tracks: Array.from({ length: 24 }, (_, i) => {
    const role = song.stems[i % 6] as string;
    const names = ["Doubled lead vocal with a long reverb and a touch of distortion", "B", "Drums (room microphones, second take)", "12-string guitar", "🎹 Piano", "Überraschungs-Synthesizer"];
    const t = audioTrack(role, `${names[i % 6]}${i > 5 ? ` ${i}` : ""}`, { gainDb: [0, 6, -60, -12, 3, -24][i % 6] as number, pan: Math.sin(i), mute: i === 4 });
    t.clips = Array.from({ length: 4 + (i % 9) }, (_, k, n = 4 + (i % 9)) => newClip({
      assetId: role, start: (720 / n) * k, duration: Math.min(song.DURATION, 720 / n) * 0.94, name: k ? `Take ${k + 1}` : "", fadeIn: k % 2 ? 4 : 0, fadeOut: k % 3 ? 6 : 0,
    }));
    return t;
  }),
}));
worst.tracks[23] = midiTrack("Keyboard", song.accompaniment("arp"), { color: "#F97316" });

const summary = (p: Project) => ({
  id: p.id, name: p.name, updated: p.updated, bpm: p.bpm, key: p.key, duration: p.duration, trackCount: p.tracks.length, source: p.source,
  parent: p.parent ?? null,
  overview: p.tracks.length ? song.overview(DIR, p.tracks.length > 5 ? "mix" : (p.tracks[0]?.clips[0]?.assetId ?? "mix")) : [],
});

// --- eventi -------------------------------------------------------------------
const sockets = new Set<WebSocket>();
const emit = (m: object): void => { const s = JSON.stringify(m); for (const w of sockets) w.send(s); };
let ui: Record<string, unknown> = {};

function commit(id: string, next: Project, label: string, author: string, track = true): Project {
  const cur = projects.get(id) as Project;
  if (track) {
    const done = undoStack.get(id) ?? [];
    log.set(id, (log.get(id) ?? []).slice(0, done.length));
    undoStack.set(id, [...done, cur]);
    redoStack.set(id, []);
  }
  const p = { ...next, revision: cur.revision + 1, updated: Date.now() / 1000 };
  p.duration = p.tracks.reduce((m, t) => t.clips.reduce((n, c) => Math.max(n, c.start + c.duration), m), 0);
  projects.set(id, p);
  if (track) log.get(id)?.push({ revision: p.revision, label, author, time: p.updated });
  emit({ type: "project", project: p, author, label });
  return p;
}
function apply(id: string, ops: Op[], label: string, author: string): Project {
  const p = commit(id, applyOps(projects.get(id) as Project, ops), label, author);
  if (p.tracks.some((t) => t.clips.some((c) => c.renderStatus === "pending"))) {
    setTimeout(() => {
      const cur = projects.get(id);
      if (!cur) return;
      commit(id, { ...cur, tracks: cur.tracks.map((t) => ({ ...t, clips: t.clips.map((c) => (c.renderStatus === "pending" ? { ...c, renderStatus: "ready" as const, renderAssetId: c.renderAssetId ?? c.assetId ?? "other" } : c)) })) }, "", "sistema", false);
    }, 900);
  }
  return p;
}

// --- varianti: stesse regole di core/store.py ---
const steps_ = (id: string) => (log.get(id) ?? []).map((e, i) => ({ ...e, undone: i >= (undoStack.get(id)?.length ?? 0) }));
function tree(id: string) {
  let root = projects.get(id) as Project;
  while (root.parent && projects.has(root.parent.id)) root = projects.get(root.parent.id) as Project;
  const out = [root];
  for (let i = 0; i < out.length; i++) out.push(...[...projects.values()].filter((p) => p.parent?.id === out[i]?.id));
  return out.map((p) => ({ id: p.id, name: p.name, parent: p.parent ?? null, updated: p.updated, steps: steps_(p.id) }));
}
function fork(id: string, o: { revision?: number; move?: boolean; name?: string }): Project | string {
  const cur = projects.get(id) as Project, list = log.get(id) ?? [], done = undoStack.get(id) ?? [], states = [...done, cur, ...[...(redoStack.get(id) ?? [])].reverse()];
  const now = done.length, at = o.revision === undefined ? now - (o.move ? 1 : 0) : o.revision === 0 ? 0 : list.findIndex((e) => e.revision === o.revision) + (o.move ? 0 : 1);
  if (at < 0 || (o.move && at > now)) return "There’s no change to move into a variant";
  const last = !o.move ? at : at < now ? now : at + 1, moved = list.slice(at, last), before = list[at - 1], time = Date.now() / 1000;
  const taken = new Set(tree(id).map((r) => r.name));
  let n = 1;
  while (taken.has(`Variant ${n}`)) n++;
  const parent = { id, revision: before?.revision ?? 0, label: before?.label ?? "", song: cur.parent?.song ?? cur.name, time };
  const mine = { id: newId("prj"), name: o.name || (o.move && moved.length === 1 && !taken.has(moved[0]?.label ?? "") ? moved[0]?.label as string : `Variant ${n}`), parent, created: time };
  const v = { ...(states[last] as Project), ...mine, updated: time, revision: moved.length };
  if (o.move && at < now) { commit(id, states[at] as Project, `Moved to “${v.name}”`, "utente", false); undoStack.set(id, states.slice(0, at)); redoStack.set(id, states.slice(at + 1).reverse()); }
  put(v);
  log.set(v.id, moved.map((e, i) => ({ ...e, revision: i + 1 })));
  undoStack.set(v.id, states.slice(at, last).map((p) => ({ ...p, ...mine })));
  return v;
}

// --- job ----------------------------------------------------------------------
const jobs = new Map<string, Job>();
type Step = (j: Job, say: (p: number, m: string) => void) => Promise<Record<string, unknown>>;
async function steps(j: Job, say: (p: number, m: string) => void, from: number, to: number, ms: number, text: string): Promise<void> {
  const n = Math.max(2, Math.round(ms / 160));
  for (let i = 0; i <= n; i++) {
    if (j.status === "cancelled") throw new Error("cancelled");
    say(from + ((to - from) * i) / n, text);
    await wait(ms / n);
  }
}
const handlers: Record<string, Step> = {
  async "import.url"(j, say) {
    await steps(j, say, 0, 0.18, 1600, "Downloading the audio");
    const p = put(blank(String(j.params.name ?? "Long waves"), { source: { url: String(j.params.url ?? ""), title: "Long waves", artist: "The Tides", thumbnail: null } }));
    j.projectId = p.id;
    commit(p.id, { ...p, tracks: [audioTrack("mix", "Original mix", { color: "#6B6B6B", origin: "import" })] }, "Original mix", "sistema", false);
    emit({ type: "projects" });
    await steps(j, say, 0.18, 0.3, 1200, "Listening for tempo, key and chords");
    commit(p.id, { ...(projects.get(p.id) as Project), ...analysis() }, "Analysis", "sistema", false);
    for (const [i, s] of song.stems.entries()) {
      await steps(j, say, 0.3 + i * 0.115, 0.3 + (i + 1) * 0.115, 1500, `Separating ${["the vocals", "the drums", "the bass", "the guitar", "the piano", "the rest"][i]}`);
      const cur = projects.get(p.id) as Project;
      const mix = cur.tracks.find((t) => t.role === "mix") as Track;
      commit(p.id, { ...cur, tracks: [...cur.tracks.filter((t) => t !== mix), audioTrack(s), { ...mix, mute: true }] }, "", "sistema", false);
    }
    return { projectId: p.id };
  },
  async "separate.drums"(j, say) {
    await steps(j, say, 0, 1, 3000, "Separating kick, snare and cymbals");
    const cur = projects.get(j.projectId as string) as Project;
    const i = cur.tracks.findIndex((t) => t.id === j.params.trackId);
    const parts = ["Kick", "Snare", "Toms", "Hi-hat", "Cymbals"].map((n, k) => audioTrack("drums", n, { role: (["kick", "snare", "toms", "hihat", "cymbals"] as const)[k] as Track["role"] }));
    commit(cur.id, { ...cur, tracks: cur.tracks.flatMap((t, k) => (k === i ? [{ ...t, mute: true }, ...parts] : [t])) }, "Drums split into five", "utente");
    return {};
  },
  async transcribe(j, say) {
    await steps(j, say, 0, 1, 2600, "Transcribing the notes");
    const cur = projects.get(j.projectId as string) as Project;
    const t = cur.tracks.find((x) => x.id === j.params.trackId) as Track;
    commit(cur.id, { ...cur, tracks: [...cur.tracks, midiTrack(`${t.name}, notes`, song.accompaniment("arp"), { color: roleColor("x", cur.tracks.map((x) => x.color)) })] }, `Notes from ${t.name}`, "utente");
    return {};
  },
  async convert(j, say) {
    await steps(j, say, 0, 0.5, 1600, "Transcribing the notes");
    await steps(j, say, 0.5, 1, 1400, "Playing them on the new instrument");
    const cur = projects.get(j.projectId as string) as Project;
    const t = cur.tracks.find((x) => x.id === j.params.trackId) as Track;
    const ins = instruments.find((i) => i.id === j.params.instrument);
    const nt = midiTrack(ins?.name ?? "New instrument", song.accompaniment("arp"), { instrument: ins?.id ?? null, origin: `converted from ${t.name}`, color: roleColor("x", cur.tracks.map((x) => x.color)) });
    commit(cur.id, { ...cur, tracks: cur.tracks.flatMap((x) => (x.id === t.id ? [{ ...x, mute: true }, nt] : [x])) }, `${t.name} played on ${ins?.name}`, "utente");
    return { trackId: nt.id };
  },
  async accompany(j, say) {
    await steps(j, say, 0, 0.6, 1300, "Following the chords");
    await steps(j, say, 0.6, 1, 1300, "Playing the part");
    const cur = projects.get(j.projectId as string) as Project;
    const ins = instruments.find((i) => i.id === j.params.instrument);
    const kind = ins?.family === "Drums" ? "drums" : ins?.family === "Basses" ? "bass" : j.params.style === "arpeggio" ? "arp" : "pad";
    const nt = midiTrack(ins?.name ?? "Accompaniment", song.accompaniment(kind), { role: kind === "drums" ? "drums" : kind === "bass" ? "bass" : "pad", instrument: ins?.id ?? null, color: roleColor(kind === "drums" ? "drums" : "x", cur.tracks.map((x) => x.color)) });
    commit(cur.id, { ...cur, tracks: [...cur.tracks, nt] }, `Added ${nt.name}`, "utente");
    return { trackId: nt.id };
  },
  async export(j, say) {
    await steps(j, say, 0, 1, 2200, "Preparing the file");
    const n = projects.get(j.projectId as string)?.name ?? "Song";
    return { files: [`${n}.${String(j.params.format).replace(/\d+/, "")}`], lufs: -14.1 };
  },
};
handlers["import.file"] = async (j, say) => {
  const cur = projects.get(String(j.params.projectId ?? j.projectId ?? ""));
  if (!cur) return (handlers["import.url"] as Step)(j, say);
  await steps(j, say, 0, 1, 1200, "Preparing the file");
  commit(cur.id, { ...cur, tracks: [...cur.tracks, audioTrack("bass", String(j.params.name ?? "File"))] }, "File imported", "utente");
  return { projectId: cur.id };
};
function start(type: string, projectId: string | null, params: Record<string, unknown>): Job {
  const j: Job = { id: newId("job"), type, projectId, status: "running", progress: 0, message: "Queued", params, result: null, error: null, created: Date.now() / 1000 };
  jobs.set(j.id, j);
  const send = () => emit({ type: "job", job: j });
  const h = handlers[type];
  send();
  void (async () => {
    try {
      if (!h) throw new Error("Not available in the test server");
      if (/errore?/.test(String(params.url ?? ""))) { await wait(900); throw new Error("This video isn’t available in your country"); }
      j.result = await h(j, (p, m) => { j.progress = p; j.message = m; send(); });
      j.status = "done"; j.progress = 1;
    } catch (e) {
      if (j.status !== "cancelled") { j.status = "error"; j.error = e instanceof Error ? e.message : String(e); }
    }
    send();
    emit({ type: "projects" });
  })();
  return j;
}

// --- Claude -------------------------------------------------------------------
const chats = new Map<string, unknown[]>();
let talking = 0;
async function talk(projectId: string, text: string): Promise<void> {
  const me = ++talking;
  const say = (event: object) => emit({ type: "agent", projectId, event });
  const alive = () => me === talking;
  const speak = async (t: string) => { for (const w of t.match(/\S+\s*/g) ?? []) { if (!alive()) return; say({ kind: "text", text: w }); await wait(28); } };
  await wait(500);
  await speak("I’ll listen to the chorus and find where the vocals get lost. ");
  if (!alive()) return;
  say({ kind: "tool", id: "t1", name: "mcp__plak__listen", input: { start: 36, end: 64 } });
  await wait(1500); if (!alive()) return;
  say({ kind: "toolResult", id: "t1", name: "mcp__plak__listen", ok: true });
  const p = projects.get(projectId);
  const voice = p?.tracks[0];
  if (voice) {
    say({ kind: "tool", id: "t2", name: "mcp__plak__edit", input: {} });
    await wait(700); if (!alive()) return;
    apply(projectId, [
      { op: "track.update", trackId: voice.id, patch: { gainDb: Math.min(6, voice.gainDb + 1.5) } },
      { op: "effect.add", target: voice.id, effect: { id: newId("fx"), type: "reverb", enabled: true, params: { space: "plate", mix: 0.18, decay: 1.6, predelayMs: 24, damping: 0.45 } } },
    ], `More presence on ${voice.name}`, "claude");
    say({ kind: "toolResult", id: "t2", name: "mcp__plak__edit", ok: true });
  }
  const answer = voice ? `\n\nDone. **${voice.name}** now sits a bit further forward:\n\n- volume up 1.5 dB\n- a short plate reverb to give it space without pushing it back\n\nIf it sounds too close, we can take off half a dB.` : `\n\nI read: “${text}”. The project is empty, so I’ll start with drums.`;
  await speak(answer);
  if (alive()) say({ kind: "done", answer });
}

// --- HTTP ---------------------------------------------------------------------
const body = (req: IncomingMessage): Promise<Buffer> => new Promise((ok) => { const c: Buffer[] = []; req.on("data", (d: Buffer) => c.push(d)).on("end", () => ok(Buffer.concat(c))); });
const json = (res: ServerResponse, data: unknown, code = 200): void => { res.writeHead(code, { "content-type": "application/json" }).end(JSON.stringify(data)); };
const fail = (res: ServerResponse, error: string, code = 404): void => json(res, { error }, code);

function tonePreview(pitch: number, phrase: boolean): Buffer {
  const sr = 24000, notes = phrase ? [0, 4, 7, 12, 7] : [0], len = 0.42, n = Math.round(sr * (notes.length * len + 0.6));
  const b = Buffer.alloc(44 + n * 2);
  b.write("RIFF", 0); b.writeUInt32LE(36 + n * 2, 4); b.write("WAVEfmt ", 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(sr, 24); b.writeUInt32LE(sr * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) {
    let v = 0;
    notes.forEach((o, k) => { const t = i / sr - k * len; if (t > 0) { const f = 440 * 2 ** ((pitch + o - 69) / 12); v += Math.sin(2 * Math.PI * f * t + 0.8 * Math.sin(4 * Math.PI * f * t) * Math.exp(-t * 5)) * Math.exp(-t * 4) * 0.3; } });
    b.writeInt16LE(Math.round(Math.max(-1, Math.min(1, v)) * 32000), 44 + i * 2);
  }
  return b;
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", "http://x"), m = req.method ?? "GET", s = url.pathname.split("/").filter(Boolean).slice(1);
  const read = async () => JSON.parse((await body(req)).toString() || "{}") as Record<string, unknown>;
  const [a, id, sub, x, y] = s;
  if (a === "health") return json(res, { ok: true, version: "finta", capabilities: { separation: true, neural: false, instruments: true, agent: true } });
  if (a === "ui") { if (m === "PUT") ui = await read(); return json(res, ui); }
  if (a === "instruments") {
    if (!id) return json(res, instruments);
    const w = tonePreview(Number(url.searchParams.get("pitch") ?? 60), url.searchParams.get("phrase") === "1");
    return void res.writeHead(200, { "content-type": "audio/wav" }).end(w);
  }
  if (a === "settings") return json(res, { ok: true });
  if (a === "upload") { await body(req); return json(res, { path: "/tmp/uploaded-file.wav" }); }
  if (a === "exports") return json(res, { ok: true });
  if (a === "agent") {
    if (id === "history") return json(res, chats.get(url.searchParams.get("projectId") ?? "") ?? []);
    const b = await read();
    if (id === "message") void talk(String(b.projectId), String(b.text));
    else { talking++; emit({ type: "agent", projectId: b.projectId, event: { kind: "done", cancelled: true } }); }
    return json(res, { ok: true });
  }
  if (a === "jobs") {
    if (m === "POST") { const b = await read(); return json(res, start(String(b.type), (b.projectId as string) ?? null, (b.params as Record<string, unknown>) ?? {})); }
    const j = id ? jobs.get(id) : null;
    if (!id) return json(res, [...jobs.values()]);
    if (!j) return fail(res, "Job not found");
    if (m === "DELETE") { j.status = "cancelled"; emit({ type: "job", job: j }); }
    return json(res, j);
  }
  if (a === "projects") {
    if (!id) {
      if (m === "GET") return json(res, [...projects.values()].sort((p, q) => q.updated - p.updated).map(summary));
      const p = put(blank(String((await read()).name ?? "Untitled")));
      emit({ type: "projects" });
      return json(res, p);
    }
    const p = projects.get(id);
    if (!p) return fail(res, "The project no longer exists");
    if (!sub) {
      if (m === "DELETE") { projects.delete(id); emit({ type: "project.removed", id }); emit({ type: "projects" }); return json(res, { ok: true }); }
      return json(res, p);
    }
    if (sub === "duplicate") { const c = put({ ...p, id: newId("prj"), name: `${p.name} (copy)`, updated: Date.now() / 1000 }); emit({ type: "projects" }); return json(res, c); }
    if (sub === "ops") { const b = await read(); return json(res, apply(id, b.ops as Op[], String(b.label ?? ""), String(b.author ?? "utente"))); }
    if (sub === "undo" || sub === "redo") {
      const [from, to] = sub === "undo" ? [undoStack, redoStack] : [redoStack, undoStack];
      const prev = from.get(id)?.pop();
      if (!prev) return fail(res, sub === "undo" ? "Nothing left to undo" : "Nothing left to redo", 409);
      to.set(id, [...(to.get(id) ?? []), p]);
      return json(res, commit(id, prev, sub === "undo" ? "Undone" : "Redone", "utente", false));
    }
    if (sub === "history") return json(res, steps_(id));
    if (sub === "tree") return json(res, tree(id));
    if (sub === "fork") { const v = fork(id, await read()); emit({ type: "projects" }); return typeof v === "string" ? fail(res, v, 400) : json(res, v); }
    if (sub === "listen") { await wait(500); return json(res, { metrics: { integratedLufs: -12.6, truePeakDb: -1.0, loudnessRange: 6.1 }, findings: ["The bass and the kick mask each other around 80 Hz."], images: {} }); }
    if (sub === "assets" && x) {
      const file = join(DIR, `${x}.${y === "peaks" ? "peaks" : "f32"}`);
      try {
        if (y === "peaks") return void res.writeHead(200, { "content-type": "application/octet-stream", "cache-control": "max-age=31536000, immutable" }).end(readFileSync(file));
        const size = statSync(file).size, r = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? "");
        const from = r ? Number(r[1]) : 0, to = Math.min(size - 1, r?.[2] ? Number(r[2]) : size - 1);
        if (from >= size) return void res.writeHead(416, { "content-range": `bytes */${size}` }).end();
        res.writeHead(r ? 206 : 200, { "content-type": "application/octet-stream", "content-length": to - from + 1, "accept-ranges": "bytes", ...(r ? { "content-range": `bytes ${from}-${to}/${size}` } : {}) });
        return void createReadStream(file, { start: from, end: to }).pipe(res);
      } catch { return fail(res, "Audio missing"); }
    }
  }
  fail(res, "Not found");
});
new WebSocketServer({ server, path: "/ws" }).on("connection", (w) => {
  sockets.add(w);
  w.on("close", () => sockets.delete(w)).on("message", (d) => { const { type, ...rest } = JSON.parse(String(d)); if (type === "ui") ui = rest; });
});
server.listen(PORT, "127.0.0.1", () => console.log(`Test server on http://127.0.0.1:${PORT}`));
