/** Lettura dei file `.peaks` (formato nel contratto). */
export interface PeakLevel { framesPerBucket: number; count: number; at: number }
export interface Peaks { bytes: Uint8Array; signed: Int8Array; levels: PeakLevel[]; duration: number; gain: number }

export function parsePeaks(buf: ArrayBuffer): Peaks {
  const v = new DataView(buf);
  if (buf.byteLength < 12 || v.getUint32(0, false) !== 0x4f54504b) throw new Error("Forma d'onda illeggibile");
  const n = v.getUint32(8, true);
  const levels: PeakLevel[] = [];
  for (let i = 0; i < n; i++) levels.push({ framesPerBucket: v.getUint32(12 + i * 8, true), count: v.getUint32(16 + i * 8, true), at: 0 });
  // I dati dei livelli stanno di seguito alle intestazioni; se fossero intercalati, le misure non tornerebbero.
  let at = 12 + n * 8;
  for (const l of levels) { l.at = at; at += l.count * 6; }
  if (at !== buf.byteLength) {
    at = 12;
    for (const l of levels) {
      l.framesPerBucket = v.getUint32(at, true); l.count = v.getUint32(at + 4, true); l.at = at + 8;
      at += 8 + l.count * 6;
    }
  }
  const bytes = new Uint8Array(buf), signed = new Int8Array(buf);
  const top = levels[levels.length - 1] as PeakLevel, base = levels[0] as PeakLevel;
  let max = 1;
  for (let i = 0; i < top.count; i++) {
    const o = top.at + i * 6;
    max = Math.max(max, Math.abs(signed[o] as number), Math.abs(signed[o + 1] as number));
  }
  // Le tracce piano restano leggibili senza fingere che siano forti.
  return { bytes, signed, levels, duration: (base.count * base.framesPerBucket) / 48000, gain: Math.min(1.9, Math.max(1, 0.9 * 127 / max)) };
}

export function rmsAt(p: Peaks, t: number): number {
  const l = p.levels[1] ?? p.levels[0];
  if (!l || t < 0) return 0;
  const i = Math.floor((t * 48000) / l.framesPerBucket);
  return i < l.count ? (p.bytes[l.at + i * 6 + 2] as number) / 255 : 0;
}
