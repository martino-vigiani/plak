/** Dal tempo del contesto audio a quello che si sente adesso, senza allocare a ogni fotogramma. */
export class AudibleClock {
  private offset = 0; // secondi: tempo udito = performance.now() / 1000 + offset
  private set = false;
  /** Ultima latenza d'uscita nota: vale finché non se ne misura un'altra (con le AirPods ~0,2 s). All'inizio si sta larghi. */
  private latency = 0.25;
  /** Nei primi ~80 ms dopo una ripresa Chrome riporta una latenza finta di ~20 ms (misurato). */
  private deaf = 0;

  /** Da chiamare qualche volta al secondo: getOutputTimestamp crea un oggetto. */
  sync(ctx: AudioContext): void {
    const now = performance.now() / 1000;
    if (now < this.deaf) return;
    const ts = ctx.getOutputTimestamp();
    const time = ts.contextTime ?? 0;
    const at = (ts.performanceTime ?? 0) / 1000;
    if (!time || !at || now - at > 0.3) return;
    const measured = time - at;
    const d = measured - this.offset;
    // un cambio di dispositivo o un risveglio si prende subito, il tremolio si filtra
    if (!this.set || Math.abs(d) > 0.04) this.offset = measured;
    else this.offset += d * 0.15;
    this.set = true;
    this.latency = Math.max(0, ctx.currentTime - now - this.offset);
  }
  reset(): void {
    this.set = false;
    this.deaf = performance.now() / 1000 + 0.12;
  }
  now(ctx: AudioContext): number {
    if (!this.set || ctx.state !== "running") return ctx.currentTime - Math.max(this.latency, ctx.outputLatency || 0);
    return Math.min(performance.now() / 1000 + this.offset, ctx.currentTime);
  }
}

/** Storia della testina: ogni discontinuità con il momento in cui si sentirà. */
export class Playhead {
  private static readonly N = 128;
  private t = new Float64Array(Playhead.N);
  private pos = new Float64Array(Playhead.N);
  private rolling = new Uint8Array(Playhead.N);
  private tag = new Float64Array(Playhead.N);
  private head = 0; // prossima scrittura
  private cur = -1; // quella che si sente
  private last = 0;
  /** Salto chiesto e non ancora udito: il cursore è già lì. */
  private target = 0;
  private targetTag = 0;

  push(t: number, pos: number, rolling: boolean, tag: number): void {
    const i = this.head++ % Playhead.N;
    this.t[i] = t;
    this.pos[i] = pos;
    this.rolling[i] = rolling ? 1 : 0;
    this.tag[i] = tag;
    if (this.head - this.cur > Playhead.N) this.cur = this.head - Playhead.N;
  }
  jump(to: number, tag: number): void {
    this.target = to;
    this.targetTag = tag;
  }
  clear(at: number): void {
    this.head = 0;
    this.cur = -1;
    this.last = at;
    this.target = at;
    this.targetTag = Infinity;
  }
  at(now: number): number {
    while (this.cur + 1 < this.head && this.t[(this.cur + 1) % Playhead.N]! <= now) {
      this.cur++;
      this.last = -Infinity;
    }
    const i = this.cur % Playhead.N;
    if (this.cur < 0 || this.tag[i]! < this.targetTag) return this.target;
    if (!this.rolling[i]) return this.pos[i]!;
    // mai all'indietro dentro lo stesso tratto
    this.last = Math.max(this.last, this.pos[i]! + (now - this.t[i]!));
    return this.last;
  }
}
