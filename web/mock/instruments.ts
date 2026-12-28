import type { InstrumentInfo } from "../src/types.ts";
const f = (family: string, tags: string, ...names: string[]): InstrumentInfo[] => names.map((n, i) => ({
  id: `${family}.${n}`.toLowerCase().normalize("NFD").replace(/[^a-z0-9.]+/g, "-"), name: n, family, tags: tags.split(" "),
  low: 24, high: 103, polyphonic: true, quality: ((i % 3) + 1) as 1 | 2 | 3, params: i === 0 ? { brightness: { min: 0, max: 1, default: 0.5, label: "Brillantezza" } } : {},
}));
export const instruments: InstrumentInfo[] = [
  ...f("Tastiere", "caldo acustico", "Pianoforte a coda", "Pianoforte verticale", "Piano elettrico Rhodes", "Wurlitzer", "Clavinet", "Clavicembalo", "Celesta"),
  ...f("Organi", "chiesa sostenuto", "Organo a canne, pieno", "Organo a canne, flauti", "Organo Hammond", "Armonium"),
  ...f("Archi", "orchestra sostenuto", "Quartetto d'archi", "Sezione d'archi", "Archi pizzicati", "Violino solo", "Violoncello solo", "Contrabbasso con arco"),
  ...f("Fiati", "legni", "Flauto", "Clarinetto", "Oboe", "Sax contralto", "Sax tenore"),
  ...f("Ottoni", "orchestra", "Sezione di ottoni", "Tromba con sordina", "Corno francese", "Trombone"),
  ...f("Chitarre", "corde", "Chitarra acustica", "Chitarra classica", "Chitarra elettrica pulita", "Chitarra distorta"),
  ...f("Bassi", "grave", "Basso elettrico con le dita", "Basso con plettro", "Contrabbasso pizzicato", "Basso synth", "Sub 808"),
  ...f("Batterie", "ritmo", "Batteria acustica", "Batteria jazz con spazzole", "TR-808", "TR-909", "Batteria lo-fi"),
  ...f("Percussioni", "ritmo", "Vibrafono", "Marimba", "Glockenspiel", "Congas"),
  ...f("Voci", "coro", "Coro misto", "Coro di voci bianche"),
  ...f("Synth", "pad elettronico", "Pad caldo", "Pad di vetro", "Lead analogico", "Pluck digitale", "Arpeggio notturno"),
  ...f("Dal mondo", "acustico", "Sitar", "Koto", "Kalimba", "Fisarmonica"),
];
