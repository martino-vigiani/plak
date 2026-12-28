/** Worker del motore: scarica il PCM, prepara i progetti e inoltra i comandi al worklet in ordine. */
import { ENGINE_BUILD } from "./build.ts";
import type { FromWorker, ToWorker } from "./messages.ts";
import { PcmStream } from "./stream.ts";

interface Wasm {
  memory: WebAssembly.Memory;
  oe_alloc(n: number): number;
  oe_dealloc(p: number, n: number): void;
  oe_compile(p: number, n: number, sr: number): number;
  oe_compiled_ptr(c: number): number;
  oe_compiled_len(c: number): number;
  oe_compiled_free(c: number): void;
  oe_error_ptr(c: number): number;
  oe_error_len(c: number): number;
}

const post = self as unknown as { postMessage(m: FromWorker): void; onmessage: ((e: MessageEvent<ToWorker>) => void) | null };
let port: MessagePort | null = null;
let last: { words: Float64Array; seq: number } | null = null;

const stream = new PcmStream(
  (asset, chunk, data, frames) => port?.postMessage({ t: "chunk", asset, chunk, data, frames }, [data.buffer]),
  (message) => post.postMessage({ t: "error", message }),
);

const ready: Promise<{ bytes: ArrayBuffer; x: Wasm }> = (async () => {
  const r = await fetch(`/engine/plak-engine.wasm?v=${ENGINE_BUILD}`);
  if (!r.ok) throw new Error("Il motore audio non si carica");
  const bytes = await r.arrayBuffer();
  const { instance } = await WebAssembly.instantiate(bytes, {});
  return { bytes, x: instance.exports as unknown as Wasm };
})();

const utf8 = new TextEncoder();
const ids = new Map<string, number>();
/** cyrb53, identico a `id53` in Rust. */
function id53(s: string): number {
  const known = ids.get(s);
  if (known !== undefined) return known;
  let a = 0xdeadbeef;
  let b = 0x41c6ce57;
  for (const c of utf8.encode(s)) {
    a = Math.imul(a ^ c, 2654435761);
    b = Math.imul(b ^ c, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  const id = 4294967296 * (2097151 & b) + (a >>> 0);
  ids.set(s, id);
  return id;
}

function compile(x: Wasm, json: string): Float64Array {
  const src = utf8.encode(json);
  const p = x.oe_alloc(src.length);
  new Uint8Array(x.memory.buffer).set(src, p);
  const c = x.oe_compile(p, src.length, 48000);
  x.oe_dealloc(p, src.length);
  try {
    const n = x.oe_compiled_len(c);
    if (!n) throw new Error(new TextDecoder().decode(new Uint8Array(x.memory.buffer, x.oe_error_ptr(c), x.oe_error_len(c))));
    return new Float64Array(x.memory.buffer, x.oe_compiled_ptr(c), n).slice();
  } finally {
    x.oe_compiled_free(c);
  }
}

function handle(m: ToWorker, { bytes, x }: { bytes: ArrayBuffer; x: Wasm }): void {
  switch (m.t) {
    case "connect":
      port?.close();
      port = m.port;
      port.onmessage = (e: MessageEvent) => {
        if (e.data.t === "need") stream.need(e.data.list);
        else if (e.data.t === "spare") stream.recycle(e.data.data);
      };
      port.postMessage({ t: "init", wasm: bytes });
      if (last) port.postMessage({ t: "apply", ...last });
      return;
    case "project": {
      const keys = new Set(m.assets.map(id53));
      for (const id of m.assets) {
        stream.register(id53(id), `/api/projects/${encodeURIComponent(m.id)}/assets/${encodeURIComponent(id)}/pcm`);
      }
      stream.keep(keys);
      revive();
      last = { words: compile(x, m.json), seq: m.seq };
      port?.postMessage({ t: "apply", ...last });
      return;
    }
    case "param":
      port?.postMessage({ t: "param", track: m.track === null ? 0 : id53(m.track), fx: m.fx === null ? 0 : id53(m.fx), name: m.name, value: m.value });
      return;
    case "rest":
      return stream.rest();
    case "seek":
    case "play":
      if (m.at !== null) stream.jump();
      revive();
      break;
  }
  port?.postMessage(m);
}
function revive(): void {
  for (const asset of stream.revive()) port?.postMessage({ t: "forget", asset });
}

// Finché il wasm non è pronto i comandi aspettano in fila; poi passano subito, sempre nell'ordine d'arrivo.
type Loaded = { bytes: ArrayBuffer; x: Wasm };
let loaded: Loaded | null = null;
let backlog: ToWorker[] = [];
function run(m: ToWorker, w: Loaded): void {
  try {
    handle(m, w);
  } catch (e) {
    post.postMessage({ t: "error", message: e instanceof Error ? e.message : String(e) });
  }
}
post.onmessage = ({ data }) => (loaded ? run(data, loaded) : void backlog.push(data));
ready.then(
  (w) => {
    loaded = w;
    for (const m of backlog) run(m, w);
    backlog = [];
  },
  () => post.postMessage({ t: "error", message: "Il motore audio non si carica.", fatal: true }),
);
