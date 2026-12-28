// Rende un progetto col wasm, come il worklet ma fuori dal browser.
// uso: node wasm.mjs <cartella con project.json, *.f32> <frame iniziale> <frame finale> [--bench]
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const [dir, first, last, bench] = process.argv.slice(2);
const wasm = readFileSync(new URL("../../web/public/engine/plak-engine.wasm", import.meta.url));
const { instance } = await WebAssembly.instantiate(wasm, {});
const x = instance.exports;
const u8 = () => new Uint8Array(x.memory.buffer);

const json = readFileSync(join(dir, "project.json"));
const p = x.oe_alloc(json.length);
u8().set(json, p);
const c = x.oe_compile(p, json.length, 48000);
const n = x.oe_compiled_len(c);
if (!n) throw new Error(Buffer.from(u8().slice(x.oe_error_ptr(c), x.oe_error_ptr(c) + x.oe_error_len(c))).toString());
const e = x.oe_new(48000);
x.oe_apply(e, x.oe_compiled_ptr(c), n);

const assets = new Map();
for (const t of JSON.parse(json).tracks) for (const k of t.clips) {
  const id = k.renderAssetId ?? k.assetId;
  if (!id || !existsSync(join(dir, id + ".f32"))) continue;
  const b = Buffer.from(id);
  u8().set(b, p);
  const raw = readFileSync(join(dir, id + ".f32"));
  assets.set(x.oe_id(p, b.length), new Float32Array(raw.buffer, raw.byteOffset, raw.length / 4));
}
const CH = x.oe_chunk_frames();
const pre = x.oe_preroll(e), skip = pre + x.oe_latency(e);
const frames = last - first;
x.oe_start_exact(e, first - pre, +last);
const out = new Float32Array(frames * 2);
const times = [];
for (let done = -skip, b = 0; done < frames; done += 128, b++) {
  if (b % 8 === 0) {
    const k = x.oe_plan(e, 32768);
    const req = Array.from(new Float64Array(x.memory.buffer, x.oe_requests(e), 2 * k));
    for (let i = 0; i < k; i++) {
      const q = x.oe_chunk_ptr(e, req[2 * i], req[2 * i + 1]);
      const src = assets.get(req[2 * i]).subarray(req[2 * i + 1] * CH * 2, (req[2 * i + 1] + 1) * CH * 2);
      const dst = new Float32Array(x.memory.buffer, q, CH * 2);
      dst.set(src);
      x.oe_chunk_ready(e, req[2 * i], req[2 * i + 1], src.length / 2);
    }
  }
  const t = performance.now();
  x.oe_process(e);
  times.push(performance.now() - t);
  const o = new Float32Array(x.memory.buffer, x.oe_out(e), 256);
  for (let i = Math.max(0, -done); i < 128 && done + i < frames; i++) {
    out[2 * (done + i)] = o[i];
    out[2 * (done + i) + 1] = o[128 + i];
  }
}
if (!bench) writeFileSync(join(dir, "wasm.f32"), Buffer.from(out.buffer));
const s = times.slice(200).sort((a, b) => a - b);
const q = 128 / 48; // ms per quantum
const pct = (v) => +((v / q) * 100).toFixed(2);
console.log(JSON.stringify({ media: pct(s.reduce((a, b) => a + b, 0) / s.length), p50: pct(s[s.length >> 1]), p99: pct(s[Math.floor(s.length * 0.99)]), max: pct(s[s.length - 1]), mb: x.memory.buffer.byteLength / 1e6 }));
