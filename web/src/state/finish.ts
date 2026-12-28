/**
 * «Claude ha finito»: il segno resta finché non lo si vede. `fresh` è la risposta finita e non ancora vista; `away` dice che è
 * successo mentre si era altrove, e finché non si torna lo dicono anche titolo, icona della scheda e una notifica.
 */
import { create } from "zustand";
import { language, t } from "../i18n.ts";
import { api } from "./api.ts";
import { get, remember } from "./store.ts";

export interface Finish { projectId: string; name: string; text: string; ok: boolean; room?: string | undefined }
export const useFinish = create<{ fresh: Finish | null; away: boolean }>()(() => ({ fresh: null, away: false }));
const now = useFinish.getState, put = useFinish.setState;

const inFront = (): boolean => !document.hidden && document.hasFocus();
const named = (id: string): string | undefined => { const { project, projects } = get(); return project?.id === id ? project.name : projects?.find((p) => p.id === id)?.name; };

// --- le altre schede aperte --------------------------------------------------------
type Word = { kind: "watched" | "seen"; id: string } | { kind: "back" };
const tabs = "BroadcastChannel" in window ? new BroadcastChannel("plak.finish") : null;
const tell = (w: Word): void => tabs?.postMessage(w);
/** Finito davanti a chi guarda un'altra scheda di Plak: qui non serve avvisare. */
const watched = new Map<string, number>();
/** Gli avvisi in partenza: vedere, tornare o ricominciare li ferma. */
const turns = new Map<string, symbol>();
const notes = new Map<string, Notification>();
const fold = (id: string): void => { notes.get(id)?.close(); notes.delete(id); };

if (tabs) tabs.onmessage = (e: MessageEvent<Word>) => {
  const w = e.data;
  if (w.kind === "watched") watched.set(w.id, performance.now());
  else if (w.kind === "seen") drop(w.id);
  else returned();
};
function returned(): void {
  turns.clear();
  for (const id of [...notes.keys()]) fold(id);
  if (now().away) put({ away: false });
}
const back = (): void => { if (inFront()) { returned(); tell({ kind: "back" }); } };
addEventListener("focus", back);
document.addEventListener("visibilitychange", back);
addEventListener("pagehide", () => { for (const id of [...notes.keys()]) fold(id); });

// Tornando alla finestra il browser rimette il fuoco dov'era: non è un gesto di chi guarda.
let left = false;
addEventListener("blur", () => { left = true; });
addEventListener("focus", () => setTimeout(() => { left = false; }));
export const refocused = (): boolean => left;

// --- finito, visto -----------------------------------------------------------------
/** È della conversazione che si ha davanti: di questo progetto, o di un'altra variante dello stesso brano. */
export const ours = (f: Finish, projectId: string | null | undefined, room: string | null): boolean => f.projectId === projectId || (!!f.room && f.room === room);
export async function finished(f: Omit<Finish, "name">): Promise<void> {
  const id = f.projectId, { fresh, away } = now(), here = get().projectId, front = inFront();
  const mine: Finish = { ...f, name: tidy(named(id) ?? ""), text: f.ok ? gist(f.text) : clip(tidy(f.text).replace(/^(?:Claude si è fermato (?=per )|Claude stopped (?=with ))/, "")) }; // it
  // Una risposta finita altrove non toglie il segno da quella che si ha davanti.
  if (!(fresh && ours(fresh, here, get().room) && !ours(mine, here, get().room) && (front || away))) put({ fresh: mine });
  if (front) return tell({ kind: "watched", id });
  const turn = Symbol();
  turns.set(id, turn);
  // Il tempo di sapere se un'altra scheda è davanti agli occhi; chi ha già aperto il progetto avvisa per primo.
  const [name] = await Promise.all([mine.name || api.project(id).then((p) => tidy(p.name)).catch(() => ""), new Promise((r) => setTimeout(r, id === here ? 250 : 500))]);
  if (turns.get(id) !== turn) return;
  turns.delete(id);
  if (inFront() || performance.now() - (watched.get(id) ?? -1e9) < 4000) return;
  put((s) => ({ away: true, ...(s.fresh === mine && { fresh: { ...mine, name } }) }));
  notify({ ...mine, name });
}

/** Vista, o superata da un messaggio nuovo: il segno se ne va, anche dalle altre schede. */
export function seen(id = now().fresh?.projectId): void {
  if (id) watched.delete(id);
  if (id && drop(id)) tell({ kind: "seen", id });
}
function drop(id: string): boolean {
  const mine = now().fresh?.projectId === id;
  if (!mine && !turns.has(id) && !notes.has(id)) return false;
  turns.delete(id);
  fold(id);
  if (mine) put({ fresh: null, away: false });
  return true;
}

// --- notifica del Mac --------------------------------------------------------------
const can = "Notification" in window, wanted = (): boolean => localStorage.getItem("plak.notify") !== "0";
/** `null`: questo browser non ne ha. */
export const alerts = (): { on: boolean; denied: boolean } | null => can ? { on: wanted() && Notification.permission === "granted", denied: Notification.permission === "denied" } : null;
export function setAlerts(on: boolean): void {
  remember("notify", on ? "1" : "0");
  if (on && Notification.permission === "default") void Notification.requestPermission();
}
/** Al primo messaggio mandato a Claude, e mai più. */
export function askOnce(): void {
  if (!can || !wanted() || Notification.permission !== "default" || localStorage.getItem("plak.notify.asked")) return;
  remember("notify.asked", "1");
  void Notification.requestPermission();
}
function notify(f: Finish): void {
  if (!alerts()?.on) return;
  const show = () => {
    try {
      // Senza suono: si sta ascoltando musica.
      const n = new Notification(f.name || "Plak", { body: f.ok ? f.text || t("Claude is done") : t("Stopped · {text}", { text: f.text }), tag: `plak.${f.projectId}`, requireInteraction: true, silent: true });
      notes.set(f.projectId, n);
      n.onclick = () => { window.focus(); location.hash = `#/p/${f.projectId}`; returned(); tell({ kind: "back" }); };
    } catch { /* certi telefoni le vogliono solo da un service worker */ }
  };
  // Con più schede ne parla una sola.
  if (!navigator.locks) return show();
  void navigator.locks.request(`plak.finish.${f.projectId}`, { ifAvailable: true }, async (lock) => { if (lock) { show(); await new Promise((r) => setTimeout(r, 2000)); } });
}

// --- testo semplice ----------------------------------------------------------------
/** Un rigo solo, senza caratteri che non si vedono. */
const tidy = (s: string): string => s.replace(/[\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g, "").replace(/[\s\u0000-\u001f\u007f-\u009f]+/g, " ").trim();
const clip = (s: string, max = 140): string => s.length <= max ? s : `${s.slice(0, max - 1).replace(/\s+\S*$/, "").replace(/[\s,;:.–-]+$/, "")}…`;
/** La prima frase, senza Markdown. Un «Fatto.» da solo non dice niente: porta con sé la frase dopo. */
export function gist(markdown: string): string {
  const lines = markdown.replace(/^```[\s\S]*?^```/gm, "").split("\n").map((l) => l.trim()).filter((l) => l && !/^\|/.test(l) && !/^(?:[-*_]\s*){3,}$/.test(l));
  const body = lines.filter((l) => !/^#{1,6}\s/.test(l));
  const text = tidy((body.length ? body : lines).map((l) => l.replace(/^(?:#{1,6}|>|[-*•]|\d+[.)])\s+/, "")).join("\n")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/(\*\*|__)(?=\S)(.*?\S)\1/g, "$2").replace(/(?<![\p{L}\p{N}*])([*_])(?=\S)([^*_\n]*?\S)\1(?![\p{L}\p{N}*])/gu, "$2").replace(/`+([^`]+)`+/g, "$1")
    // Un rigo che finisce senza punto è comunque una frase a sé.
    .replace(/([^.!?:;,…])\n/g, "$1.\n"));
  const parts = "Segmenter" in Intl ? [...new Intl.Segmenter(language, { granularity: "sentence" }).segment(text)].map((x) => x.segment.trim()) : text.split(/(?<=[.!?…])\s+/);
  const first = parts[0] ?? "";
  return clip(first.length < 16 && parts[1] ? `${first} ${parts[1]}` : first);
}
