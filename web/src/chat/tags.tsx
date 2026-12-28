import { AudioLines, Bookmark, Globe, MapPin, UsersRound, Wrench, type LucideIcon } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { t } from "../i18n.ts";
import { tone } from "../model/color.ts";
import { clock, keyName, num } from "../model/format.ts";
import { api, type Helper, type Tool } from "../state/api.ts";
import { writing } from "../state/places.ts";
import { useStore, type Tag } from "../state/store.ts";
import { Icon } from "../ui/ui.tsx";

/** Una cosa che si può indicare con «@»: `hint` si legge accanto, `words` serve solo a trovarla. */
interface Entry extends Tag { group: string; hint: string; words?: string; color?: string }
const ICONS: Partial<Record<Tag["kind"], LucideIcon>> = { punto: MapPin, progetto: AudioLines, salvato: Bookmark, attrezzo: Wrench, helper: UsersRound }; // it
/** La rete: sta fra gli attrezzi, ma è di Claude. */
export const NET = "search_web";
/** Tutti i salvati insieme. Vale anche scritto per intero, senza sceglierlo dall'elenco. */
const ALL: Tag = { kind: "salvato", id: "tutti", name: "bookmarks" };
const FEW: Record<Tag["kind"], number> = { traccia: 12, punto: 8, progetto: 8, salvato: 6, attrezzo: 8, helper: 8 };       // quante se ne vedono senza aver scritto niente // it
const plain = (s: string): string => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replace(/_/g, " ");
const short = (s: string): string => s.replace(/[\n@]+/g, " ").trim().slice(0, 60);

let tools: Tool[] = [], helpers: Helper[] = [];
function useEntries(on: boolean): Entry[] {
  const project = useStore((s) => s.project), projects = useStore((s) => s.projects), saved = useStore((s) => s.saved), dark = useStore((s) => s.dark), web = useStore((s) => s.web), [kit, setKit] = useState(tools), [crew, setCrew] = useState(helpers);
  useEffect(() => { if (on) api.tools().then((l) => { tools = l; setKit(l); }).catch(() => {}), api.helpers().then((l) => { helpers = l; setCrew(l); }).catch(() => {}); }, [on]);
  return useMemo(() => {
    if (!on || !project) return [];
    const at = (a: number, b?: number | null) => (b ? `${clock(a)}–${clock(b)}` : clock(a)), seen = new Map<string, number>();
    const parts = project.sections.map((s): Entry => {
      const n = (seen.get(s.label) ?? 0) + 1, more = project.sections.filter((x) => x.label === s.label).length > 1;
      seen.set(s.label, n);
      const id = `${s.start}-${s.end}`, name = more ? `${s.label} ${n}` : s.label;
      return { kind: "punto", id, name, group: t("Places in the song"), hint: at(s.start, s.end) }; // it
    });
    return [
      ...project.tracks.map((x): Entry => ({ kind: "traccia", id: x.id, name: x.name, group: t("Tracks"), hint: x.mute ? t("muted##track") : "", words: x.role, color: tone(x.color, dark).css })), // it
      ...(project.markers ?? []).map((m, i): Entry => ({ kind: "punto", id: m.id, name: m.text || t("Marker {n}", { n: i + 1 }), group: t("Places in the song"), hint: at(m.start, m.end), words: "marker segnaposto" })), // it
      ...parts,
      ...(projects ?? []).filter((p) => p.id !== project.id).map((p): Entry => ({ kind: "progetto", id: p.id, name: p.name, group: t("Projects"), hint: [p.bpm && `${num(p.bpm, 0)} bpm`, keyName(p.key)].filter(Boolean).join(" · "), words: p.source.artist })), // it
      { ...ALL, group: t("Saved"), hint: !saved?.length ? t("Nothing yet: save a track with the bookmark next to its name") : saved.length > 1 ? t("Everything saved, {n}", { n: saved.length }) : t("The one saved item"),
        words: "bookmarks favorites saved segnalibri preferiti salvati" } as Entry, // it
      ...(saved ?? []).map((s): Entry => ({ kind: "salvato", id: s.id, name: s.name, group: t("Saved"), hint: s.pieces ? t("Set of {n}, from {name}", { n: s.pieces.length, name: s.projectName }) : s.projectName, words: [s.note, ...(s.pieces ?? []).map((p) => p.name)].join(" ") })), // it
      ...(web ? [{ kind: "attrezzo", id: NET, name: NET, group: t("Tools##claude"), hint: t("Searches online and reads pages"), words: "internet web online rete" } as Entry] : []), // it
      ...[...kit].sort((a, b) => Number(a.serie) - Number(b.serie)).map((x): Entry => ({ kind: "attrezzo", id: x.nome, name: x.nome, group: t("Tools##claude"), hint: x.descrizione })), // it
      ...crew.map((h): Entry => ({ kind: "helper", id: h.name, name: h.name, group: t("Helpers"), hint: h.description, words: "helper subagent aiutante subagente" })), // it
    ].map((e) => ({ ...e, name: short(e.name) })).filter((e) => e.name);
  }, [on, project, projects, saved, kit, crew, dark, web]);
}

function search(all: Entry[], q: string): Entry[] {
  const words = plain(q).split(/\s+/).filter(Boolean);
  if (!words.length) { const n: Partial<Record<string, number>> = {}; return all.filter((e) => (n[e.kind] = (n[e.kind] ?? 0) + 1) <= FEW[e.kind]); }
  const found = all.flatMap((e) => {
    const name = plain(e.name), rest = plain(`${e.group} ${e.words ?? ""} ${e.kind === "attrezzo" || e.kind === "helper" ? e.hint : ""}`);
    if (!words.every((w) => name.includes(w) || rest.includes(w))) return [];
    return [{ e, score: words.reduce((s, w) => s + (name.startsWith(w) ? 3 : name.includes(` ${w}`) ? 2 : name.includes(w) ? 1 : 0), 0) }];
  }).sort((a, b) => b.score - a.score).slice(0, 30);
  // I gruppi restano interi, prima quello con la voce più vicina a ciò che si è scritto.
  const order = [...new Set(found.map((x) => x.e.group))];
  return order.flatMap((g) => found.filter((x) => x.e.group === g).map((x) => x.e));
}

/** Quelle ancora scritte nel testo, la più lunga prima: «@Voce 2» non è «@Voce». */
export const still = (text: string, tags: Tag[]): Tag[] => {
  let left = text;
  return [...tags].sort((a, b) => b.name.length - a.name.length).filter((x) => { const has = left.includes(`@${x.name}`); left = left.replaceAll(`@${x.name}`, " "); return has; });
};
/** Il testo a pezzi: dispari le cose indicate. */
export const cut = (text: string, tags: Tag[]): string[] => {
  const names = still(text, tags).map((x) => `@${x.name}`.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return names.length ? text.split(new RegExp(`(${names.join("|")})`)) : [text];
};

/** L'elenco che si apre scrivendo «@», e ciò che si è scelto. */
export function useTags(box: RefObject<HTMLTextAreaElement | null>, text: string, setText: (t: string) => void) {
  const [caret, setCaret] = useState(0), [i, setI] = useState(0), [shut, setShut] = useState(-1), [focus, setFocus] = useState(false);
  const chosen = useRef<Tag[]>(writing.tags), next = useRef<number | null>(null);
  const hit = /(?:^|[\s(«"'’])@([^\n@]{0,40})$/.exec(text.slice(0, caret)), q = hit?.[1] ?? "", from = hit ? caret - q.length - 1 : -1;
  const taken = chosen.current.some((x) => q === x.name || q.startsWith(`${x.name} `));
  const want = focus && !!hit && !taken && from !== shut, all = useEntries(want);
  const list = useMemo(() => (want ? search(all, q) : []), [want, all, q]), open = list.length > 0, here = Math.min(i, list.length - 1);
  useLayoutEffect(() => { if (next.current !== null) { box.current?.setSelectionRange(next.current, next.current); setCaret(next.current); next.current = null; } }, [text, box]);
  useEffect(() => { if (from < 0) setShut(-1); }, [from]);
  useEffect(() => setI(0), [q, from]);
  const pick = (e: Entry | undefined) => {
    if (!e) return;
    const { kind, id, name } = e, tail = text.slice(caret);
    chosen.current = [...chosen.current.filter((x) => x.name !== name), { kind, id, name }];
    next.current = from + name.length + 2;
    setText(`${text.slice(0, from)}@${name}${tail.startsWith(" ") ? "" : " "}${tail}`);
    box.current?.focus();
  };
  const now = () => still(text, /@bookmarks(?![\p{L}\p{N}_])/u.test(text) && !chosen.current.some((x) => x.name === ALL.name) ? [...chosen.current, ALL] : chosen.current);
  const track = () => { const el = box.current; if (el) setCaret(el.selectionStart === el.selectionEnd ? el.selectionStart : -1); };
  return {
    open, track, list, here, pick, setI,
    tags: now(),
    take: () => { const taking = now(); chosen.current = []; return taking; },
    /** Riprendendo un messaggio, ciò che indicava resta indicato. */
    give: (l: Tag[]) => { chosen.current = [...chosen.current, ...l]; },
    onFocus: () => setFocus(true), onBlur: () => setFocus(false),
    /** Vero se il tasto è servito all'elenco. */
    onKey: (e: KeyboardEvent): boolean => {
      if (!open || e.nativeEvent.isComposing) return false;
      if (e.key === "ArrowDown") setI((here + 1) % list.length);
      else if (e.key === "ArrowUp") setI((here - 1 + list.length) % list.length);
      else if ((e.key === "Enter" && !e.shiftKey) || e.key === "Tab") pick(list[here]);
      else if (e.key === "Escape") setShut(from);
      else return false;
      e.preventDefault(); e.stopPropagation();
      return true;
    },
  };
}

export function TagList({ list, here, pick, setI }: { list: Entry[]; here: number; pick: (e: Entry) => void; setI: (i: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" }); }, [here, list]);
  let group = "";
  return (
    <div className="tags" id="tags" role="listbox" aria-label={t("Mention something")} ref={ref} onPointerDown={(e) => e.preventDefault()}>
      {list.map((e, k) => {
        const title = e.group !== group ? (group = e.group) : null, icon = e.id === NET ? Globe : ICONS[e.kind];
        return (
          <div key={`${e.kind}${e.id}`} role="presentation">
            {title && <div className="title">{title}</div>}
            <div id={`tag-${k}`} role="option" aria-selected={k === here} className="tagrow" onPointerMove={() => { if (k !== here) setI(k); }} onClick={() => pick(e)}>
              {icon ? <Icon icon={icon} size={16} /> : <i style={{ background: e.color }} aria-hidden />}<span className="cut">{e.name}</span>{e.hint && <small className="cut">{e.hint}</small>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Sotto al testo che si scrive: segna ciò che è indicato, riga per riga, con gli stessi a capo. */
export function Ghost({ text, tags, top }: { text: string; tags: Tag[]; top: number }) {
  if (!tags.length) return null;
  return <div className="echo" aria-hidden><div style={{ transform: `translateY(${-top}px)` }}>{cut(text, tags).map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : s))}{"\n"}</div></div>;
}
