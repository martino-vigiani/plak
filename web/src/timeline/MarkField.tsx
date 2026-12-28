/** Il campo per il nome di un punto, sul righello, e l'elenco per chi usa la tastiera o un lettore di schermo. */
import { MapPin, MessageCircle, Pencil, Repeat, Trash2, Volume2 } from "lucide-react";
import { useEffect, useLayoutEffect, useRef } from "react";
import { player } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { clock } from "../model/format.ts";
import { editMark, goToMark, leave, moveMark, removeMark, useMarks, writeMark } from "../state/marks.ts";
import { get, useStore } from "../state/store.ts";
import type { Marker } from "../types.ts";
import { focusChat } from "../ui/focus.ts";
import { openMenu, type MenuEntry } from "../ui/ui.tsx";
import { hoverMark, placeLines } from "./marks.ts";
import { RULER } from "./paint.ts";
import { view } from "./view.ts";
import "../styles/marks.css";

const when = (m: Marker): string => (m.end === null ? t("at {time}", { time: clock(m.start) }) : t("from {start} to {end}", { start: clock(m.start), end: clock(m.end) }));

/** Ciò che si può fare in un istante del brano, uguale ovunque si prema col tasto destro. Oltre la fine vale la fine. */
export function hereMenu(at: number): MenuEntry[] {
  const here = Math.max(0, Math.min(at, get().project?.duration ?? at));
  return [
    { label: t("Play from here"), icon: Volume2, run: () => void player.play(here).catch(() => {}) },
    { label: t("Add a marker at {time}", { time: clock(here) }), icon: MapPin, run: () => leave(here) },
  ];
}

export function markMenu(at: { x: number; y: number } | HTMLElement, m: Marker): void {
  const { start, end } = m;
  openMenu(at, t("Marker"), [
    { title: m.text || (m.end === null ? t("Marker {when}", { when: when(m) }) : t("Range {when}", { when: when(m) })) },
    { label: m.end === null ? t("Delete the marker") : t("Delete the range##marker"), icon: Trash2, run: () => removeMark(m) },
    "-",
    { label: t("Play from here"), icon: Volume2, run: () => void player.play(start).catch(() => {}) },
    ...(end !== null ? [{ label: t("Loop the range##marker"), icon: Repeat, run: () => { player.setLoop({ start, end }); void player.play(start).catch(() => {}); } }] : []),
    { label: m.text ? t("Rename") : t("Name it"), icon: Pencil, run: () => editMark(m.id) },
    { label: t("Ask Claude"), icon: MessageCircle, run: () => focusChat(`${m.text ? t("At the marker “{name}” ({when}):", { name: m.text, when: when(m) }) : t("At the marker ({when}):", { when: when(m) })} `) },
  ]);
}

/** Le linee dei punti sopra alle tracce. */
export function MarkLines() {
  const marks = useStore((s) => s.project?.markers), ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => view.paint(view.inkLines = () => { if (ref.current) placeLines(ref.current); }), []);
  useLayoutEffect(() => view.redraw(view.inkLines), [marks]);
  return <div className="points" ref={ref}>{marks?.map((m) => [<i key={m.id} data-id={m.id} />, m.end !== null && <i key={`${m.id}z`} data-id={m.id} data-end="1" />])}</div>;
}

export function MarkField() {
  const mark = useStore((s) => s.project?.markers), id = useMarks((s) => s.edit), m = mark?.find((x) => x.id === id);
  // Tolto o annullato mentre si scriveva: il campo non ha più di chi parlare.
  useEffect(() => { if (id && mark && !m) editMark(null); }, [id, mark, m]);
  return m ? <Field key={m.id} m={m} /> : null;
}

function Field({ m }: { m: Marker }) {
  const ref = useRef<HTMLInputElement>(null), drop = useRef(false), start = useRef(m.start);
  start.current = m.start;
  useLayoutEffect(() => view.paint(() => {
    const el = ref.current;
    if (el) el.style.transform = `translate3d(${Math.round(Math.max(0, Math.min(view.width - el.offsetWidth - 4, view.x(start.current) - 1)))}px, 0, 0)`;
  }), []);
  useEffect(() => {
    const el = ref.current, back = document.activeElement?.matches(":focus-visible") ? document.activeElement : null;
    el?.focus({ preventScroll: true });
    el?.select();
    // Si torna dov'era il fuoco solo se nel frattempo non è andato altrove.
    return () => { if (back instanceof HTMLElement && back.isConnected && document.activeElement === document.body) back.focus({ preventScroll: true }); };
  }, []);
  return (
    <input ref={ref} className="mark-field" style={{ top: RULER.sections }} defaultValue={m.text} maxLength={200} placeholder={t("A name, if you like")} aria-label={t("Marker name, {when}", { when: when(m) })} autoComplete="off" enterKeyHint="done"
      onBlur={(e) => { if (!drop.current) writeMark(m, e.currentTarget.value); if (useMarks.getState().edit === m.id) editMark(null); }}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing || (e.key !== "Enter" && e.key !== "Escape")) return;
        e.preventDefault(); e.stopPropagation();
        drop.current = e.key === "Escape";
        e.currentTarget.blur();
      }} />
  );
}

/** Il righello è disegnato: qui i punti si raggiungono col Tab, si ascoltano, si riscrivono, si spostano e si tolgono. */
export function MarkList() {
  const marks = useStore((s) => s.project?.markers) ?? [];
  if (!marks.length) return null;
  return (
    <ul className="sr" aria-label={t("Markers")}>
      {marks.map((m) => (
        <li key={m.id}><button type="button" aria-keyshortcuts="F2 Delete Alt+ArrowLeft Alt+ArrowRight" onFocus={(e) => { hoverMark(m.id, e.currentTarget.matches(":focus-visible")); view.reveal(m.start); }} onBlur={() => hoverMark(null)}
          onClick={() => goToMark(m)} onContextMenu={(e) => { e.preventDefault(); markMenu(e.currentTarget, m); }}
          onKeyDown={(e) => {
            const by = e.key === "ArrowLeft" ? -0.1 : e.key === "ArrowRight" ? 0.1 : 0;
            if (e.metaKey || e.ctrlKey) return;
            if (e.key === "F2") { e.preventDefault(); editMark(m.id); }
            else if (e.key === "Backspace" || e.key === "Delete") { e.preventDefault(); removeMark(m); }
            else if (by && e.altKey) { e.preventDefault(); moveMark(m, m.start + by, m.end === null ? null : m.end + by); }
          }}>{m.text || t("Marker")}, {when(m)}</button></li>
      ))}
    </ul>
  );
}
