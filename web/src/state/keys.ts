/** Scorciatoie da tastiera di DESIGN.md. Nessuna animazione: rispondono e basta. */
import { player } from "../audio/player.ts";
import { focusChat, reveal } from "../ui/focus.ts";
import { view } from "../timeline/view.ts";
import * as act from "./actions.ts";
import { answer, useAsk } from "./ask.ts";
import { cancelMark, press, release, useMarks } from "./marks.ts";
import { get, set, trackById } from "./store.ts";
import { redo, undo } from "./sync.ts";

const typing = (el: Element | null): boolean =>
  !!el && (el.matches("textarea, select, [contenteditable]") || (el instanceof HTMLInputElement && !["range", "checkbox", "radio"].includes(el.type)));

export function bindKeys(): () => void {
  const down = (e: KeyboardEvent) => {
    const el = document.activeElement, cmd = e.metaKey || e.ctrlKey;
    if (cmd && e.key.toLowerCase() === "k") { e.preventDefault(); set((s) => ({ dialog: s.dialog === "commands" ? null : "commands" })); return; }
    if (useMarks.getState().live !== null) {
      if (e.key === "Escape") { e.preventDefault(); return cancelMark(); }
      if (cmd) release();      // con ⌘ premuto il Mac non dice quando N si alza
    }
    // Le risposte a Claude valgono anche dalla sua riga, finché è vuota.
    const n = /^[1-4]$/.test(e.key) && !cmd && !e.altKey && !e.repeat && !e.defaultPrevented ? Number(e.key) : 0;
    if (n && n <= (useAsk.getState().ask?.options.length ?? 0) && get().chatOpen && !document.querySelector("dialog[open], .menu:popover-open")
      && (!typing(el) || (el instanceof HTMLTextAreaElement && el.id === "chiedi" && !el.value))) { e.preventDefault(); void answer(n - 1); return; } // it
    if (e.defaultPrevented || typing(el) || document.querySelector("dialog[open], .menu:popover-open")) return;
    const s = get();
    if (e.key === "?") { e.preventDefault(); set({ dialog: "shortcuts" }); return; }
    if (!s.project) return;
    const inside = !!el?.closest(".roll-keys");
    const t = trackById(s.project, s.track);
    const does = (f: () => void) => { e.preventDefault(); f(); };
    if (cmd) {
      switch (e.key.toLowerCase()) {
        case "z": return does(() => void (e.shiftKey ? redo() : undo()));
        case "d": return does(act.duplicatePicked);
        case "a": if (!inside) return does(act.selectAll); return;
      }
      return;
    }
    const range = el instanceof HTMLInputElement && el.type === "range";
    switch (e.key) {
      case " ": if (el?.matches("button, a, input[type=checkbox], input[type=radio]") && el.matches(":focus-visible") && !el.closest(".track-head")) return; return does(player.toggle);
      case "Enter": if (el && el !== document.body) return; return does(() => { player.seek(0); view.reveal(0); view.wake(); });
      case "ArrowLeft": case "ArrowRight": {
        if (range || inside) return;
        const d = e.key === "ArrowLeft" ? -1 : 1;
        if (e.altKey) return does(() => act.nudge(e.shiftKey ? d * view.grid.perBar : d));
        return does(() => act.bar(d));
      }
      case "ArrowUp": case "ArrowDown": {
        if (range || inside) return;
        const d = e.key === "ArrowUp" ? -1 : 1, list = s.project.tracks;
        if (e.altKey && e.shiftKey && s.clips.length) return does(() => void import("../timeline/interact.ts").then((m) => m.hopClips(d)));
        if (e.altKey && t) return does(() => act.moveTrack(t, d));
        const i = list.findIndex((x) => x.id === s.track), next = list[i < 0 ? (d > 0 ? 0 : list.length - 1) : Math.max(0, Math.min(list.length - 1, i + d))];
        if (next) return does(() => { act.selectTrack(next.id); reveal(next.id); });
        return;
      }
      case "Backspace": case "Delete": if (inside) return; return does(act.deletePicked);
      case "Escape": return does(() => {
        if (s.selection || s.clips.length) set({ selection: null, clips: [] });
        else if (s.roll) act.closeNotes();
        else if (s.panel) set({ panel: null, track: null });
      });
      case "+": case "=": return does(() => view.zoomStep(1.6));
      case "-": case "−": return does(() => view.zoomStep(1 / 1.6));
      case "/": return does(() => focusChat());
    }
    switch (e.key.toLowerCase()) {
      case "m": if (t) return does(() => act.toggleMute(t)); return;
      case "s": if (t) return does(() => act.toggleSolo(t)); return;
      case "l": return does(act.loopSelection);
      case "f": return does(() => view.fit());
      case "t": return does(() => act.splitAt(player.position));
      case "n": if (e.altKey) return; return does(() => { if (!e.repeat) press(); });
    }
  };
  const up = (e: KeyboardEvent) => { if (e.key.toLowerCase() === "n") release(); };
  addEventListener("keydown", down);
  addEventListener("keyup", up);
  addEventListener("blur", release);
  return () => { removeEventListener("keydown", down); removeEventListener("keyup", up); removeEventListener("blur", release); };
}
