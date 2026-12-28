import { useEffect, useMemo, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import { LANGUAGES, t, type Language } from "../i18n.ts";
import * as act from "../state/actions.ts";
import { send } from "../state/chat.ts";
import { goToMark, leave } from "../state/marks.ts";
import { clock } from "../model/format.ts";
import { api, type Tool } from "../state/api.ts";
import { get, set, trackById, useStore } from "../state/store.ts";
import { fork, goUp, openProject, redo, refreshProjects, undo } from "../state/sync.ts";
import { view } from "../timeline/view.ts";
import { focusChat, reveal } from "../ui/focus.ts";
import { trackMenu } from "../timeline/Timeline.tsx";
import { setLanguage, setTheme } from "./theme.ts";
import { branchOff } from "./TopBar.tsx";

interface Cmd { name: string; group: string; keys?: string; words?: string; run: () => void }

function commands(tools: Tool[]): Cmd[] {
  const { project: p, track, projects, projectId, looping, dark } = get();
  const list: Cmd[] = [];
  const chosen = trackById(p, track);
  if (p) {
    if (chosen) for (const m of trackMenu(chosen)) if (m !== "-" && "run" in m && !m.disabled) list.push({ name: m.label, group: chosen.name, keys: m.keys, run: m.run });
    if (chosen) list.push({ name: t(chosen.mute ? "Unmute" : "Mute"), group: chosen.name, keys: "M", run: () => act.toggleMute(chosen) }, { name: t(chosen.solo ? "Hear all again" : "Solo this one"), group: chosen.name, keys: "S", run: () => act.toggleSolo(chosen) });
    list.push(
      { name: t(player.playing ? "Pause playback" : "Play"), group: t("Song"), keys: t("Space"), words: "play", run: player.toggle },
      { name: t("Add a track"), group: t("Song"), words: "strumento nuova instrument new", // it
         run: () => set({ panel: "add", track: null }) },
      { name: t("Export"), group: t("Song"), words: "salva wav mp3 file scarica save download", // it
         run: () => setTimeout(() => set({ dialog: "export" })) },
      { name: t("Master volume"), group: t("Song"), words: "master lufs mix", run: () => set({ panel: "master", track: null }) },
      { name: t("Create a variant"), group: t("Song"), words: "fork ramo branch prova versione try version", // it
         run: () => void branchOff() },
      { name: t("Move the last change to a variant"), group: t("Song"), words: "fork ramo branch", // it
         run: () => void fork({ move: true }) },
      { name: t("History and variants"), group: t("Song"), words: "indietro versioni modifiche albero git fork back versions changes tree", // it
         run: () => set({ panel: "history", track: null }) },
      { name: t("Undo"), group: t("Song"), keys: "⌘Z", run: () => void undo() }, { name: t("Redo the last undone change"), group: t("Song"), keys: "⇧⌘Z", run: () => void redo() },
      { name: t("Split at the playhead"), group: t("Song"), keys: "T", words: "dividi split cut", // it
         run: () => act.splitAt(player.position) },
      { name: t("Add a marker"), group: t("Song"), keys: "N", words: "marker segnaposto nota qui point note here", // it
         run: () => setTimeout(() => leave(player.position)) },
      { name: t(looping ? "Stop looping" : "Loop the selection"), group: t("Song"), keys: "L", words: "loop", run: act.loopSelection },
      { name: t("Zoom to fit"), group: t("Song"), keys: "F", words: "zoom fit", run: () => view.fit() },
      { name: t("Detect chords, tempo, and sections again"), group: t("Song"), words: "analizza analyze", // it
         run: () => void act.run("analyze", {}) },
    );
    for (const x of p.tracks) if (x.id !== track) list.push({ name: x.name, group: t("Tracks"), run: () => { act.selectTrack(x.id); reveal(x.id); } });
    for (const s of p.sections) list.push({ name: s.label, group: t("Go to"), keys: `${Math.floor(s.start / 60)}:${String(Math.floor(s.start % 60)).padStart(2, "0")}`, run: () => { player.seek(s.start); view.reveal(s.start); view.wake(); } });
    for (const m of p.markers) list.push({ name: m.text || t("Marker"), group: t("Go to"), keys: clock(m.start), words: "punto segnaposto marker point", // it
       run: () => goToMark(m) });
  }
  if (p) for (const x of tools) list.push({ name: x.nome, group: t("Tools"), words: `${x.nome.replaceAll("_", " ")} ${x.descrizione}`, run: () => setTimeout(() => set({ dialog: "attrezzi", tool: x.nome })) }); // it
  const mother = projects?.find((x) => x.id === p?.parent?.id);
  if (mother) list.push({ name: t("Back to “{name}”", { name: mother.name }), group: t("Song"), words: "variante main principale indietro variant back", // it
     run: () => goUp(mother) });
  list.push({ name: t("New project"), group: "Plak", words: "zero vuoto empty blank scratch", // it
     run: () => void act.newProject() });
  if (p) list.push({ name: t("All projects"), group: "Plak", words: "inizio home start", // it
     run: () => void openProject(null) });
  list.push(
    { name: t(dark ? "Light theme" : "Dark theme"), group: "Plak", words: "aspetto appearance theme", run: () => setTheme(dark ? "light" : "dark") }, // it
    { name: t("Tools and ideas"), group: "Plak", words: "claude su misura funzioni programmi tool custom functions programs", run: () => setTimeout(() => set({ dialog: "attrezzi" })) }, // it
    { name: t("Helpers"), group: "Plak", words: "aiutanti subagenti subagents agents opinion parere claude", run: () => setTimeout(() => set({ dialog: "helpers" })) }, // it
    { name: t("Disk space"), group: "Plak", words: "spazio disco modelli cestino pulizia storage models trash clean download", run: () => setTimeout(() => set({ dialog: "space" })) }, // it
    { name: t("Shortcuts"), group: "Plak", keys: "?", run: () => setTimeout(() => set({ dialog: "shortcuts" })) },
    ...(Object.keys(LANGUAGES) as Language[]).map((k) => ({ name: t("Language: {name}", { name: LANGUAGES[k] }), group: "Plak", words: "lingua language italiano english inglese", run: () => setLanguage(k) })), // it
  );
  for (const x of projects ?? []) if (x.id !== projectId) list.push({ name: x.parent ? `${x.name} · ${x.parent.song}` : x.name, group: t("Projects"), words: `${x.source.artist}${x.parent ? " variante variant" : ""}`, // it
     run: () => void openProject(x.id) });
  return list;
}
const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

export default function Commands() {
  const ref = useRef<HTMLDialogElement>(null), listRef = useRef<HTMLUListElement>(null);
  const [q, setQ] = useState(""), [i, setI] = useState(0);
  const projects = useStore((s) => s.projects), project = useStore((s) => s.project);
  const [tools, setTools] = useState<Tool[]>([]);
  useEffect(() => { ref.current?.showModal(); void refreshProjects(); if (get().project) void api.tools().then(setTools, () => {}); }, []);
  const all = useMemo(() => commands(tools), [projects, project, tools]);
  const found = useMemo(() => {
    const words = plain(q).split(/\s+/).filter(Boolean);
    const hits = all.map((c) => {
      const name = plain(c.name), rest = plain(`${c.group} ${c.words ?? ""}`);
      if (!words.every((w) => name.includes(w) || rest.includes(w))) return null;
      return { c, score: words.reduce((n, w) => n + (name.startsWith(w) ? 3 : name.includes(` ${w}`) ? 2 : name.includes(w) ? 1 : 0), 0) };
    }).filter((x) => x !== null);
    if (words.length) hits.sort((a, b) => b.score - a.score);
    const out = hits.map((h) => h.c).slice(0, 60);
    if (q.trim().length > 2) out.push({ name: t("Ask Claude: “{q}”", { q: q.trim() }), group: "Claude", run: () => { if (get().project) void send(q); else focusChat(q); } });
    return out;
  }, [all, q]);
  const close = () => ref.current?.close();
  const pick = (c: Cmd | undefined) => { if (!c) return; close(); set({ dialog: null }); c.run(); };
  useEffect(() => { listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" }); }, [i, found]);
  let group = "";
  return (
    <dialog ref={ref} className="commands" aria-label={t("Search commands")} {...{ closedby: "any" }} onClose={() => set((s) => (s.dialog === "commands" ? { dialog: null } : {}))}>
      <input autoFocus role="combobox" aria-expanded aria-controls="cmds" aria-activedescendant={found[i] ? `cmd-${i}` : undefined} placeholder={t("Search for a command, track, or project")} aria-label={t("Search")} value={q} spellCheck={false}
        onChange={(e) => { setQ(e.target.value); setI(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setI((n) => Math.min(found.length - 1, n + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setI((n) => Math.max(0, n - 1)); }
          else if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); pick(found[i]); }
        }} />
      <ul id="cmds" role="listbox" aria-label={t("Commands")} ref={listRef}>
        {found.map((c, k) => {
          const title = !q && c.group !== group ? (group = c.group) : null;
          return (
            <li key={`${c.group}${c.name}${k}`} role="presentation">
              {title && <div className="title cut">{title}</div>}
              <div id={`cmd-${k}`} role="option" aria-selected={k === i} className="cmd" onPointerMove={() => setI(k)} onClick={() => pick(c)}>
                <span className="cut">{c.name}</span>{q && <small className="cut">{c.group}</small>}{c.keys && <kbd className="num">{c.keys}</kbd>}
              </div>
            </li>
          );
        })}
      </ul>
      {!found.length && <p className="none">{t("No command by that name")}</p>}
    </dialog>
  );
}
