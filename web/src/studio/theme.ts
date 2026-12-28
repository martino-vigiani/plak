import { Monitor, Moon, Sun } from "lucide-react";
import { get, remember, set, type Theme } from "../state/store.ts";
import { crossfade } from "../ui/motion.ts";
import type { MenuEntry } from "../ui/ui.tsx";

export const setTheme = (theme: Theme): void => { remember("theme", theme); set({ theme }); };
export const themeMenu = (): MenuEntry[] => ([["auto", "Come il Mac", Monitor], ["light", "Chiaro", Sun], ["dark", "Scuro", Moon]] as const)
  .map(([k, label, icon]) => ({ label, icon, checked: get().theme === k, run: () => crossfade(() => setTheme(k)) }));
