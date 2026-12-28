/** Messaggi tra pagina e worker. Quelli di trasporto proseguono tali e quali verso il worklet. */
export type ToWorker =
  | { t: "connect"; port: MessagePort }
  | { t: "project"; id: string; json: string; assets: string[]; seq: number }
  | { t: "param"; track: string | null; fx: string | null; name: string; value: number }
  | { t: "play"; at: number | null; tag: number }
  | { t: "pause"; tag: number }
  | { t: "seek"; at: number; tag: number }
  | { t: "loop"; start: number; end: number }
  | { t: "spectrum"; on: boolean }
  | { t: "rest" };

export type FromWorker = { t: "error"; message: string; /** non si sente più niente finché non si ricarica */ fatal?: boolean };
