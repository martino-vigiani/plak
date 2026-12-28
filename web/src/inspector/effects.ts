/** Gli effetti detti a una persona: prima il gesto, poi il nome tecnico per chi lo cerca. */
import { AudioWaveform, Flame, Gauge, Waves, Repeat2, Radio, Box, MoveHorizontal, ChevronsDownUp, Filter, type LucideIcon } from "lucide-react";
import { num } from "../model/format.ts";
import { newId } from "../model/ops.ts";
import type { Effect, EffectType } from "../types.ts";

type Params = Record<string, number | string>;
export interface ParamDef { key: string; label: string; min: number; max: number; log?: boolean; text: (v: number) => string }
export interface ChoiceDef { key: string; label: string; options: [string, string][] }
export interface EffectDef {
  name: string; tech: string; hint: string; icon: LucideIcon; defaults: Params;
  /** Il gesto principale, da 0 a 1. */
  amount: { get: (p: Params) => number; set: (v: number) => Params; text?: (v: number) => string; label?: string };
  params: ParamDef[]; choice?: ChoiceDef; presets: [string, Params][];
}
const pct = (v: number) => `${Math.round(v * 100)}%`;
const ms = (v: number) => `${num(v, 0)} ms`;
const hz = (v: number) => (v >= 1000 ? `${num(v / 1000)} kHz` : `${num(v, 0)} Hz`);
const sec = (v: number) => `${num(v)} s`;
const db = (v: number) => `${num(v)} dB`;
const n = (p: Params, k: string, d: number) => (typeof p[k] === "number" ? (p[k] as number) : d);
const key = (k: string, d: number) => ({ get: (p: Params) => n(p, k, d), set: (v: number): Params => ({ [k]: v }) });
const clamp = (v: number) => Math.max(0, Math.min(1, v));

export const EFFECTS: Record<Exclude<EffectType, "eq">, EffectDef> = {
  reverb: {
    name: "Spazio", tech: "Riverbero", hint: "Dalla stanza alla cattedrale", icon: Box, defaults: { space: "room", mix: 0.25, decay: 1.8, predelayMs: 15, damping: 0.5 }, amount: key("mix", 0),
    choice: { key: "space", label: "Ambiente", options: [["room", "Stanza"], ["hall", "Sala"], ["plate", "Piastra"], ["cathedral", "Duomo"]] },
    params: [{ key: "decay", label: "Quanto dura", min: 0.2, max: 12, log: true, text: sec }, { key: "predelayMs", label: "Distanza", min: 0, max: 120, text: ms }, { key: "damping", label: "Morbidezza", min: 0, max: 1, text: pct }],
    presets: [["Stanza vera", { space: "room", decay: 0.7, predelayMs: 6, damping: 0.6, mix: 0.18 }], ["Voce da disco", { space: "plate", decay: 1.7, predelayMs: 28, damping: 0.4, mix: 0.22 }], ["Cattedrale", { space: "cathedral", decay: 6.5, predelayMs: 40, damping: 0.55, mix: 0.4 }]],
  },
  delay: {
    name: "Eco", tech: "Delay", hint: "Il suono che ritorna", icon: Repeat2, defaults: { timeMs: 350, feedback: 0.35, mix: 0.25, pingpong: 0 }, amount: key("mix", 0),
    params: [{ key: "timeMs", label: "Ogni quanto", min: 40, max: 1500, log: true, text: ms }, { key: "feedback", label: "Quante volte", min: 0, max: 0.9, text: pct }, { key: "pingpong", label: "Da un lato all'altro", min: 0, max: 1, text: (v) => (v > 0.5 ? "sì" : "no") }],
    presets: [["Raddoppio", { timeMs: 95, feedback: 0.05, mix: 0.3, pingpong: 0 }], ["Destra e sinistra", { timeMs: 380, feedback: 0.4, mix: 0.25, pingpong: 1 }], ["Lontano", { timeMs: 620, feedback: 0.55, mix: 0.2, pingpong: 0 }]],
  },
  saturation: {
    name: "Calore", tech: "Saturazione", hint: "Dal nastro alla distorsione", icon: Flame, defaults: { drive: 0.3, mix: 1 }, amount: key("drive", 0),
    params: [{ key: "mix", label: "Quanto si mescola", min: 0, max: 1, text: pct }], presets: [["Nastro", { drive: 0.2, mix: 1 }], ["Valvole", { drive: 0.45, mix: 0.8 }], ["Sporco", { drive: 0.85, mix: 0.7 }]],
  },
  compressor: {
    name: "Compattezza", tech: "Compressione", hint: "Avvicina i piano ai forte", icon: Gauge, defaults: { threshold: -18, ratio: 3, attackMs: 10, releaseMs: 120, kneeDb: 6, makeupDb: 0 },
    amount: { get: (p) => clamp((-6 - n(p, "threshold", -6)) / 30), set: (v) => ({ threshold: -6 - 30 * v, ratio: 1.5 + 4 * v, makeupDb: 6 * v }) },
    params: [{ key: "threshold", label: "Da che volume agisce", min: -48, max: 0, text: db }, { key: "ratio", label: "Con che forza", min: 1, max: 12, text: (v) => `${num(v)} : 1` }, { key: "attackMs", label: "Attacco", min: 0.5, max: 100, log: true, text: ms }, { key: "releaseMs", label: "Rilascio", min: 20, max: 900, log: true, text: ms }, { key: "makeupDb", label: "Volume dopo", min: 0, max: 18, text: db }],
    presets: [["Voce presente", { threshold: -22, ratio: 3.5, attackMs: 6, releaseMs: 90, makeupDb: 4 }], ["Batteria che spinge", { threshold: -18, ratio: 4, attackMs: 24, releaseMs: 80, makeupDb: 4 }], ["Colla leggera", { threshold: -14, ratio: 1.8, attackMs: 30, releaseMs: 200, makeupDb: 1.5 }]],
  },
  chorus: {
    name: "Coro", tech: "Chorus", hint: "Una traccia che sembra due", icon: Waves, defaults: { rate: 0.8, depth: 0.4, mix: 0.4 }, amount: key("mix", 0),
    params: [{ key: "rate", label: "Velocità", min: 0.05, max: 6, log: true, text: (v) => `${num(v, 2)} Hz` }, { key: "depth", label: "Profondità", min: 0, max: 1, text: pct }], presets: [["Appena mosso", { rate: 0.4, depth: 0.25, mix: 0.3 }], ["Anni Ottanta", { rate: 0.9, depth: 0.6, mix: 0.5 }]],
  },
  tremolo: {
    name: "Tremolo", tech: "Tremolo", hint: "Il volume che pulsa", icon: AudioWaveform, defaults: { rate: 5, depth: 0.5 }, amount: key("depth", 0),
    params: [{ key: "rate", label: "Velocità", min: 0.2, max: 16, log: true, text: (v) => `${num(v)} Hz` }], presets: [["Amplificatore", { rate: 5.5, depth: 0.45 }], ["Lento", { rate: 0.6, depth: 0.7 }]],
  },
  filter: {
    name: "Filtro", tech: "Filtro", hint: "Ovattato, telefono, sott'acqua", icon: Filter, defaults: { mode: "lp", freq: 1000, q: 0.707 },
    amount: { label: "Punto di taglio", get: (p) => Math.log(n(p, "freq", 1000) / 60) / Math.log(16000 / 60), set: (v) => ({ freq: 60 * (16000 / 60) ** v }), text: (v) => hz(60 * (16000 / 60) ** v) },
    choice: { key: "mode", label: "Cosa passa", options: [["lp", "I bassi"], ["bp", "Il centro"], ["hp", "Gli acuti"]] },
    params: [{ key: "q", label: "Risonanza", min: 0.3, max: 12, log: true, text: (v) => num(v) }], presets: [["Telefono", { mode: "bp", freq: 1600, q: 1.1 }], ["Sott'acqua", { mode: "lp", freq: 480, q: 0.9 }], ["Radiolina", { mode: "hp", freq: 700, q: 0.8 }]],
  },
  crush: {
    name: "Lo-fi", tech: "Bitcrusher", hint: "Campionatore di una volta", icon: Radio, defaults: { bits: 8, rateHz: 12000, mix: 1 }, amount: key("mix", 0),
    params: [{ key: "bits", label: "Grana", min: 3, max: 16, text: (v) => `${num(v, 0)} bit` }, { key: "rateHz", label: "Nitidezza", min: 2000, max: 44000, log: true, text: hz }], presets: [["Cassetta", { bits: 12, rateHz: 15000, mix: 0.7 }], ["Videogioco", { bits: 5, rateHz: 7000, mix: 1 }]],
  },
  width: {
    name: "Ampiezza", tech: "Larghezza stereo", hint: "Stretto al centro o tutto intorno", icon: MoveHorizontal, defaults: { width: 1 },
    amount: { get: (p) => n(p, "width", 1) / 2, set: (v) => ({ width: v * 2 }), text: (v) => (Math.abs(v - 0.5) < 0.02 ? "com'è" : v < 0.02 ? "mono" : pct(v * 2)) }, params: [], presets: [["Mono", { width: 0 }], ["Largo", { width: 1.5 }]],
  },
  duck: {
    name: "Fai spazio", tech: "Sidechain", hint: "Si abbassa quando suona un'altra traccia", icon: ChevronsDownUp, defaults: { source: "", amountDb: 8, attackMs: 10, releaseMs: 180 },
    amount: { get: (p) => n(p, "amountDb", 8) / 24, set: (v) => ({ amountDb: v * 24 }), text: (v) => `−${num(v * 24)} dB` },
    params: [{ key: "attackMs", label: "Attacco", min: 1, max: 100, log: true, text: ms }, { key: "releaseMs", label: "Ritorno", min: 40, max: 900, log: true, text: ms }], presets: [["Pompa", { amountDb: 14, attackMs: 4, releaseMs: 260 }], ["Discreto", { amountDb: 4, attackMs: 12, releaseMs: 140 }]],
  },
};
export const MAIN: (keyof typeof EFFECTS)[] = ["reverb", "delay", "saturation", "compressor"];
export const EQ_DEFAULTS: Params = { lowGain: 0, lowFreq: 100, midGain: 0, midFreq: 1000, midQ: 0.8, highGain: 0, highFreq: 8000 };
export const EQ_PRESETS: [string, Params][] = [
  ["Piatto", { lowGain: 0, midGain: 0, highGain: 0 }], ["Più aria", { highGain: 4, highFreq: 10000 }], ["Meno fango", { midGain: -4, midFreq: 320, midQ: 1 }],
  ["Più corpo", { lowGain: 4, lowFreq: 140 }], ["Voce avanti", { lowGain: -5, lowFreq: 110, midGain: 3, midFreq: 3000, midQ: 0.8, highGain: 2, highFreq: 9000 }],
];
/** L'ordine in cui il suono li attraversa quando si aggiungono da qui. */
const CHAIN: EffectType[] = ["eq", "filter", "compressor", "saturation", "crush", "chorus", "tremolo", "duck", "delay", "reverb", "width"];
export const chainIndex = (list: Effect[], type: EffectType): number => {
  const i = list.findIndex((e) => CHAIN.indexOf(e.type) > CHAIN.indexOf(type));
  return i < 0 ? list.length : i;
};
export const makeEffect = (type: EffectType, params: Params = {}): Effect => ({ id: newId("fx"), type, enabled: true, params: { ...(type === "eq" ? EQ_DEFAULTS : EFFECTS[type].defaults), ...params } });
