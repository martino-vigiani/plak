// AudioWorklet: ospita il wasm. JavaScript semplice perché Vite lo serve così com'è (new URL in index.ts).
// Comandi e PCM arrivano dal worker su una porta sola, quindi sempre in ordine; lo stato va alla pagina.

const BLOCK = 128;
const EVERY = 6; // blocchi tra due messaggi di stato (16 ms)
const PLAN = 8; // blocchi tra due piani di lettura (21 ms)
const STATE = 80; // 72 numeri del motore + 8 del worklet
const BANDS = 64;

class Plak extends AudioWorkletProcessor {
  constructor() {
    super();
    this.x = null; // esportazioni del wasm
    this.e = 0;
    this.buf = null;
    this.seq = 0;
    this.tracks = 0;
    this.wantSpectrum = false;
    this.blocks = 0;
    this.spare = [];
    this.alive = true;
    this.port.onmessage = ({ data }) => {
      if (data.port) {
        this.link = data.port;
        this.link.onmessage = (m) => this.receive(m.data);
      } else if (data.close) {
        this.alive = false;
        this.link?.close();
      } else if (data.spare && this.spare.length < 40) this.spare.push(data.spare);
    };
  }

  /** Le viste vanno rifatte quando la memoria del wasm cresce. */
  views() {
    const b = this.x.memory.buffer;
    if (this.buf === b) return;
    this.buf = b;
    this.f32 = new Float32Array(b);
    this.f64 = new Float64Array(b);
    this.u8 = new Uint8Array(b);
  }

  receive(m) {
    if (m.t === "init") {
      try {
        this.init(m);
      } catch (e) {
        this.x = null;
        this.port.postMessage({ failed: String(e) });
      }
      return;
    }
    const { x, e } = this;
    if (!x) return;
    this.obey(m, x, e);
  }

  init(m) {
    this.x = new WebAssembly.Instance(new WebAssembly.Module(m.wasm), {}).exports;
    this.e = this.x.oe_new(sampleRate);
    this.scratch = this.x.oe_alloc(4096);
    this.state = this.x.oe_alloc(72 * 8) / 8;
    this.meters = this.x.oe_alloc((4 + 3 * 1024) * 4) / 4;
    this.bands = this.x.oe_alloc(BANDS * 4) / 4;
    this.views();
  }

  obey(m, x, e) {
    switch (m.t) {
      case "chunk": {
        const p = x.oe_chunk_ptr(e, m.asset, m.chunk);
        if (p) {
          this.views();
          this.f32.set(m.data, p / 4);
          x.oe_chunk_ready(e, m.asset, m.chunk, m.frames);
        }
        this.link.postMessage({ t: "spare", data: m.data }, [m.data.buffer]);
        return;
      }
      case "apply": {
        const p = x.oe_alloc(m.words.byteLength);
        this.views();
        this.f64.set(m.words, p / 8);
        x.oe_apply(e, p, m.words.length);
        x.oe_dealloc(p, m.words.byteLength);
        this.seq = m.seq;
        break;
      }
      case "param": {
        this.views();
        for (let i = 0; i < m.name.length; i++) this.u8[this.scratch + i] = m.name.charCodeAt(i);
        x.oe_set_param(e, m.track, m.fx, this.scratch, m.name.length, m.value);
        return;
      }
      case "play":
        x.oe_tag(e, m.tag);
        x.oe_play(e, m.at === null ? NaN : m.at * sampleRate);
        break;
      case "pause":
        x.oe_tag(e, m.tag);
        x.oe_pause(e);
        break;
      case "seek":
        x.oe_tag(e, m.tag);
        x.oe_seek(e, m.at * sampleRate);
        break;
      case "loop":
        x.oe_loop(e, m.start * sampleRate, m.end * sampleRate);
        break;
      case "forget":
        x.oe_forget(e, m.asset);
        break;
      case "spectrum":
        this.wantSpectrum = m.on;
        return;
    }
    this.plan();
  }

  plan() {
    const n = this.x.oe_plan(this.e, 0);
    this.views();
    if (!n) return;
    const at = this.x.oe_requests(this.e) / 8;
    const list = this.f64.slice(at, at + 2 * n);
    this.link.postMessage({ t: "need", list }, [list.buffer]);
  }

  process(_, [out]) {
    if (!this.alive) return false;
    const { x, e } = this;
    if (!x) return true;
    x.oe_process(e);
    this.views();
    const o = x.oe_out(e) / 4;
    const { f32 } = this;
    const [l, r] = out;
    for (let i = 0; i < BLOCK; i++) l[i] = f32[o + i];
    if (r) for (let i = 0; i < BLOCK; i++) r[i] = f32[o + BLOCK + i];
    if (this.blocks % PLAN === 0) this.plan();
    if (this.blocks % EVERY === 0) this.report();
    this.blocks++;
    return true;
  }

  report() {
    const { x, e } = this;
    x.oe_state(e, this.state * 8);
    const n = x.oe_meters(e, this.meters * 4, 4 + 3 * 1024);
    if (this.wantSpectrum) x.oe_spectrum(e, this.bands * 4);
    this.views();
    const size = STATE + BANDS + 4 + 3 * n;
    let d = this.spare.pop();
    if (!d || d.length !== size) d = new Float64Array(size);
    const { f64, f32, state, meters, bands } = this;
    for (let i = 0; i < 72; i++) d[i] = f64[state + i];
    // da frame del motore a tempo del contesto
    d[72] = (currentFrame + BLOCK - f64[state]) / sampleRate;
    d[73] = this.seq;
    d[74] = n;
    for (let i = 0; i < BANDS; i++) d[STATE + i] = f32[bands + i];
    for (let i = 0; i < 4 + 3 * n; i++) d[STATE + BANDS + i] = f32[meters + i];
    this.port.postMessage(d, [d.buffer]);
  }
}

registerProcessor("plak", Plak);
