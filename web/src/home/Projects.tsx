import { AudioLines, Bookmark, BookmarkX, FolderOpen, Layers, MoreHorizontal, Pause, Play, Plus, Search } from "lucide-react";
import { useEffect, useRef, useState, type MouseEvent } from "react";
import { plural, t } from "../i18n.ts";
import { ago, keyName, num } from "../model/format.ts";
import { newProject, unsaved } from "../state/actions.ts";
import { api } from "../state/api.ts";
import { get, oops, remember, set, useStore } from "../state/store.ts";
import { loadInstruments } from "../inspector/Instruments.tsx";
import { openProject, refreshSaved } from "../state/sync.ts";
import type { SavedTrack } from "../types.ts";
import { Activity } from "../ui/Activity.tsx";
import { useFlow } from "../ui/motion.ts";
import { cx, Icon, IconButton, openMenu, rich } from "../ui/ui.tsx";
import { More, Shelf } from "./Home.tsx";

const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

/** Tutti i progetti e i salvati, in una pagina che si cerca. */
export function Projects() {
  const projects = useStore((s) => s.projects), saved = useStore((s) => s.saved), instruments = useStore((s) => s.instruments), online = useStore((s) => s.conn !== "offline");
  const [q, setQ] = useState(""), box = useRef<HTMLInputElement>(null);
  useEffect(() => { void loadInstruments(); }, []);
  const words = plain(q).split(/\s+/).filter(Boolean), hit = (...v: (string | null | undefined)[]) => { const all = plain(v.filter(Boolean).join(" ")); return words.every((w) => all.includes(w)); };
  const named = (id: string | null) => instruments?.find((i) => i.id === id)?.name ?? "";
  const list = projects?.filter((p) => hit(p.name, p.parent?.song, p.source.artist, keyName(p.key))) ?? null, kept = saved?.filter((s) => hit(s.name, s.note, s.projectName, named(s.instrument), ...(s.pieces ?? []).flatMap((p) => [p.name, named(p.instrument)]))) ?? [];
  const keep = useRef<HTMLUListElement>(null);
  useFlow(keep, kept.map((s) => s.id).join());
  return (
    <div className="home">
      <header><a className="mark" href="#/" aria-label={t("Plak home")}><AudioLines size={20} strokeWidth={2} aria-hidden />Plak</a><nav><Activity /><More /></nav></header>
      <main className="all">
        <div className="top">
          <h1>{t("My Projects")}</h1>
          <button type="button" className="btn main" disabled={!online} onClick={() => void newProject()}><Icon icon={Plus} size={16} />{t("New project")}</button>
        </div>
        {(projects?.length ?? 0) + (saved?.length ?? 0) > 0 && <label className="find"><Icon icon={Search} size={16} /><input ref={box} type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Search by name, artist, or key")} aria-label={t("Search projects and saved items")} spellCheck={false} autoComplete="off" /></label>}
        <section className="shelf" aria-label={t("Projects")}>
          {list === null ? <div className="wait" aria-busy={online}>{online && [0, 1, 2].map((i) => <i key={i} />)}</div>
            : list.length ? <Shelf projects={list} flat={words.length > 0} />
              : <p className="first">{q ? t("No project matches “{q}”.", { q }) : t("Songs you open or start from scratch show up here.")}</p>}
        </section>
        <section className="shelf" aria-labelledby="kept-t">
          <h2 id="kept-t">{t("Saved")}</h2>
          {kept.length ? <ul ref={keep} className="flow">{kept.map((s) => s.pieces ? <SavedWhole key={s.id} s={s} named={named} /> : <SavedRow key={s.id} s={s} named={named} />)}</ul>
            : <p className="first">{q && saved?.length ? t("Nothing saved matches “{q}”.", { q }) : rich(t("The bookmark {icon} next to a track’s name keeps it here, ready to reuse in other songs. If a whole moment sounds good, ask Claude to save the mix."), { icon: <Icon icon={Bookmark} size={15} /> })}</p>}
        </section>
      </main>
    </div>
  );
}

type Row = { s: SavedTrack; named: (id: string | null) => string };
const spot = (s: SavedTrack) => [s.key && keyName(s.key), `${num(s.bpm, 0)} bpm`];
const sound = (track: { kind: string; instrument: string | null }, named: Row["named"]) => named(track.instrument) || (track.kind === "audio" ? "audio" : "");
async function openAt(s: SavedTrack, trackId: string | null): Promise<void> {
  await openProject(s.projectId);
  for (let i = 0; i < 100 && get().project?.id !== s.projectId; i++) await new Promise((r) => setTimeout(r, 50));
  if (trackId && get().project?.tracks.some((x) => x.id === trackId)) set({ track: trackId, panel: "track" });
}
function useActions(s: SavedTrack) {
  const there = useStore((x) => x.projects?.some((p) => p.id === s.projectId) ?? false);
  const actions = (at: { x: number; y: number } | HTMLElement) => openMenu(at, s.name, [
    { label: t("Open its project"), icon: FolderOpen, disabled: !there, run: () => void openAt(s, s.trackId) },
    { label: t("Remove from saved"), icon: BookmarkX, run: () => void api.unsave(s.id).then(() => { unsaved(s); return refreshSaved(); }, oops) },
  ]);
  return { there, actions, onContextMenu: (e: MouseEvent) => { e.preventDefault(); actions({ x: e.clientX, y: e.clientY }); } };
}

function SavedRow({ s, named }: Row) {
  const { there, actions, onContextMenu } = useActions(s);
  const meta = [sound(s, named), s.notes ? plural(s.notes, "{n} note", "{n} notes", { n: num(s.notes, 0) }) : "", ...spot(s)].filter(Boolean).join(" · ");
  return (
    <li className="prow kept" data-flow={s.id} onContextMenu={onContextMenu}>
      <button type="button" className="pmain" disabled={!there} onClick={() => void openAt(s, s.trackId)}>
        <i style={{ background: s.color }} />
        <span className="ptext"><b className="cut">{s.name}</b><small className="cut">{meta}</small></span>
        <span className="cut from">{s.note || s.projectName}</span>
        <small className="num">{ago(s.created)}</small>
      </button>
      <IconButton small quiet icon={MoreHorizontal} label={t("Actions for {name}", { name: s.name })} menu onClick={(e) => actions(e.currentTarget)} />
    </li>
  );
}

/** Un insieme: si apre sul testo che spiega come rifarlo e sulle tracce che lo fanno, appese a lui come le varianti a un brano. */
function SavedWhole({ s, named }: Row) {
  const { there, actions, onContextMenu } = useActions(s), pieces = s.pieces ?? [], k = `aperto.${s.id}`;
  const [open, setOpen] = useState(() => localStorage.getItem(`plak.${k}`) === "1"), [on, setOn] = useState(false), audio = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => audio.current?.pause(), []);
  const flip = () => { remember(k, open ? "0" : "1"); setOpen(!open); };
  const hear = () => {
    if (on) { audio.current?.pause(); return; }
    const a = new Audio(api.heardUrl(s));
    if (heard !== a) heard?.pause();
    audio.current = heard = a;
    a.onpause = a.onended = () => setOn(false);
    setOn(true);
    a.play().catch(() => { setOn(false); oops(new Error(t("This saved item won’t play"))); });
  };
  const count = plural(pieces.length, "{n} track", "{n} tracks");
  return (
    <li data-flow={s.id}>
      <div className="prow kept whole" onContextMenu={onContextMenu}>
        <button type="button" className="pmain" aria-expanded={open} onClick={flip}>
          <span className="dots" aria-hidden>{pieces.slice(0, 3).map((p) => <i key={p.trackId} style={{ background: p.color }} />)}</span>
          <span className="ptext"><b className="cut">{s.name}</b><small className="cut">{[count, ...spot(s)].filter(Boolean).join(" · ")}</small></span>
          <span className="cut from">{s.note.split("\n", 1)[0]}</span>
          <small className="num">{ago(s.created)}</small>
        </button>
        {s.heard && <IconButton small quiet icon={Play} other={Pause} pressed={on} label={t(on ? "Stop" : "Hear how it was")} onClick={hear} />}
        <button type="button" className="branches num" aria-expanded={open} aria-label={open ? plural(pieces.length, "Hide {n} track of {name}", "Hide {n} tracks of {name}", { name: s.name }) : plural(pieces.length, "Show {n} track of {name}", "Show {n} tracks of {name}", { name: s.name })} data-tip={count} onClick={flip}><Icon icon={Layers} size={16} />{pieces.length}</button>
        <IconButton small quiet icon={MoreHorizontal} label={t("Actions for {name}", { name: s.name })} menu onClick={(e) => actions(e.currentTarget)} />
      </div>
      <div className={cx("unfold", open && "open")} inert={!open}><div>
        <p className="recipe">{s.note}</p>
        <ul className="roads">{pieces.map((p) => (
          <li key={p.trackId}><div className="prow kept">
            <button type="button" className="pmain" disabled={!there} onClick={() => void openAt(s, p.trackId)}>
              <i style={{ background: p.color }} />
              <span className="ptext"><b className="cut">{p.name}</b><small className="cut">{[sound(p, named), p.notes ? plural(p.notes, "{n} note", "{n} notes", { n: num(p.notes, 0) }) : ""].filter(Boolean).join(" · ")}</small></span>
              <span className="cut from" title={p.note || undefined}>{p.note}</span>
            </button>
          </div></li>
        ))}</ul>
      </div></div>
    </li>
  );
}
/** L'ascolto in corso: ce n'è uno solo. */
let heard: HTMLAudioElement | null = null;
