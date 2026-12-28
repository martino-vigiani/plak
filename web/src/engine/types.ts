/** Interfaccia del motore audio. Implementata in web/src/engine/index.ts, usata dalla UI. */
import type { Project } from "../types";

export interface Meter { peakL: number; peakR: number; rms: number } // lineari 0..1+

export interface AudioEngine {
  /** Da chiamare in un gesto dell'utente. Idempotente. */
  resume(): Promise<void>;
  /** Carica o aggiorna il progetto: fa la differenza da solo, non interrompe la riproduzione. */
  setProject(project: Project): void;
  play(from?: number): void;
  pause(): void;
  seek(seconds: number): void;
  setLoop(range: { start: number; end: number } | null): void;
  /** Cambi immediati mentre si trascina un controllo, senza passare dal server. */
  setTrackParam(trackId: string, param: "gainDb" | "pan" | "mute" | "solo", value: number | boolean): void;
  setEffectParam(trackId: string | "master", effectId: string, param: string, value: number | string): void;
  setMasterGain(db: number): void;
  /** Posizione udita (compensata per la latenza d'uscita, che con le AirPods è alta). */
  readonly position: number;
  readonly playing: boolean;
  readonly buffering: boolean;
  trackMeter(trackId: string): Meter;
  masterMeter(): Meter & { gainReductionDb: number };
  /** Spettro del master, 0..1 per banda logaritmica. */
  spectrum(out: Float32Array): void;
  /** Suona un frammento fuori dalla timeline (anteprima di strumenti e note). */
  audition(url: string, started?: () => void): Promise<void>;
  stopAudition(): void;
  on(event: "state" | "ended" | "error", cb: (detail?: unknown) => void): () => void;
}
