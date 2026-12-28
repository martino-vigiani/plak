/** Gli effetti detti a una persona: prima il gesto, poi il nome tecnico per chi lo cerca. */
import { AudioWaveform, Flame, Gauge, Waves, Repeat2, Radio, Box, MoveHorizontal, ChevronsDownUp, Filter, type LucideIcon } from "lucide-react";
import { t } from "../i18n.ts";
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
    name: t("Space"), tech: t("Reverb"), hint: t("From a room to a cathedral"), icon: Box, defaults: { space: "room", mix: 0.25, decay: 1.8, predelayMs: 15, damping: 0.5 }, amount: key("mix", 0),
    choice: { key: "space", label: t("Space type"), options: [["room", t("Room")], ["hall", t("Hall")], ["plate", t("Plate")], ["cathedral", t("Cathedral")]] },
    params: [{ key: "decay", label: t("How long"), min: 0.2, max: 12, log: true, text: sec }, { key: "predelayMs", label: t("Distance"), min: 0, max: 120, text: ms }, { key: "damping", label: t("Softness"), min: 0, max: 1, text: pct }],
    presets: [[t("Real room"), { space: "room", decay: 0.7, predelayMs: 6, damping: 0.6, mix: 0.18 }], [t("Record vocal"), { space: "plate", decay: 1.7, predelayMs: 28, damping: 0.4, mix: 0.22 }], [t("Cathedral##preset"), { space: "cathedral", decay: 6.5, predelayMs: 40, damping: 0.55, mix: 0.4 }]],
  },
  delay: {
    name: t("Echo"), tech: "Delay", hint: t("The sound comes back"), icon: Repeat2, defaults: { timeMs: 350, feedback: 0.35, mix: 0.25, pingpong: 0 }, amount: key("mix", 0),
    params: [{ key: "timeMs", label: t("How often"), min: 40, max: 1500, log: true, text: ms }, { key: "feedback", label: t("Repeats"), min: 0, max: 0.9, text: pct }, { key: "pingpong", label: t("Side to side"), min: 0, max: 1, text: (v) => t(v > 0.5 ? "yes" : "no") }],
    presets: [[t("Doubling"), { timeMs: 95, feedback: 0.05, mix: 0.3, pingpong: 0 }], [t("Left and right"), { timeMs: 380, feedback: 0.4, mix: 0.25, pingpong: 1 }], [t("Far away"), { timeMs: 620, feedback: 0.55, mix: 0.2, pingpong: 0 }]],
  },
  saturation: {
    name: t("Warmth"), tech: t("Saturation"), hint: t("From tape to distortion"), icon: Flame, defaults: { drive: 0.3, mix: 1 }, amount: key("drive", 0),
    params: [{ key: "mix", label: t("Blend"), min: 0, max: 1, text: pct }], presets: [[t("Tape"), { drive: 0.2, mix: 1 }], [t("Tubes"), { drive: 0.45, mix: 0.8 }], [t("Dirty"), { drive: 0.85, mix: 0.7 }]],
  },
  compressor: {
    name: t("Punch"), tech: t("Compression"), hint: t("Brings quiet and loud closer"), icon: Gauge, defaults: { threshold: -18, ratio: 3, attackMs: 10, releaseMs: 120, kneeDb: 6, makeupDb: 0 },
    amount: { get: (p) => clamp((-6 - n(p, "threshold", -6)) / 30), set: (v) => ({ threshold: -6 - 30 * v, ratio: 1.5 + 4 * v, makeupDb: 6 * v }) },
    params: [{ key: "threshold", label: t("Starts at"), min: -48, max: 0, text: db }, { key: "ratio", label: t("Strength"), min: 1, max: 12, text: (v) => `${num(v)} : 1` }, { key: "attackMs", label: t("Attack"), min: 0.5, max: 100, log: true, text: ms }, { key: "releaseMs", label: t("Release"), min: 20, max: 900, log: true, text: ms }, { key: "makeupDb", label: t("Volume after"), min: 0, max: 18, text: db }],
    presets: [[t("Upfront vocal"), { threshold: -22, ratio: 3.5, attackMs: 6, releaseMs: 90, makeupDb: 4 }], [t("Driving drums"), { threshold: -18, ratio: 4, attackMs: 24, releaseMs: 80, makeupDb: 4 }], [t("Light glue"), { threshold: -14, ratio: 1.8, attackMs: 30, releaseMs: 200, makeupDb: 1.5 }]],
  },
  chorus: {
    name: t("Chorus##effect"), tech: t("Chorus##tech"), hint: t("One track sounds like two"), icon: Waves, defaults: { rate: 0.8, depth: 0.4, mix: 0.4 }, amount: key("mix", 0),
    params: [{ key: "rate", label: t("Rate"), min: 0.05, max: 6, log: true, text: (v) => `${num(v, 2)} Hz` }, { key: "depth", label: t("Depth"), min: 0, max: 1, text: pct }], presets: [[t("Slight motion"), { rate: 0.4, depth: 0.25, mix: 0.3 }], [t("Eighties"), { rate: 0.9, depth: 0.6, mix: 0.5 }]],
  },
  tremolo: {
    name: "Tremolo", tech: "Tremolo", hint: t("Pulsing volume"), icon: AudioWaveform, defaults: { rate: 5, depth: 0.5 }, amount: key("depth", 0),
    params: [{ key: "rate", label: t("Rate"), min: 0.2, max: 16, log: true, text: (v) => `${num(v)} Hz` }], presets: [[t("Amp"), { rate: 5.5, depth: 0.45 }], [t("Slow"), { rate: 0.6, depth: 0.7 }]],
  },
  filter: {
    name: t("Filter"), tech: t("Filter"), hint: t("Muffled, phone, underwater"), icon: Filter, defaults: { mode: "lp", freq: 1000, q: 0.707 },
    amount: { label: t("Cutoff"), get: (p) => Math.log(n(p, "freq", 1000) / 60) / Math.log(16000 / 60), set: (v) => ({ freq: 60 * (16000 / 60) ** v }), text: (v) => hz(60 * (16000 / 60) ** v) },
    choice: { key: "mode", label: t("What gets through"), options: [["lp", t("Lows")], ["bp", t("Mids")], ["hp", t("Highs")]] },
    params: [{ key: "q", label: t("Resonance"), min: 0.3, max: 12, log: true, text: (v) => num(v) }], presets: [[t("Phone"), { mode: "bp", freq: 1600, q: 1.1 }], [t("Underwater"), { mode: "lp", freq: 480, q: 0.9 }], [t("Small radio"), { mode: "hp", freq: 700, q: 0.8 }]],
  },
  crush: {
    name: "Lo-fi", tech: "Bitcrusher", hint: t("Old-school sampler"), icon: Radio, defaults: { bits: 8, rateHz: 12000, mix: 1 }, amount: key("mix", 0),
    params: [{ key: "bits", label: t("Grain"), min: 3, max: 16, text: (v) => `${num(v, 0)} bit` }, { key: "rateHz", label: t("Clarity"), min: 2000, max: 44000, log: true, text: hz }], presets: [[t("Cassette"), { bits: 12, rateHz: 15000, mix: 0.7 }], [t("Video game"), { bits: 5, rateHz: 7000, mix: 1 }]],
  },
  width: {
    name: t("Width"), tech: t("Stereo width"), hint: t("Narrow or all around"), icon: MoveHorizontal, defaults: { width: 1 },
    amount: { get: (p) => n(p, "width", 1) / 2, set: (v) => ({ width: v * 2 }), text: (v) => (Math.abs(v - 0.5) < 0.02 ? t("unchanged") : v < 0.02 ? "mono" : pct(v * 2)) }, params: [], presets: [["Mono", { width: 0 }], [t("Wide"), { width: 1.5 }]],
  },
  duck: {
    name: t("Make room"), tech: "Sidechain", hint: t("Dips when another track plays"), icon: ChevronsDownUp, defaults: { source: "", amountDb: 8, attackMs: 10, releaseMs: 180 },
    amount: { get: (p) => n(p, "amountDb", 8) / 24, set: (v) => ({ amountDb: v * 24 }), text: (v) => `−${num(v * 24)} dB` },
    params: [{ key: "attackMs", label: t("Attack"), min: 1, max: 100, log: true, text: ms }, { key: "releaseMs", label: t("Recovery"), min: 40, max: 900, log: true, text: ms }], presets: [[t("Pumping"), { amountDb: 14, attackMs: 4, releaseMs: 260 }], [t("Subtle"), { amountDb: 4, attackMs: 12, releaseMs: 140 }]],
  },
};
export const MAIN: (keyof typeof EFFECTS)[] = ["reverb", "delay", "saturation", "compressor"];
export const EQ_DEFAULTS: Params = { lowGain: 0, lowFreq: 100, midGain: 0, midFreq: 1000, midQ: 0.8, highGain: 0, highFreq: 8000 };
export const EQ_PRESETS: [string, Params][] = [
  [t("Flat"), { lowGain: 0, midGain: 0, highGain: 0 }], [t("More air"), { highGain: 4, highFreq: 10000 }], [t("Less mud"), { midGain: -4, midFreq: 320, midQ: 1 }],
  [t("More body"), { lowGain: 4, lowFreq: 140 }], [t("Vocal forward"), { lowGain: -5, lowFreq: 110, midGain: 3, midFreq: 3000, midQ: 0.8, highGain: 2, highFreq: 9000 }],
];
/** L'ordine in cui il suono li attraversa quando si aggiungono da qui. */
const CHAIN: EffectType[] = ["eq", "filter", "compressor", "saturation", "crush", "chorus", "tremolo", "duck", "delay", "reverb", "width"];
export const chainIndex = (list: Effect[], type: EffectType): number => {
  const i = list.findIndex((e) => CHAIN.indexOf(e.type) > CHAIN.indexOf(type));
  return i < 0 ? list.length : i;
};
export const makeEffect = (type: EffectType, params: Params = {}): Effect => ({ id: newId("fx"), type, enabled: true, params: { ...(type === "eq" ? EQ_DEFAULTS : EFFECTS[type].defaults), ...params } });
