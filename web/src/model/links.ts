/**
 * I rimandi che Claude scrive nelle risposte: `[testo](plak:…)`.
 * `1:14` un istante · `1:14-1:29` un tratto · `?solo=trk_a,trk_b` o `?without=trk_a` (anche `only`, `senza`) quali tracce · `trk_a` una traccia ·
 * `prj_x/` davanti, un altro progetto. `models` opens “Disk space”, where the models are downloaded.
 */
export const MODELS = "plak:models";
export interface Link { project?: string; start?: number; end?: number; track?: string; solo?: string[]; without?: string[] }

const T = String.raw`\d{1,3}:[0-5]\d(?:[.,]\d{1,3})?`;
const WHOLE = new RegExp(`^plak:(?:(prj_[\\w-]+)/?)?(?:(${T})(?:\\s?[-–]\\s?(${T}))?)?(trk_[\\w-]+)?(?:\\?(solo|only|senza|without)=(.+))?$`); // it
const seconds = (s: string): number => { const [m, x] = s.replace(",", ".").split(":"); return Number(m) * 60 + Number(x); };

/** Una chat cominciata quando il programma si chiamava in un altro modo scrive ancora i rimandi con quel nome; a volte il nome manca. */
export const renamed = (s: string): string => s.replace(/\]\((?!https?:|plak:)(?:[a-z]+:)?(?=prj_|trk_|\d{1,3}:[0-5]\d)/g, "](plak:");

export function parseLink(href: string): Link | null {
  const m = WHOLE.exec(href.trim());
  if (!m) return null;
  const [, project, a, z, track, how, names] = m, start = a ? seconds(a) : undefined, end = z ? seconds(z) : undefined;
  if (!project && start === undefined && !track) return null;
  if ((end !== undefined && end <= (start as number)) || (names && start === undefined)) return null;
  const list = names?.split(",").map((n) => { try { return decodeURIComponent(n).trim(); } catch { return n.trim(); } }).filter(Boolean);
  return { ...(project && { project }), ...(start !== undefined && { start }), ...(end !== undefined && { end }), ...(track && { track }), ...(list?.length && (how === "solo" || how === "only" ? { solo: list } : { without: list })) };
}

/** I minuti scritti in una frase, da soli o in coppia: «1:14», «1:14–1:29». A pezzi: dispari i minuti. */
const TIMES = new RegExp(`(?<![\\d:.,/])(${T}(?:\\s?[-–]\\s?${T})?)(?![\\d:])`);
export const cutTimes = (s: string): string[] => s.split(TIMES);
