import { t } from "../i18n.ts";
import type { Job } from "../types.ts";

/** Ogni lavoro si riconosce da sé: che cos'è, di che colori suona, da che punto si divide in voci. */
export interface Look { title: string; done: string; voices?: string[]; from: number }
const VOICE = "#FF5A5F", DRUMS = "#0A0A0A", BASS = "#3B5BFF", GUITAR = "#F59E0B", KEYS = "#10B981", OTHER = "#8B5CF6";
/** Senza `voices` ha i colori di tutti gli strumenti. */
export const LOOKS: Record<string, Look> = {
  "import.url": { title: t("Song from YouTube"), done: t("The song is ready"), from: 0.3 }, "import.file": { title: t("Song from a file"), done: t("The song is ready"), from: 0.3 },
  separate: { title: t("Separating the instruments"), done: t("Instruments separated"), from: 0 }, "separate.drums": { title: t("Splitting the drums"), done: t("Drums split"), voices: [DRUMS, GUITAR, BASS, KEYS, OTHER], from: 0 },
  words: { title: t("Listening to the words"), done: t("Lyrics ready"), voices: [VOICE], from: 0 }, remix: { title: t("Weaving the two songs together"), done: t("The remix is ready"), voices: [BASS, GUITAR], from: 0 },
  analyze: { title: t("Listening for tempo and chords"), done: t("Tempo and chords ready"), voices: [BASS], from: 0 }, transcribe: { title: t("Finding the notes"), done: t("The notes are ready"), voices: [KEYS], from: 0 },
  convert: { title: t("Changing the instrument"), done: t("Instrument changed"), voices: [KEYS], from: 0 }, accompany: { title: t("Writing a part"), done: t("The part is ready"), voices: [KEYS], from: 0 },
  "generate.neural": { title: t("Generating the audio"), done: t("Audio ready"), voices: [OTHER], from: 0 }, attrezzo: { title: t("Using a tool"), done: t("Tool used"), voices: [OTHER], from: 0 },
  "attrezzo.codice": { title: t("Trying a program"), done: t("Program tried"), voices: [OTHER], from: 0 }, dissolve: { title: t("Blending the two beats"), done: t("Crossfade ready"), voices: [BASS, GUITAR], from: 0 },
  join: { title: t("Joining the two vocals"), done: t("Vocals joined"), voices: [VOICE], from: 0 }, "request.check": { title: t("Checking the request"), done: t("Request checked"), voices: [VOICE, BASS], from: 0 },
  "attrezzo.prova": { title: t("Testing a tool"), done: t("Tool tested"), voices: [OTHER], from: 0 },
  "models.get": { title: t("Downloading a model"), done: t("Model ready"), voices: [OTHER], from: 0 },
  seam: { title: t("Listening to the transition again"), done: t("Transition checked"), voices: [VOICE, BASS], from: 0 },
};
/** Checks Claude makes along the way, one after every volume change: they are not worth a line, and if they fail the change is still there. */
export const QUIET = new Set(["change.heard", "remix.report"]);
export const active = (j: Job): boolean => j.status === "running" || j.status === "queued";
/** Il progetto di un lavoro; un'importazione appena partita non ne ha ancora uno. */
export const home = (j: Job): string | null => j.projectId ?? (j.result?.projectId as string | undefined) ?? null;
