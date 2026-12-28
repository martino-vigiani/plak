/** Claude's steps on the page, one after the other. What came of them goes back to the server in English: only Claude reads it. */
import { player } from "../audio/player.ts";
import { api } from "../state/api.ts";
import { byArrow } from "../state/chat.ts";
import { get, set } from "../state/store.ts";
import { view } from "../timeline/view.ts";
import { closeMenu } from "../ui/ui.tsx";
import { go, leave, lift, press, speak, visible } from "./arrow.ts";
import { Miss, boxAt, boxOf, bring, controls, find, layer, look, nameOf, refOf, rowOf, say, show, stateOf, yours } from "./page.ts";

interface Step { do: "point" | "click" | "type" | "set" | "close"; target: string; text: string; value: string; note: string; trackId?: string; time?: number; until?: number | null }
export interface Ask { id: string; projectId?: string | null; room?: string | null; steps?: Step[]; stop?: boolean }

const wait = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));
let running: string | null = null, sentAway = { said: "", at: 0 }, held = false;
const stopped = new Set<string>();
addEventListener("pointerdown", () => { held = true; }, true);
for (const e of ["pointerup", "pointercancel", "blur"]) addEventListener(e, () => { held = false; }, true);
/** Esc sends the arrow away until the user writes again. */
addEventListener("keydown", (e) => { if (e.key === "Escape" && (running || visible())) { if (running) { sentAway = { said: asked(), at: Date.now() }; stopped.add(running); } gone(0); } }, true);
const asked = (): string => get().chat.findLast((m) => m.role === "user")?.id ?? "none";
const gone = (ms: number): void => leave(ms, () => { if (view.held && player.playing) view.hold(false); });

export async function screen(m: Ask): Promise<void> {
  if (m.stop) { if (running === m.id) { stopped.add(m.id); gone(0); } return; }
  const s = get(), here = !m.projectId || s.projectId === m.projectId || (!!m.room && s.room === m.room);
  const why = document.hidden ? "hidden" : !here ? "elsewhere" : !s.pointer ? "off" : undefined;
  if (!document.hasFocus()) await wait(150);     // with two windows open, the one being used goes first
  const { go: mine } = await api.screenClaim(m.id, why);
  if (!mine) return;
  running = m.id;
  let lines: string[];
  try { lines = await all(m.id, m.steps ?? []); } catch (e) { lines = [e instanceof Miss ? e.message : `It did not work: ${(e as Error).message}`]; gone(1200); }
  running = null;
  stopped.delete(m.id);
  await api.screenAnswer(m.id, lines);
}

async function all(id: string, steps: Step[]): Promise<string[]> {
  if (!steps.length) return look();
  if (sentAway.said === asked() && (sentAway.said !== "none" || Date.now() - sentAway.at < 60_000)) return ["The user pressed Esc to send your arrow away: don't move it again until they ask."];
  const out: string[] = [];
  for (const [i, step] of steps.entries()) {
    for (let n = 0; held && n < 60; n++) await wait(100);     // the user is dragging something
    if (stopped.has(id)) return [...out, "Stopped: the user sent your arrow away."];
    try { out.push(`${i + 1}. ${await one(step)}`); } catch (e) {
      if (!(e instanceof Miss)) throw e;
      gone(1500);
      return [...out, `${i + 1}. ${e.message}${i < steps.length - 1 ? " The steps after it were not done." : ""}`];
    }
    speak(step.note);
    if (i < steps.length - 1 && step.note) for (let n = 0, ms = Math.min(5000, Math.max(1500, 900 + step.note.length * 45)); n < ms && !stopped.has(id); n += 100) await wait(100);
    else if (i < steps.length - 1) await wait(180);
  }
  const words = steps.at(-1)?.note.length ?? 0;
  gone(words ? Math.min(9000, 3000 + words * 55) : 2000);
  return out;
}

async function one(s: Step): Promise<string> {
  if (s.do === "close") return close();
  if (!s.target && s.time !== undefined) return spot(s, s.time);
  const el = s.target ? find(s.target, s.trackId) : rowOf(s.trackId as string).querySelector<HTMLElement>(".name") as HTMLElement;
  await bring(el);
  await go(() => boxOf(el));
  if (s.do === "point") return `Pointing at “${nameOf(el)}”.`;
  if (yours(el)) throw new Miss(`“${nameOf(el)}” is for the user to press: you are pointing at it, tell them.`);
  if ((el as HTMLButtonElement).disabled) throw new Miss(`“${nameOf(el)}” is disabled right now.`);
  const before = snapshot(), name = nameOf(el);
  if (s.do === "click") { await press(); byArrow(() => el.click()); }
  else if (s.do === "type") { await press(); byArrow(() => type(el, s.text)); }
  else { await press(); byArrow(() => choose(el, s.value)); }
  await wait(380);
  lift();
  return `${s.do === "click" ? "Clicked" : s.do === "type" ? "Wrote in" : "Set"} “${name}”. ${changes(before)}`;
}

async function spot(s: Step, time: number): Promise<string> {
  if (!get().project) throw new Miss("No song is open on the page.");
  if (layer() !== document.body) throw new Miss("Something is open over the song: close it first.");
  if (s.do !== "point" && s.do !== "click") throw new Miss("On a spot of the song you can only point or click.");
  if (s.trackId) await bring(rowOf(s.trackId));
  show(time, s.until);
  await wait(40);
  if (!boxAt(time, s.until, s.trackId)) throw new Miss("That spot can't be shown right now.");
  await go(() => boxAt(time, s.until, s.trackId));
  if (s.do === "point") return "Pointing at it.";
  await press();
  player.seek(time);
  if (s.trackId) set({ track: s.trackId, panel: "track", clips: [] });
  return `The playhead is there now${s.trackId ? ", with the track selected" : ""}.`;
}

function close(): string {
  const top = layer();
  if (top === document.body) return "Nothing was open on top.";
  if (top instanceof HTMLDialogElement) { if (top.requestClose) top.requestClose(); else top.close(); } else { closeMenu(); if (top.matches(":popover-open")) top.hidePopover(); }
  return "Closed.";
}

/** React listens to the browser's own setter: writing `value` alone would go unnoticed. */
function write(el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, value: string): void {
  const kind = el instanceof HTMLInputElement ? HTMLInputElement : el instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLSelectElement;
  Object.getOwnPropertyDescriptor(kind.prototype, "value")?.set?.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}
function type(el: HTMLElement, text: string): void {
  if (!(el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && !["range", "checkbox", "radio"].includes(el.type)))) throw new Miss(`“${nameOf(el)}” is not a field to write in.`);
  el.focus({ preventScroll: true });
  write(el, text.replace(/\n$/, ""));
  if (!text.endsWith("\n")) return;
  if (el.form) el.form.requestSubmit(); else el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
}
function choose(el: HTMLElement, value: string): void {
  const want = /^(on|true|yes|1)$/i.test(value);
  if (el instanceof HTMLSelectElement) {
    const o = [...el.options].find((x) => x.text.trim().toLowerCase() === value.toLowerCase() || x.value === value);
    if (!o) throw new Miss(`No such choice. There are: ${[...el.options].map((x) => x.text.trim()).slice(0, 40).join(", ")}.`);
    return write(el, o.value);
  }
  if (el instanceof HTMLInputElement && el.type === "range") {
    const n = value.endsWith("%") ? Number(el.min) + (Number(el.max) - Number(el.min)) * Number.parseFloat(value) / 100 : Number(value);
    if (!value || Number.isNaN(n) || n < Number(el.min) || n > Number(el.max)) throw new Miss(`This slider goes from ${el.min} to ${el.max} (or give a percentage).`);
    return write(el, String(n));
  }
  if (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) { if (el.checked !== want) el.click(); return; }
  if (el.hasAttribute("aria-pressed")) { if ((el.getAttribute("aria-pressed") === "true") !== want) el.click(); return; }
  throw new Miss(`“${nameOf(el)}” has no value to set: use click.`);
}

const snapshot = (): Map<string, string> => new Map(controls(document.body).filter((el) => !el.closest(".dock, .toasts")).map((el) => [refOf(el), `${nameOf(el)}${stateOf(el)}`]));
/** Only what is different: after a click there is no need to look again. */
function changes(before: Map<string, string>): string {
  const now = snapshot(), out: string[] = [], fresh = controls().filter((el) => !before.has(refOf(el)) && !el.closest(".dock, .toasts"));
  const other = [...now].filter(([r, d]) => before.has(r) && before.get(r) !== d);
  if (fresh.length) out.push(`Now there is also: ${fresh.slice(0, 40).map(say).join(" · ")}${fresh.length > 40 ? ` · and ${fresh.length - 40} more` : ""}.`);
  if (other.length) out.push(`Changed: ${other.slice(0, 10).map(([r, d]) => `${r} ${d}`).join(" · ")}.`);
  const lost = [...before.keys()].filter((r) => !now.has(r)).length;
  if (lost) out.push(`${lost} controls are gone.`);
  const notice = [...document.querySelectorAll<HTMLElement>(".toast")].at(-1)?.innerText.replace(/\s+/g, " ").trim();
  if (notice) out.push(`Notice on screen: “${notice}”.`);
  return out.join(" ") || "Nothing changed on screen.";
}
