/** What Claude's arrow finds on the page: the controls, their names, and which ones are the user's alone. */
import { player } from "../audio/player.ts";
import { get } from "../state/store.ts";
import { view } from "../timeline/view.ts";

const CONTROLS = "button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=slider]";
/** The chat, its menus and notices, every field that ends up in a message to Claude, what Claude itself may do (web, helpers), files, disk space, whatever leaves Plak or can't be undone: Claude points at them, only the user presses them. */
const YOURS = ".dock, .toasts, .commands, [data-yours], input[type=file], a[target=_blank], a[download], a[href]:not([href^='#'])";

const refs = new WeakMap<Element, string>(), known = new Map<string, WeakRef<HTMLElement>>();
let count = 0;
export function refOf(el: HTMLElement): string {
  let r = refs.get(el);
  if (!r) { r = `e${++count}`; refs.set(el, r); known.set(r, new WeakRef(el)); }
  return r;
}

export const yours = (el: Element): boolean => !!el.closest(YOURS) || (!!get().projectId && !!el.closest("a[href^='#/']"));
const seen = (el: HTMLElement): boolean => {
  if (el.closest("[inert], [aria-hidden=true], .aim") || !el.checkVisibility({ visibilityProperty: true })) return false;
  const r = el.getBoundingClientRect();
  return r.width > 4 && r.height > 4;     // smaller ones are there for screen readers
};
/** What is on top: an open menu, a window, otherwise the page. */
export const layer = (): HTMLElement =>
  [...document.querySelectorAll<HTMLElement>('[popover="auto"]:popover-open')].at(-1) ?? [...document.querySelectorAll<HTMLElement>("dialog:modal")].at(-1) ?? document.body;
export const controls = (root: HTMLElement = layer()): HTMLElement[] => [...root.querySelectorAll<HTMLElement>(CONTROLS)].filter(seen);

const tidy = (s: string | null | undefined, n = 60): string => { const x = (s ?? "").replace(/\s+/g, " ").trim(); return x.length > n ? `${x.slice(0, n - 1)}…` : x; };
export function nameOf(el: HTMLElement): string {
  const label = (el as HTMLInputElement).labels?.[0]?.innerText;
  return tidy(el.getAttribute("aria-label")) || tidy(label) || tidy(el.innerText) || tidy(el.getAttribute("placeholder")) || tidy(el.title) || el.tagName.toLowerCase();
}
export function stateOf(el: HTMLElement): string {
  const on = el.getAttribute("aria-pressed") ?? el.getAttribute("aria-checked") ?? el.getAttribute("aria-selected");
  const out: string[] = [];
  if (el instanceof HTMLInputElement && el.type === "range") out.push(`slider ${el.getAttribute("aria-valuetext") ?? el.value}, from ${el.min} to ${el.max}`);
  else if (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) out.push(el.checked ? "on" : "off");
  else if (el instanceof HTMLSelectElement) out.push(`choice “${tidy(el.selectedOptions[0]?.text, 30)}”`);
  else if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) out.push(`field${el.value ? ` “${tidy(el.value, 30)}”` : ""}`);
  else if (on === "true") out.push("on");
  if ((el as HTMLButtonElement).disabled) out.push("disabled");
  if (yours(el)) out.push("user only");
  return out.length ? ` (${out.join(", ")})` : "";
}
export const say = (el: HTMLElement): string => `${refOf(el)} ${nameOf(el)}${stateOf(el)}`;

const titleOf = (el: Element): string => {
  const by = el.getAttribute("aria-labelledby");
  return tidy(el.getAttribute("aria-label") ?? (by ? document.getElementById(by)?.textContent : el.querySelector("h1, h2, h3")?.textContent));
};
const place = (el: HTMLElement): string => {
  for (let at = el.parentElement?.closest("dialog, aside, header, nav, section, form, [role=menu], [role=dialog], [role=group]"); at; at = at.parentElement?.closest("dialog, aside, header, nav, section, form, [role=menu], [role=dialog], [role=group]")) {
    const title = titleOf(at);
    if (title) return title;
  }
  return "Page";
};

/** The page in a few lines. Every track has the same controls: they are said once. */
export function look(): string[] {
  const s = get(), root = layer(), list = controls(root), rows = new Map<string, HTMLElement[]>(), groups = new Map<string, HTMLElement[]>();
  for (const el of list) {
    if (el.closest(".dock, .toasts")) continue;
    const row = el.closest<HTMLElement>("[data-track]")?.dataset.track, into = row ? rows : groups, key = row ?? place(el);
    into.set(key, [...(into.get(key) ?? []), el]);
  }
  const at = root === document.body ? "" : `, with “${titleOf(root) || "a window"}” open on top`;
  const out = [`${s.project ? `Song “${s.project.name}”` : s.place === "projects" ? "My Projects" : "Home page"}${at}.`];
  for (const [k, els] of groups) out.push(`${k}: ${els.slice(0, 40).map(say).join(" · ")}${els.length > 40 ? ` · and ${els.length - 40} more` : ""}`);
  const first = [...rows.values()][0];
  if (first) {
    const name = (id: string) => s.project?.tracks.find((t) => t.id === id)?.name ?? id;
    out.push(`Tracks: ${[...rows.keys()].map((id) => `“${tidy(name(id), 40)}”`).join(", ")}`);
    out.push(`On each of them (give \`track\` too): ${first.slice(1).map((el) => nameOf(el).replace(name([...rows.keys()][0] as string), "…")).join(" · ")}`);
  }
  if (s.project && root === document.body) out.push("Any spot of the song: `time`, with `until` for a stretch and `track` for one track.");
  return out;
}

const fold = (s: string): string => s.normalize("NFD").replace(/\p{M}/gu, "").replace(/[“”"«»‹›…]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
export class Miss extends Error {}
export const rowOf = (id: string): HTMLElement => {
  const row = document.querySelector<HTMLElement>(`.row[data-track="${CSS.escape(id)}"]`);
  if (!row) throw new Miss("That track is not on the page right now.");
  return row;
};
export function find(target: string, trackId?: string): HTMLElement {
  if (/^e\d+$/.test(target)) {
    const el = known.get(target)?.deref();
    if (!el?.isConnected || !seen(el)) throw new Miss(`${target} is no longer there: look again.`);
    return el;
  }
  const row = trackId ? rowOf(trackId) : null, all = controls().filter((el) => !row || row.contains(el)), want = fold(target);
  const names = all.map((el) => fold(nameOf(el)));
  for (const fits of [(n: string) => n === want, (n: string) => n.startsWith(want), (n: string) => n.includes(want)]) {
    const hit = all.filter((_, i) => fits(names[i] as string));
    if (hit.length === 1) return hit[0] as HTMLElement;
    if (hit.length > 1) {
      if (hit.every((el) => el.closest("[data-track]"))) throw new Miss(`Every track has “${target}”: say which \`track\`.`);
      throw new Miss(`More than one “${target}”: ${hit.slice(0, 8).map((el) => `${say(el)} in ${place(el)}`).join(" · ")}`);
    }
  }
  throw new Miss(`There is no “${target}” ${row ? "on that track" : "in view"}: look again without steps.`);
}

export type Box = { left: number; top: number; width: number; height: number; radius: number };
export const boxOf = (el: HTMLElement): Box | null => {
  if (!el.isConnected) return null;
  const r = el.getBoundingClientRect();
  return r.width ? { left: r.left, top: r.top, width: r.width, height: r.height, radius: Number.parseFloat(getComputedStyle(el).borderTopLeftRadius) || 4 } : null;
};
/** A spot or a stretch of the song, on a track or on the ruler. It moves with the view. */
export function boxAt(time: number, until: number | null | undefined, trackId?: string): Box | null {
  const lane = trackId ? document.querySelector<HTMLElement>(`.row[data-track="${CSS.escape(trackId)}"] .lane`) : document.querySelector<HTMLElement>(".timeline .ruler");
  if (!lane) return null;
  const r = lane.getBoundingClientRect(), a = Math.max(0, view.x(time)), b = until ? Math.min(view.width, view.x(until)) : a;
  return a > view.width || b < 0 ? null : { left: r.left + a, top: r.top + 2, width: Math.max(0, b - a), height: r.height - 4, radius: 6 };
}

const wait = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));
/** Brings something into view, above the chat bar, and waits until it stands still. */
export async function bring(el: HTMLElement): Promise<void> {
  el.scrollIntoView({ block: "nearest", inline: "nearest" });
  const box = el.closest<HTMLElement>(".scroller"), dock = document.querySelector<HTMLElement>(".dock");
  if (box && dock) {
    const r = el.getBoundingClientRect(), over = r.bottom + 48 - dock.getBoundingClientRect().top;
    if (over > 0) box.scrollBy({ top: Math.min(over, r.top - box.getBoundingClientRect().top) });
  }
  for (let i = 0, was = Number.NaN; i < 20; i++) {
    const { top, left } = el.getBoundingClientRect();
    if (top + left === was) return;
    was = top + left;
    await wait(30);
  }
}
export function show(time: number, until: number | null | undefined): void {
  if (player.playing) view.hold(true);     // it doesn't run away while it is being pointed at
  if (until && (view.x(time) < 0 || view.x(until) > view.width) && until - time > view.span * 0.7) view.fit({ start: Math.max(0, time - (until - time) * 0.25), end: until + (until - time) * 0.25 });
  else { view.reveal(time); if (until) { const past = view.x(until) - view.width; if (past > 0) view.scrollBy(past + 40); } }
}
