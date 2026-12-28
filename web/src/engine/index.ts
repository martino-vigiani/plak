/** Motore audio della dashboard: worklet wasm + worker, dietro l'interfaccia di types.ts. */
import { mark, t } from "../i18n.ts";
import type { Project } from "../types.ts";
import { AudibleClock, Playhead } from "./clock.ts";
import type { FromWorker, ToWorker } from "./messages.ts";
import type { AudioEngine, Meter } from "./types.ts";

const RATE = 48000;
/** ~21 ms di buffer in Chrome: metà dei risvegli rispetto a «balanced», e un volume si sente comunque entro 50 ms. */
const LATENCY: AudioContextLatencyCategory = "playback";
const STATE = 80;
const BANDS = 64;
const METERS = STATE + BANDS;
const HOLD_MS = 400; // un controllo appena trascinato vince sul progetto che torna dal server
const SLEEP_MS = 8000; // da fermi si spegne il contesto: a riposo nessun consumo
const STALL_MS = 1500;

type EventName = "state" | "ended" | "error";
interface Override { track: string | null; fx: string | null; param: string; value: number | string | boolean; at: number }

/** Guasto che impedisce di sentire qualunque cosa. */
// The worker can’t see the page, so it doesn’t know the language: it sends English and it is translated here.
mark("The audio engine didn’t load."); mark("Can’t read a track");

export class EngineFailure extends Error { override name = "EngineFailure"; }

class Engine implements AudioEngine {
  private ctx: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;
  private building: Promise<void> | null = null;
  private readonly worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  private readonly clock = new AudibleClock();
  private readonly head = new Playhead();
  private readonly listeners: Record<EventName, Set<(d?: unknown) => void>> = { state: new Set(), ended: new Set(), error: new Set() };

  private project: Project | null = null;
  private duration = 0;
  private seq = 0;
  private slots = new Map<number, Map<string, number>>(); // per ogni versione: traccia -> posizione nei meter
  private overrides = new Map<string, Override>();
  private holdTimer = 0;
  private flushing = false;
  private loop: { start: number; end: number } | null = null;

  private tag = 0;
  private _playing = false;
  private _buffering = false;
  private waitingSince = 0;
  private endedCount = 0;
  private lastStatus = 0;
  private lastSync = 0;
  /** Fino a qui l'orologio si riallinea a ogni stato: la latenza vera si conosce solo a flusso avviato. */
  private settling = 0;
  private quietSince = 0;
  private watchdog = 0;
  private healing = false;
  /** Riavvii di fila senza che il motore abbia dato segno di vita. */
  private vain = 0;
  private dead: EngineFailure | null = null;
  private hurry: Promise<void> | null = null;

  /** Stati in arrivo, letti quando si sentono davvero. */
  private frames: Float64Array[] = [];
  private frame: Float64Array | null = null;
  private meters = new Map<string, Meter>();
  private readonly master = { peakL: 0, peakR: 0, rms: 0, gainReductionDb: 0 };
  private spectrumAsked = 0;
  private spectrumOn = false;
  private preview: { source: AudioBufferSourceNode; gain: GainNode; done: () => void } | null = null;
  private previewId = 0;

  constructor() {
    this.worker.onmessage = ({ data }: MessageEvent<FromWorker>) => (data.fatal ? this.fail(t(data.message)) : this.emit("error", t(data.message)));
    this.worker.onerror = () => this.fail(t("The audio engine stopped."));
    navigator.mediaDevices?.addEventListener?.("devicechange", () => this.deviceChanged());
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && this._playing) void this.check();
    });
    this.build().catch(() => {}); // riprova resume(), che sa spiegare l'errore
  }
  /** Da qui non ci si riprende senza ricaricare: chi ascolta riceve un EngineFailure e la riproduzione si ferma. */
  private fail(message: string): void {
    if (this.dead) return;
    this.dead = new EngineFailure(message);
    if (this._playing) this.send({ t: "pause", tag: ++this.tag });
    this.stopped();
    this.emit("error", this.dead);
  }

  // ---- contesto ----

  private build(): Promise<void> {
    return (this.building ??= this.create().catch((e: unknown) => {
      this.building = null;
      throw e;
    }));
  }
  private async create(): Promise<void> {
    const ctx = new AudioContext({ sampleRate: RATE, latencyHint: LATENCY });
    try {
      await ctx.audioWorklet.addModule(new URL("./worklet.js", import.meta.url));
    } catch (e) {
      void ctx.close();
      throw e;
    }
    const node = new AudioWorkletNode(ctx, "plak", { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2] });
    node.onprocessorerror = () => void this.heal();
    node.port.onmessage = ({ data }: MessageEvent<Float64Array | { failed: string }>) => {
      if (data instanceof Float64Array) this.status(data);
      else { console.error(data.failed); this.fail(t("The audio engine won’t start.")); }
    };
    node.connect(ctx.destination);
    const { port1, port2 } = new MessageChannel();
    node.port.postMessage({ port: port2 }, [port2]);
    this.worker.postMessage({ t: "connect", port: port1 } satisfies ToWorker, [port1]);
    ctx.onstatechange = () => {
      this.clock.reset();
      // «interrupted» (Safari) o sospensione del sistema mentre si suona
      if (this._playing && ctx === this.ctx && ctx.state !== "running" && ctx.state !== "closed") void this.check();
    };
    this.ctx = ctx;
    this.node = node;
  }

  async resume(): Promise<void> {
    if (this.dead) throw this.dead;
    await this.build();
    this.quietSince = 0;
    const ctx = this.ctx!;
    if (ctx.state === "running") return;
    // più chiamate insieme aspettano la stessa ripresa
    await (this.hurry ??= ctx.resume().finally(() => (this.hurry = null)));
    this.clock.reset();
    this.settling = performance.now() + 1000;
  }

  /** Il contesto non dà più segni di vita: prima si risveglia, poi si rifà da capo. */
  private async check(): Promise<void> {
    if (!this._playing || this.healing) return;
    const seen = this.lastStatus;
    this.ctx?.resume().catch(() => {});
    await new Promise((r) => setTimeout(r, 700));
    if (this._playing && this.lastStatus === seen) await this.heal();
  }
  private async heal(): Promise<void> {
    if (this.healing || this.dead) return;
    if (++this.vain > 3) return this.fail(t("The audio output isn’t responding."));
    this.healing = true;
    try {
      const at = this.position;
      const old = this.ctx;
      if (this.node) {
        this.node.port.onmessage = null;
        this.node.onprocessorerror = null;
        this.node.port.postMessage({ close: true });
      }
      this.ctx = null;
      this.node = null;
      this.building = null;
      void old?.close().catch(() => {});
      this.stopAudition();
      this.frames = [];
      this.endedCount = 0;
      this.clock.reset();
      this.head.clear(at);
      await this.build();
      if (this.loop) this.send({ t: "loop", ...this.loop });
      this.seek(at);
      if (this._playing) {
        this.send({ t: "play", at: null, tag: ++this.tag });
        await this.ctx!.resume();
      }
    } catch {
      this._playing = false;
      this.emit("error", t("The audio output isn’t responding. Press play to try again."));
      this.emit("state");
    } finally {
      this.healing = false;
      this.lastStatus = performance.now();
    }
  }
  private deviceChanged(): void {
    this.clock.reset();
    this.settling = performance.now() + 2000;
    if (this._playing) setTimeout(() => void this.check(), 400);
  }

  // ---- progetto ----

  setProject(project: Project): void {
    const other = this.project !== null && this.project.id !== project.id;
    if (other) {
      this.overrides.clear();
      if (this._playing) this.pause();
    }
    this.project = project;
    this.duration = project.tracks.reduce((m, t) => t.clips.reduce((n, c) => Math.max(n, c.start + c.duration), m), project.duration);
    this.push();
    if (other) this.seek(0);
  }

  private push(): void {
    const p = this.project;
    if (!p) return;
    const now = performance.now();
    for (const [k, o] of this.overrides) if (now - o.at > HOLD_MS) this.overrides.delete(k);
    const held = [...this.overrides.values()];
    const seq = ++this.seq;
    const assets = new Set<string>();
    const tracks = p.tracks.map((t) => {
      const mine = held.filter((o) => o.track === t.id);
      const own = Object.fromEntries(mine.filter((o) => o.fx === null).map((o) => [o.param, o.value]));
      return {
        id: t.id, gainDb: t.gainDb, pan: t.pan, mute: t.mute, solo: t.solo, automation: t.automation, ...own,
        effects: patched(t.effects, mine),
        clips: t.clips.map((c) => {
          const a = c.renderAssetId ?? c.assetId;
          if (a) assets.add(a);
          // delle note basta sapere che ci sono: la coda continua oltre la durata
          return { ...c, name: undefined, notes: c.notes ? [] : null };
        }),
      };
    });
    const top = held.filter((o) => o.track === null);
    const gain = top.find((o) => o.fx === null);
    const master = { ...p.master, effects: patched(p.master.effects, top), ...(gain && { gainDb: gain.value }) };
    this.slots.set(seq, new Map(p.tracks.map((t, i) => [t.id, i])));
    if (this.slots.size > 32) this.slots.delete(this.slots.keys().next().value!);
    this.send({ t: "project", id: p.id, json: JSON.stringify({ duration: p.duration, master, tracks }), assets: [...assets], seq });
    if (held.length) this.armHold();
  }
  /** Finito di trascinare, vale di nuovo solo il progetto. */
  private armHold(): void {
    clearTimeout(this.holdTimer);
    this.holdTimer = window.setTimeout(() => {
      if (this.overrides.size) this.push();
    }, HOLD_MS + 20);
  }
  private override(track: string | null, fx: string | null, param: string, value: number | string | boolean): void {
    this.overrides.set(`${track}|${fx}|${param}`, { track, fx, param, value, at: performance.now() });
    this.armHold();
    if (typeof value === "number") this.send({ t: "param", track, fx, name: param, value });
    else if (!this.flushing) {
      // scelte e interruttori cambiano la struttura: passano dal progetto, una volta sola per giro
      this.flushing = true;
      queueMicrotask(() => {
        this.flushing = false;
        this.push();
      });
    }
  }
  setTrackParam(trackId: string, param: "gainDb" | "pan" | "mute" | "solo", value: number | boolean): void {
    this.override(trackId, null, param, param === "mute" || param === "solo" ? !!value : Number(value));
  }
  setEffectParam(trackId: string | "master", effectId: string, param: string, value: number | string): void {
    this.override(trackId === "master" ? null : trackId, effectId, param, value);
  }
  setMasterGain(db: number): void {
    this.override(null, null, "gainDb", db);
  }

  // ---- trasporto ----

  play(from?: number): void {
    if (this.dead) return this.emit("error", this.dead);
    let at = from ?? null;
    if (at === null && !this.loop && this.duration && this.position >= this.duration - 0.02) at = 0;
    const tag = ++this.tag;
    if (at !== null) this.head.jump((at = Math.max(0, at)), tag);
    this.send({ t: "play", at, tag });
    this.waitingSince = 0;
    this.quietSince = 0;
    this.lastStatus = performance.now();
    this.resume().catch((e: unknown) => {
      this._playing = false;
      this.emit("error", e instanceof Error && e.name === "NotAllowedError" ? t("Click the page to start the audio") : t("The audio won’t start"));
      this.emit("state");
    });
    this.watch();
    if (!this._playing) {
      this._playing = true;
      this.emit("state");
    }
  }
  pause(): void {
    this.send({ t: "pause", tag: ++this.tag });
    this.stopped();
  }
  private stopped(): void {
    clearInterval(this.watchdog);
    this.watchdog = 0;
    if (!this._playing && !this._buffering) return;
    this._playing = false;
    this._buffering = false;
    this.emit("state");
  }
  seek(seconds: number): void {
    const at = Math.max(0, seconds);
    const tag = ++this.tag;
    this.head.jump(at, tag);
    this.waitingSince = 0;
    this.send({ t: "seek", at, tag });
  }
  setLoop(range: { start: number; end: number } | null): void {
    this.loop = range && range.end > range.start ? { start: range.start, end: range.end } : null;
    this.send({ t: "loop", start: this.loop?.start ?? 0, end: this.loop?.end ?? 0 });
  }
  private watch(): void {
    if (this.watchdog) return;
    this.watchdog = window.setInterval(() => {
      if (this._playing && performance.now() - this.lastStatus > STALL_MS) void this.check();
    }, 1000);
  }

  get position(): number {
    return this.ctx ? this.head.at(this.clock.now(this.ctx)) : this.head.at(0);
  }
  get playing(): boolean {
    return this._playing;
  }
  get buffering(): boolean {
    return this._buffering;
  }

  // ---- stato dal worklet ----

  private status(d: Float64Array): void {
    const ctx = this.ctx;
    if (!ctx) return;
    const now = performance.now();
    this.lastStatus = now;
    this.vain = 0;
    if (now - this.lastSync > (now < this.settling ? 0 : this._playing ? 200 : 1000)) {
      this.lastSync = now;
      this.clock.sync(ctx);
    }
    const shift = d[72]! + d[5]! / RATE; // frame del motore -> istante in cui esce dal contesto
    for (let i = 0; i < d[7]!; i++) {
      const k = 8 + 4 * i;
      this.head.push(d[k]! / RATE + shift, d[k + 1]! / RATE, d[k + 2]! !== 0, d[k + 3]!);
    }
    // «in attesa» si mostra solo se dura abbastanza da notarsi
    const waiting = d[3]! !== 0 && this._playing;
    if (!waiting) this.waitingSince = 0;
    else this.waitingSince ||= now;
    const buffering = waiting && now - this.waitingSince > 120;
    if (buffering !== this._buffering) {
      this._buffering = buffering;
      this.emit("state");
    }
    this.frames.push(d);
    if (this.frames.length > 60) this.give(this.frames.shift()!);
    this.pull();
    this.rest(ctx, d[6]! !== 0, now);
  }
  private give(d: Float64Array): void {
    this.node?.port.postMessage({ spare: d }, [d.buffer]);
  }
  /** Prende lo stato che corrisponde a ciò che si sente adesso. */
  private pull(): void {
    if (!this.ctx || !this.frames.length) return;
    const now = this.clock.now(this.ctx);
    while (this.frames.length && (this.frames[0]![0]! + this.frames[0]![5]!) / RATE + this.frames[0]![72]! <= now) {
      const d = this.frames.shift()!;
      if (this.frame) this.give(this.frame);
      this.frame = d;
      if (d[4]! !== this.endedCount) {
        this.endedCount = d[4]!;
        if (this._playing && d[2]! === 0) {
          this.stopped();
          this.emit("ended");
        }
      }
    }
  }
  /** Fermo e in silenzio da un po': il contesto si sospende, al prossimo play riparte. */
  private rest(ctx: AudioContext, idle: boolean, now: number): void {
    if (this._playing || !idle || this.preview) this.quietSince = 0;
    else if (!this.quietSince) this.quietSince = now;
    else if (now - this.quietSince > SLEEP_MS && !this.hurry) {
      this.quietSince = 0;
      void ctx.suspend();
      this.send({ t: "rest" });
    }
  }

  trackMeter(trackId: string): Meter {
    let m = this.meters.get(trackId);
    if (!m) this.meters.set(trackId, (m = { peakL: 0, peakR: 0, rms: 0 }));
    this.pull();
    const d = this.live();
    const i = d ? this.slots.get(d[73]!)?.get(trackId) : undefined;
    const k = METERS + 4 + 3 * (i ?? 0);
    const on = d !== null && i !== undefined && i < d[74]!;
    m.peakL = on ? d[k]! : 0;
    m.peakR = on ? d[k + 1]! : 0;
    m.rms = on ? d[k + 2]! : 0;
    return m;
  }
  masterMeter(): Meter & { gainReductionDb: number } {
    this.pull();
    const d = this.live();
    const m = this.master;
    m.peakL = d ? d[METERS]! : 0;
    m.peakR = d ? d[METERS + 1]! : 0;
    m.rms = d ? d[METERS + 2]! : 0;
    m.gainReductionDb = d ? d[METERS + 3]! : 0;
    return m;
  }
  private live(): Float64Array | null {
    return this.ctx?.state === "running" ? this.frame : null;
  }
  spectrum(out: Float32Array): void {
    this.spectrumAsked = performance.now();
    if (!this.spectrumOn) {
      this.spectrumOn = true;
      this.send({ t: "spectrum", on: true });
      const off = window.setInterval(() => {
        if (performance.now() - this.spectrumAsked < 1500) return;
        clearInterval(off);
        this.spectrumOn = false;
        this.send({ t: "spectrum", on: false });
      }, 1000);
    }
    this.pull();
    const d = this.live();
    const n = out.length;
    for (let i = 0; i < n; i++) {
      const x = n === BANDS ? i : ((i + 0.5) * BANDS) / n - 0.5;
      const a = Math.min(BANDS - 1, Math.max(0, Math.floor(x)));
      const b = Math.min(BANDS - 1, a + 1);
      const f = Math.min(1, Math.max(0, x - a));
      out[i] = d ? d[STATE + a]! * (1 - f) + d[STATE + b]! * f : 0;
    }
  }

  // ---- anteprime ----

  /** Si risolve quando il suono è finito (o fermato). */
  async audition(url: string, started?: () => void): Promise<void> {
    this.stopAudition();
    const id = ++this.previewId;
    const [r] = await Promise.all([fetch(url), this.resume()]);
    if (!r.ok) throw new Error(t("Can’t load the preview"));
    const ctx = this.ctx!;
    const audio = await ctx.decodeAudioData(await r.arrayBuffer());
    if (id !== this.previewId || ctx !== this.ctx) return;
    const source = new AudioBufferSourceNode(ctx, { buffer: audio });
    const gain = new GainNode(ctx);
    source.connect(gain).connect(ctx.destination);
    await new Promise<void>((done) => {
      const mine = { source, gain, done };
      this.preview = mine;
      source.onended = () => {
        gain.disconnect();
        if (this.preview === mine) this.preview = null;
        done();
      };
      source.start();
      started?.();
    });
  }
  stopAudition(): void {
    this.previewId++;
    const p = this.preview;
    if (!p) return;
    this.preview = null;
    const t = p.gain.context.currentTime;
    p.gain.gain.setTargetAtTime(0, t, 0.008);
    p.source.stop(t + 0.06);
    p.done();
  }

  // ---- eventi ----

  on(event: EventName, cb: (detail?: unknown) => void): () => void {
    this.listeners[event].add(cb);
    return () => void this.listeners[event].delete(cb);
  }
  private emit(event: EventName, detail?: unknown): void {
    for (const cb of [...this.listeners[event]]) cb(detail);
  }
  private send(m: ToWorker): void {
    this.worker.postMessage(m);
  }
}

/** Effetti con i valori che si stanno trascinando. */
function patched<E extends { id: string; params: Record<string, number | string> }>(effects: E[], held: Override[]): E[] {
  return effects.map((e) => {
    const mine = held.filter((o) => o.fx === e.id);
    if (!mine.length) return e;
    return { ...e, params: { ...e.params, ...Object.fromEntries(mine.map((o) => [o.param, o.value as number | string])) } };
  });
}

export function createAudioEngine(): AudioEngine {
  return new Engine();
}
