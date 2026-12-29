/** Specchio di server/plak/core/models.py. Tempi in secondi sulla timeline. */
export type Role =
  | "mix" | "vocals" | "drums" | "bass" | "guitar" | "piano" | "other"
  | "kick" | "snare" | "toms" | "hihat" | "cymbals"
  | "keys" | "strings" | "brass" | "winds" | "synth" | "pad" | "lead" | "fx";

export type EffectType =
  | "eq" | "filter" | "compressor" | "saturation" | "reverb" | "delay"
  | "chorus" | "tremolo" | "crush" | "width" | "duck";

export interface Note { id: string; pitch: number; start: number; duration: number; velocity: number }
export interface Effect { id: string; type: EffectType; enabled: boolean; params: Record<string, number | string> }
export interface AutomationPoint { time: number; value: number }

export interface Clip {
  id: string; name: string;
  start: number; offset: number; duration: number;
  gainDb: number; fadeIn: number; fadeOut: number; muted: boolean;
  assetId: string | null;
  transpose: number; stretch: number;
  notes: Note[] | null;
  renderAssetId: string | null;
  renderStatus: "ready" | "pending" | "error";
}

export interface Track {
  id: string; name: string; kind: "audio" | "midi"; role: Role; color: string;
  gainDb: number; pan: number; mute: boolean; solo: boolean;
  instrument: string | null;
  instrumentParams: Record<string, number | string>;
  clips: Clip[]; effects: Effect[];
  automation: Record<string, AutomationPoint[]>;
  origin: string;
}

/** Da dove parte una variante. La madre può non esserci più. */
export interface Parent { id: string; /** l'ultima modifica che ha in comune con la madre, 0 = nessuna */ revision: number; label: string; song: string; time: number }

/** Un segnaposto lasciato ascoltando: un punto, o un tratto se c'è `end`. */
export interface Marker { id: string; start: number; end: number | null; text: string; by: "utente" | "claude" }

export interface Project {
  parent?: Parent | null;
  id: string; name: string; created: number; updated: number; revision: number;
  bpm: number; timeSignature: [number, number]; key: string; duration: number;
  beats: number[]; downbeats: number[];
  chords: { start: number; end: number; name: string }[];
  sections: { start: number; end: number; label: string }[];
  /** in ordine di tempo */
  markers: Marker[];
  source: { url: string | null; title: string; artist: string; thumbnail: string | null };
  master: { gainDb: number; effects: Effect[]; limiter: boolean; ceilingDb: number };
  tracks: Track[];
}

export interface ProjectSummary {
  id: string; name: string; updated: number; bpm: number; key: string; duration: number;
  trackCount: number; source: Project["source"]; parent?: Parent | null;
  /** The songs a remix is made from. */
  songs?: string[];
  /** ~200 valori 0..1 per la miniatura */
  overview: number[];
}

export interface Job {
  id: string; type: string; projectId: string | null; /** Il progetto della conversazione in cui Claude l'ha fatto partire. */ chat?: string | null;
  status: "queued" | "running" | "done" | "error" | "cancelled";
  progress: number; message: string;
  params: Record<string, unknown>; result: Record<string, unknown> | null; error: string | null; detail?: string | null; created: number;
}

export interface InstrumentInfo {
  id: string; name: string; family: string; familyName?: string; englishName?: string; tags: string[];
  low: number; high: number; polyphonic: boolean; quality: 1 | 2 | 3;
  params: Record<string, { min?: number; max?: number; default: number | string; options?: string[]; optionLabels?: Record<string, string>; label?: string }>;
}

/** Il player suona questo asset. */
export const playableAsset = (c: Clip): string | null => c.renderAssetId ?? c.assetId;

/** Ciò che si mostra di una traccia salvata, da sola o dentro a un insieme. */
export interface SavedPiece { trackId: string; name: string; note: string; kind: Track["kind"]; instrument: string | null; role: Role; color: string; effects: string[]; notes: number }
/** Una traccia col segnalibro, o un insieme: un momento con dentro le tracce che lo fanno (`pieces`) e il testo per rifarlo (`note`). */
export interface SavedTrack extends Omit<SavedPiece, "trackId" | "kind"> {
  id: string; created: number; projectId: string; projectName: string; trackId: string | null; bpm: number; key: string;
  kind: Track["kind"] | "insieme"; pieces?: SavedPiece[]; start?: number; end?: number; heard?: boolean;
}
