/** Scarica il PCM a pezzi con HTTP Range, tiene una cache LRU e legge in anticipo. Gira nel worker. */
export const CHUNK = 8192; // frame, come nel motore
const UNIT = 4 * CHUNK; // frame per richiesta di rete (~0,7 s, 256 KB)
const BYTES = 8; // per frame stereo f32
const MAX_HEARD = 48e6; // del già sentito: basta ai loop brevi, il resto si rilegge dal demone che è a un passo
const MAX_CACHE = 300e6;
const AHEAD = 12; // unità lette in anticipo (~8 s)
const PARALLEL = 5; // il browser ne concede 6 per host: una resta libera per l'API
const RETRIES = [150, 500, 1500];

interface Asset { key: number; url: string; frames: number; failed: boolean }
/** `heard`: già passata al motore, si può buttare. */
interface Unit { data: Float32Array<ArrayBuffer>; frames: number; heard: boolean }
interface Job { asset: Asset; unit: number; urgent: boolean }

export class PcmStream {
  private assets = new Map<number, Asset>();
  private cache = new Map<string, Unit>();
  private bytes = 0;
  /** di questi, quanti già sentiti */
  private heard = 0;
  private queue: Job[] = [];
  private flying = new Set<string>();
  private waiters = new Map<string, Set<number>>();
  private spare: Float32Array<ArrayBuffer>[] = [];
  /** Attese tra un tentativo e l'altro: un salto le interrompe, si riprova subito. */
  private naps = new Set<() => void>();
  /** Cresce quando si riprova tutto: una lettura nata prima non può più dichiarare persa una traccia. */
  private epoch = 0;
  private readonly send: (asset: number, chunk: number, data: Float32Array<ArrayBuffer>, frames: number) => void;
  private readonly failed: (message: string) => void;

  constructor(
    send: (asset: number, chunk: number, data: Float32Array<ArrayBuffer>, frames: number) => void,
    failed: (message: string) => void,
  ) {
    this.send = send;
    this.failed = failed;
  }

  register(key: number, url: string): void {
    if (!this.assets.has(key)) this.assets.set(key, { key, url, frames: Infinity, failed: false });
  }
  recycle(b: Float32Array<ArrayBuffer>): void {
    if (this.spare.length < 64) this.spare.push(b);
  }
  /** Dopo un salto le letture vecchie non servono più; quelle in volo finiscono in cache. */
  jump(): void {
    this.queue = [];
    this.waiters.clear();
    for (const wake of this.naps) wake();
    this.naps.clear();
    for (const u of this.cache.values()) this.mark(u, true); // letta in anticipo per un punto che non si suona più
  }
  /** Tiene solo gli asset del progetto aperto. */
  keep(keys: Set<number>): void {
    for (const k of this.cache.keys()) if (!keys.has(Number(k.slice(0, k.indexOf(":"))))) this.drop(k);
  }
  /** A motore spento non resta niente: alla ripresa si rilegge, e il motore ha già il primo secondo. */
  rest(): void {
    this.queue = [];
    this.spare = [];
    for (const k of this.cache.keys()) this.drop(k);
  }
  private drop(k: string): void {
    const u = this.cache.get(k);
    if (!u) return;
    this.mark(u, false);
    this.bytes -= u.data.byteLength;
    this.cache.delete(k);
    u.data.buffer.transfer(0); // subito: fermo, il worker non passa mai a raccogliere
  }
  private mark(u: Unit, heard: boolean): void {
    if (u.heard === heard) return;
    u.heard = heard;
    this.heard += heard ? u.data.byteLength : -u.data.byteLength;
  }
  /** Asset che non si erano potuti leggere: si riprovano. */
  revive(): number[] {
    this.epoch++;
    const list = [...this.assets.values()].filter((a) => a.failed);
    for (const a of list) a.failed = false;
    return list.map((a) => a.key);
  }

  /** Coppie (asset, pezzo) in ordine d'urgenza. */
  need(list: Float64Array): void {
    const seen = new Map<Asset, number>();
    for (let i = 0; i < list.length; i += 2) {
      const asset = this.assets.get(list[i]!);
      if (!asset) continue;
      const chunk = list[i + 1]!;
      const unit = Math.floor((chunk * CHUNK) / UNIT);
      seen.set(asset, Math.max(seen.get(asset) ?? 0, unit));
      const hit = this.lookup(asset, unit);
      if (hit) this.deliver(asset, chunk, hit);
      else if (asset.failed || chunk * CHUNK >= asset.frames) this.empty(asset, chunk);
      else {
        const k = key(asset, unit);
        let w = this.waiters.get(k);
        if (!w) this.waiters.set(k, (w = new Set()));
        w.add(chunk);
        this.enqueue(asset, unit, true);
      }
    }
    for (const [asset, unit] of seen) {
      for (let u = unit + 1; u <= unit + AHEAD && u * UNIT < asset.frames; u++) {
        const near = this.cache.get(key(asset, u));
        if (near) this.mark(near, false); else this.enqueue(asset, u, false);
      }
    }
    this.pump();
  }

  private lookup(a: Asset, unit: number): Unit | undefined {
    const k = key(a, unit);
    const u = this.cache.get(k);
    if (u) {
      this.cache.delete(k); // in fondo: usato adesso
      this.cache.set(k, u);
    }
    return u;
  }
  private enqueue(asset: Asset, unit: number, urgent: boolean): void {
    if (asset.failed || this.flying.has(key(asset, unit))) return;
    const old = this.queue.findIndex((j) => j.asset === asset && j.unit === unit);
    if (old >= 0) {
      if (!urgent || this.queue[old]!.urgent) return;
      this.queue.splice(old, 1);
    }
    // le urgenti davanti alle altre, ognuna nell'ordine d'arrivo
    const at = urgent ? this.queue.findIndex((j) => !j.urgent) : -1;
    this.queue.splice(at < 0 ? this.queue.length : at, 0, { asset, unit, urgent });
  }
  private pump(): void {
    while (this.flying.size < PARALLEL && this.queue.length) {
      const j = this.queue.shift()!;
      const k = key(j.asset, j.unit);
      if (this.cache.has(k) || this.flying.has(k)) continue;
      this.flying.add(k);
      void this.load(j.asset, j.unit).finally(() => {
        this.flying.delete(k);
        this.pump();
      });
    }
  }

  private async load(asset: Asset, unit: number): Promise<void> {
    let born = this.epoch;
    for (let attempt = 0; ; attempt++) {
      try {
        this.store(asset, unit, await this.fetchUnit(asset, unit));
        return;
      } catch (e) {
        if (born !== this.epoch) { born = this.epoch; attempt = 0; }
        const wait = RETRIES[attempt];
        const { fatal, quiet } = e as { fatal?: boolean; quiet?: boolean };
        if (wait === undefined || fatal) {
          if (!asset.failed && !quiet) this.failed(e instanceof Error ? e.message : String(e));
          asset.failed = true;
          this.store(asset, unit, null);
          return;
        }
        await new Promise<void>((r) => {
          this.naps.add(r);
          setTimeout(() => {
            this.naps.delete(r);
            r();
          }, wait);
        });
      }
    }
  }
  private async fetchUnit(asset: Asset, unit: number): Promise<Unit> {
    const from = unit * UNIT * BYTES;
    if (unit * UNIT >= asset.frames) return { data: new Float32Array(0), frames: 0, heard: false };
    // la cache la facciamo qui: niente centinaia di MB doppi su disco
    const r = await fetch(asset.url, { cache: "no-store", headers: { Range: `bytes=${from}-${from + UNIT * BYTES - 1}` } });
    if (r.status === 416) {
      const total = Number(r.headers.get("content-range")?.split("/")[1]);
      if (total) asset.frames = Math.floor(total / BYTES);
      return { data: new Float32Array(0), frames: 0, heard: false };
    }
    // a render being made again (the project had not been opened for days): silent until the project says it is ready, then `revive`
    if (r.status === 503) throw Object.assign(new Error("Can’t read a track"), { fatal: true, quiet: true });
    if (!r.ok) throw Object.assign(new Error("Can’t read a track"), { fatal: r.status === 404 });
    let body = await r.arrayBuffer();
    if (r.status === 206) {
      const total = Number(r.headers.get("content-range")?.split("/")[1]);
      if (total) asset.frames = Math.floor(total / BYTES);
    } else {
      asset.frames = Math.floor(body.byteLength / BYTES);
      body = body.slice(from, from + UNIT * BYTES);
    }
    const frames = Math.floor(body.byteLength / BYTES);
    return { data: new Float32Array(body, 0, frames * 2), frames, heard: false };
  }
  private store(asset: Asset, unit: number, u: Unit | null): void {
    const k = key(asset, unit);
    if (u) {
      this.cache.set(k, u);
      this.bytes += u.data.byteLength;
      // dalla meno recente; ciò che si deve ancora sentire se ne va solo se non c'è altro modo
      for (const [old, v] of this.cache) {
        if ((this.heard <= MAX_HEARD && this.bytes <= MAX_CACHE) || old === k) break;
        if (v.heard || this.bytes > MAX_CACHE) this.drop(old);
      }
    }
    const w = this.waiters.get(k);
    this.waiters.delete(k);
    for (const chunk of w ?? []) u ? this.deliver(asset, chunk, u) : this.empty(asset, chunk);
  }

  private deliver(asset: Asset, chunk: number, u: Unit): void {
    this.mark(u, true);
    const at = (chunk * CHUNK) % UNIT;
    const frames = Math.max(0, Math.min(CHUNK, u.frames - at));
    const b = this.spare.pop() ?? new Float32Array(CHUNK * 2);
    b.set(u.data.subarray(at * 2, (at + frames) * 2));
    // un'unità corta dice dove finisce l'asset
    this.send(asset.key, chunk, b, frames);
  }
  private empty(asset: Asset, chunk: number): void {
    // illeggibile: silenzio, senza dichiarare una fine che non si conosce
    const b = this.spare.pop() ?? new Float32Array(CHUNK * 2);
    if (asset.failed) b.fill(0);
    this.send(asset.key, chunk, b, asset.failed ? CHUNK : 0);
  }
}

const key = (a: Asset, unit: number): string => `${a.key}:${unit}`;
