import type { InstrumentInfo } from "../src/types.ts";
const f = (family: string, tags: string, ...names: string[]): InstrumentInfo[] => names.map((n, i) => ({
  id: `${family}.${n}`.toLowerCase().normalize("NFD").replace(/[^a-z0-9.]+/g, "-"), name: n, family, tags: tags.split(" "),
  low: 24, high: 103, polyphonic: true, quality: ((i % 3) + 1) as 1 | 2 | 3, params: i === 0 ? { brightness: { min: 0, max: 1, default: 0.5, label: "Brightness" } } : {},
}));
export const instruments: InstrumentInfo[] = [
  ...f("Keys", "warm acoustic", "Grand piano", "Upright piano", "Rhodes electric piano", "Wurlitzer", "Clavinet", "Harpsichord", "Celesta"),
  ...f("Organs", "church sustained", "Pipe organ, full", "Pipe organ, flutes", "Hammond organ", "Harmonium"),
  ...f("Strings", "orchestra sustained", "String quartet", "String section", "Pizzicato strings", "Solo violin", "Solo cello", "Bowed double bass"),
  ...f("Woodwinds", "wood", "Flute", "Clarinet", "Oboe", "Alto sax", "Tenor sax"),
  ...f("Brass", "orchestra", "Brass section", "Muted trumpet", "French horn", "Trombone"),
  ...f("Guitars", "strings", "Acoustic guitar", "Classical guitar", "Clean electric guitar", "Distorted guitar"),
  ...f("Basses", "low", "Fingered electric bass", "Picked bass", "Pizzicato double bass", "Synth bass", "Sub 808"),
  ...f("Drums", "rhythm", "Acoustic drums", "Jazz drums with brushes", "TR-808", "TR-909", "Lo-fi drums"),
  ...f("Percussion", "rhythm", "Vibraphone", "Marimba", "Glockenspiel", "Congas"),
  ...f("Voices", "choir", "Mixed choir", "Children's choir"),
  ...f("Synth", "pad electronic", "Warm pad", "Glass pad", "Analog lead", "Digital pluck", "Night arpeggio"),
  ...f("World", "acoustic", "Sitar", "Koto", "Kalimba", "Accordion"),
];
