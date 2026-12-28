/** Punti (`markers`): si lasciano con N mentre si ascolta o col tasto destro, e possono avere un nome. */
import { create } from "zustand";
import { player } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { clock } from "../model/format.ts";
import { newId } from "../model/ops.ts";
import { view } from "../timeline/view.ts";
import type { Marker } from "../types.ts";
import { get } from "./store.ts";
import { commit } from "./sync.ts";

/** `live`: dov'era il brano quando si è premuto N, finché resta premuto. `edit`: il segnaposto di cui si scrive la nota. */
export const useMarks = create<{ live: number | null; edit: string | null }>()(() => ({ live: null, edit: null }));

/** Più corto di così è un tocco, non un tratto (secondi di musica). */
const HELD = 0.3;
const ms = (t: number): number => Math.round(Math.max(0, Math.min(t, get().project?.duration ?? 0)) * 1000) / 1000;
export const markName = (m: Marker): string => (m.text ? t("“{text}”", { text: m.text.length > 40 ? `${m.text.slice(0, 39).trimEnd()}…` : m.text }) : t("at {time}", { time: clock(m.start) }));

// La posizione è già quella che si sente, latenza delle cuffie compresa: non si toglie altro.
export function press(): void {
  if (useMarks.getState().live !== null || !get().project?.duration) return;
  useMarks.setState({ live: player.position });
  view.touch();
}
export function cancelMark(): void { useMarks.setState({ live: null }); view.touch(); }
export function release(): void {
  const { live } = useMarks.getState();
  if (live === null) return;
  const { loop, looping } = get();
  let end = player.position;
  // Il loop è tornato all'inizio mentre si teneva premuto: il tratto finisce dove finisce il loop.
  if (end < live && looping && loop && live < loop.end) end = loop.end;
  useMarks.setState({ live: null });
  leave(live, end - live >= HELD ? end : null);
}
/** Lascia un segnaposto e apre il campo per la nota. */
export function leave(start: number, end: number | null = null): void {
  if (!get().project?.duration) return;
  const marker: Marker = { id: newId("mrk"), start: ms(start), end: end === null ? null : ms(end), text: "", by: "utente" };
  void commit([{ op: "marker.add", marker }], t("Marker {name}", { name: markName(marker) }));
  view.reveal(marker.start);
  editMark(marker.id);
}
export const editMark = (id: string | null): void => useMarks.setState({ edit: id });

export function writeMark(m: Marker, raw: string): void {
  const text = raw.replace(/\s+/g, " ").trim().slice(0, 200);
  if (text !== m.text) void commit([{ op: "marker.update", markerId: m.id, patch: { text } }], text ? t("Marker {name}", { name: markName({ ...m, text }) }) : t("Name removed from the marker {name}", { name: markName({ ...m, text }) }));
}
export function moveMark(m: Marker, to: number, end: number | null): void {
  const start = ms(to), z = end === null ? null : ms(end);
  if (start === m.start && z === m.end) return;
  void commit([{ op: "marker.update", markerId: m.id, patch: { start, ...(z !== null && { end: z }) } }], t("Marker {name} moved", { name: markName(m) }));
}
export const removeMark = (m: Marker): void => void commit([{ op: "marker.remove", markerId: m.id }], t("Removed the marker {name}", { name: markName(m) }), { undo: t("Marker removed") });
export const goToMark = (m: Marker, at = m.start): void => { player.seek(at); view.reveal(at); view.wake(); };
