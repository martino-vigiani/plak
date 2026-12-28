import type { Job } from "../types.ts";

/** Ogni lavoro si riconosce da sé: che cos'è, di che colori suona, da che punto si divide in voci. */
export interface Look { title: string; done: string; voices?: string[]; from: number }
const VOICE = "#FF5A5F", DRUMS = "#0A0A0A", BASS = "#3B5BFF", GUITAR = "#F59E0B", KEYS = "#10B981", OTHER = "#8B5CF6";
/** Senza `voices` ha i colori di tutti gli strumenti. */
export const LOOKS: Record<string, Look> = {
  "import.url": { title: "Brano da YouTube", done: "Il brano è pronto", from: 0.3 }, "import.file": { title: "Brano da un file", done: "Il brano è pronto", from: 0.3 },
  separate: { title: "Separo gli strumenti", done: "Strumenti separati", from: 0 }, "separate.drums": { title: "Divido la batteria", done: "Batteria divisa", voices: [DRUMS, GUITAR, BASS, KEYS, OTHER], from: 0 },
  words: { title: "Ascolto le parole", done: "Testo pronto", voices: [VOICE], from: 0 }, remix: { title: "Intreccio i due brani", done: "Il remix è pronto", voices: [BASS, GUITAR], from: 0 },
  analyze: { title: "Ascolto tempo e accordi", done: "Tempo e accordi pronti", voices: [BASS], from: 0 }, transcribe: { title: "Trovo le note", done: "Le note sono pronte", voices: [KEYS], from: 0 },
  convert: { title: "Cambio strumento", done: "Strumento cambiato", voices: [KEYS], from: 0 }, accompany: { title: "Scrivo una parte", done: "La parte è pronta", voices: [KEYS], from: 0 },
  "generate.neural": { title: "Genero l'audio", done: "Audio pronto", voices: [OTHER], from: 0 }, attrezzo: { title: "Uso un attrezzo", done: "Attrezzo usato", voices: [OTHER], from: 0 },
  "attrezzo.codice": { title: "Provo un programma", done: "Programma provato", voices: [OTHER], from: 0 }, dissolve: { title: "Sciolgo le due basi", done: "Dissolvenza pronta", voices: [BASS, GUITAR], from: 0 },
  join: { title: "Attacco le due voci", done: "Voci attaccate", voices: [VOICE], from: 0 }, "request.check": { title: "Controllo la richiesta", done: "Richiesta controllata", voices: [VOICE, BASS], from: 0 },
  "attrezzo.prova": { title: "Provo un attrezzo", done: "Attrezzo provato", voices: [OTHER], from: 0 },
  seam: { title: "Riascolto il passaggio", done: "Passaggio ricontrollato", voices: [VOICE, BASS], from: 0 },
};
export const active = (j: Job): boolean => j.status === "running" || j.status === "queued";
/** Il progetto di un lavoro; un'importazione appena partita non ne ha ancora uno. */
export const home = (j: Job): string | null => j.projectId ?? (j.result?.projectId as string | undefined) ?? null;
