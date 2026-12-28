/**
 * The language of the interface. English is the source text; other languages live in `locales/<language>/*.json`.
 * `t("Export")`, `t("{n} tracks", { n })`. The key is the English text itself. When the same English word needs two
 * translations, add a note after `##`: `t("Low##effort")` shows «Low».
 */
export type Language = "en" | "it";
export const LANGUAGES: Record<Language, string> = { en: "English", it: "Italiano" };
/** The server writes the user's choice in `<html lang>`. */
export const language: Language = document.documentElement.lang === "it" ? "it" : "en";
export const locale = language === "it" ? "it-IT" : "en-US";

const words: Record<string, string> = {};
/** Before anything else is imported: some texts are read while modules load. */
export async function loadLanguage(): Promise<void> {
  if (language === "en") return;
  const files = import.meta.glob<Record<string, string>>("./locales/it/*.json", { import: "default" });
  for (const part of await Promise.all(Object.values(files).map((load) => load()))) Object.assign(words, part);
}

type Values = Record<string, string | number>;
export const t = (text: string, values?: Values): string => {
  const out = words[text] ?? text.split("##")[0] as string;
  return values ? out.replace(/\{(\w+)\}/g, (all, k: string) => (k in values ? String(values[k]) : all)) : out;
};
/** `plural(3, "{n} track", "{n} tracks")`. */
export const plural = (n: number, one: string, many: string, values?: Values): string => t(n === 1 ? one : many, { n, ...values });
/** Marks a text of a table that goes through `t(…)` later, so that `scripts/check-language.py` can find it. */
export const mark = (text: string): string => text;
