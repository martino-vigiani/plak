import { language, locale, t } from "../i18n.ts";

export const clock = (s: number, tenths = false): string => {
  const v = Math.max(0, s);
  const m = Math.floor(v / 60);
  const r = v - m * 60;
  const sec = tenths ? (Math.floor(r * 10) / 10).toFixed(1).padStart(4, "0") : String(Math.floor(r)).padStart(2, "0");
  return `${m}:${sec}`;
};
const nf = (d: number) => new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: d });
const f0 = nf(0), f1 = nf(1), f2 = nf(2);
export const num = (v: number, digits: 0 | 1 | 2 = 1): string => (digits === 0 ? f0 : digits === 1 ? f1 : f2).format(v).replace("-", "−");
export const signed = (v: number, digits: 0 | 1 | 2 = 1): string => (v > 0.049 ? "+" : "") + num(Math.abs(v) < 0.05 ? 0 : v, digits);

/** Sizes as macOS writes them. */
export const bytes = (n: number): string => (n >= 1e9 ? `${num(n / 1e9)} GB` : `${num(n / 1e6, 0)} MB`);

const NOTES = language === "it"
  ? ["Do", "Do♯", "Re", "Re♯", "Mi", "Fa", "Fa♯", "Sol", "Sol♯", "La", "La♯", "Si"] // it
  : ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const SEMITONE: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
export const noteName = (pitch: number): string => `${NOTES[((pitch % 12) + 12) % 12]}${Math.floor(pitch / 12) - 1}`;
export const keyName = (key: string): string => {
  const m = /^([A-G])([#b♯♭]?)\s*(major|minor|maj|min|m)?$/i.exec(key.trim());
  if (!m) return key;
  const acc = m[2] === "#" || m[2] === "♯" ? "♯" : m[2] ? "♭" : "";
  const minor = m[3] && /^(minor|min|m)$/.test(m[3]);
  const note = `${NOTES[SEMITONE[(m[1] as string).toUpperCase()] as number]}${acc}`;
  return minor ? t("{note} minor", { note }) : t("{note} major", { note });
};
export const chordName = (n: string): string => (n === "N" ? "" : n.replace("#", "♯").replace(/^([A-G])b/, "$1♭").replace("/", "/"));

const rel = new Intl.RelativeTimeFormat(language, { numeric: "auto" });
export const ago = (unix: number): string => {
  const s = unix - Date.now() / 1000;
  const a = Math.abs(s);
  if (a < 60) return t("now");
  if (a < 3600) return rel.format(Math.round(s / 60), "minute");
  if (a < 86400) return rel.format(Math.round(s / 3600), "hour");
  if (a < 86400 * 14) return rel.format(Math.round(s / 86400), "day");
  return new Date(unix * 1000).toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
};

/** Corsa del cursore del volume (0..1) in dB: 0 dB a 0,8, in cima +6, in fondo silenzio. */
export const MIN_DB = -60;
export const posToDb = (p: number): number => {
  if (p <= 0.001) return MIN_DB;
  return p >= 0.8 ? ((p - 0.8) / 0.2) * 6 : Math.max(MIN_DB, 45 * Math.log10(p / 0.8));
};
export const dbToPos = (db: number): number => {
  if (db <= MIN_DB) return 0;
  return db >= 0 ? Math.min(1, 0.8 + (db / 6) * 0.2) : 0.8 * 10 ** (db / 45);
};
export const dbText = (db: number): string => (db <= MIN_DB + 0.5 ? t("muted##volume") : `${signed(db)} dB`);
export const panText = (p: number): string =>
  Math.abs(p) < 0.01 ? t("center##pan") : t(p < 0 ? "{n}% left##pan" : "{n}% right##pan", { n: Math.round(Math.abs(p) * 100) });

export const youtubeUrl = (text: string): string | null => {
  const m = /(?:https?:\/\/)?(?:[\w-]+\.)?(?:youtube\.com\/(?:watch\?[^\s]*v=|shorts\/|live\/|embed\/)|youtu\.be\/)([\w-]{11})[^\s]*/i.exec(text.trim());
  return m ? (m[0].startsWith("http") ? m[0] : `https://${m[0]}`) : null;
};
