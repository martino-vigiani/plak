import { Monitor, Moon, Sun } from "lucide-react";
import { language, LANGUAGES, t, type Language } from "../i18n.ts";
import { api } from "../state/api.ts";
import { get, oops, remember, set, type Theme } from "../state/store.ts";
import { crossfade } from "../ui/motion.ts";
import type { MenuEntry } from "../ui/ui.tsx";

export const setTheme = (theme: Theme): void => { remember("theme", theme); set({ theme }); };
export const themeMenu = (): MenuEntry[] => ([["auto", t("Match system"), Monitor], ["light", t("Light"), Sun], ["dark", t("Dark"), Moon]] as const)
  .map(([k, label, icon]) => ({ label, icon, checked: get().theme === k, run: () => crossfade(() => setTheme(k)) }));

/** The server keeps the choice and writes it in the page: it takes a reload. */
export const setLanguage = (name: Language): void => { if (name !== language) void api.setLanguage(name).then(() => location.reload(), oops); };
export const languageMenu = (): MenuEntry[] => (Object.keys(LANGUAGES) as Language[])
  .map((k) => ({ label: LANGUAGES[k], checked: language === k, run: () => setLanguage(k) }));
