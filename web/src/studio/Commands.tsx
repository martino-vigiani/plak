import { useEffect, useMemo, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import * as act from "../state/actions.ts";
import { send } from "../state/chat.ts";
import { goToMark, leave } from "../state/marks.ts";
import { clock } from "../model/format.ts";
import { get, set, trackById, useStore } from "../state/store.ts";
import { fork, goUp, openProject, redo, refreshProjects, undo } from "../state/sync.ts";
import { view } from "../timeline/view.ts";
import { focusChat, reveal } from "../ui/focus.ts";
import { trackMenu } from "../timeline/Timeline.tsx";
import { setTheme } from "./theme.ts";
import { branchOff } from "./TopBar.tsx";

interface Cmd { name: string; group: string; keys?: string; words?: string; run: () => void }

function commands(): Cmd[] {
  const { project: p, track, projects, projectId, looping, dark } = get();
  const list: Cmd[] = [];
  const t = trackById(p, track);
  if (p) {
    if (t) for (const m of trackMenu(t)) if (m !== "-" && "run" in m && !m.disabled) list.push({ name: m.label, group: t.name, keys: m.keys, run: m.run });
    if (t) list.push({ name: t.mute ? "Riattiva" : "Muto", group: t.name, keys: "M", run: () => act.toggleMute(t) }, { name: t.solo ? "Riascolta tutto" : "Solo questa", group: t.name, keys: "S", run: () => act.toggleSolo(t) });
    list.push(
      { name: player.playing ? "Metti in pausa" : "Ascolta", group: "Brano", keys: "Spazio", words: "play", run: player.toggle },
      { name: "Aggiungi una traccia", group: "Brano", words: "strumento nuova", run: () => set({ panel: "add", track: null }) },
      { name: "Esporta", group: "Brano", words: "salva wav mp3 file scarica", run: () => setTimeout(() => set({ dialog: "export" })) },
      { name: "Volume generale", group: "Brano", words: "master lufs mix", run: () => set({ panel: "master", track: null }) },
      { name: "Crea una variante", group: "Brano", words: "fork ramo branch prova versione", run: () => void branchOff() },
      { name: "Sposta l'ultima modifica in una variante", group: "Brano", words: "fork ramo branch", run: () => void fork({ move: true }) },
      { name: "Storico e varianti", group: "Brano", words: "indietro versioni modifiche albero git fork", run: () => set({ panel: "history", track: null }) },
      { name: "Annulla", group: "Brano", keys: "⌘Z", run: () => void undo() }, { name: "Ripeti l'ultima modifica annullata", group: "Brano", keys: "⇧⌘Z", run: () => void redo() },
      { name: "Taglia al cursore", group: "Brano", keys: "T", words: "dividi split", run: () => act.splitAt(player.position) },
      { name: "Aggiungi un punto", group: "Brano", keys: "N", words: "marker segnaposto nota qui point", run: () => setTimeout(() => leave(player.position)) },
      { name: looping ? "Smetti di ripetere" : "Ripeti la selezione", group: "Brano", keys: "L", words: "loop", run: act.loopSelection },
      { name: "Tutto in vista", group: "Brano", keys: "F", words: "zoom", run: () => view.fit() },
      { name: "Riascolta accordi, tempo e sezioni", group: "Brano", words: "analizza", run: () => void act.run("analyze", {}) },
    );
    for (const x of p.tracks) if (x.id !== track) list.push({ name: x.name, group: "Tracce", run: () => { act.selectTrack(x.id); reveal(x.id); } });
    for (const s of p.sections) list.push({ name: s.label, group: "Vai a", keys: `${Math.floor(s.start / 60)}:${String(Math.floor(s.start % 60)).padStart(2, "0")}`, run: () => { player.seek(s.start); view.reveal(s.start); view.wake(); } });
    for (const m of p.markers) list.push({ name: m.text || "Punto", group: "Vai a", keys: clock(m.start), words: "punto segnaposto", run: () => goToMark(m) });
  }
  const mother = projects?.find((x) => x.id === p?.parent?.id);
  if (mother) list.push({ name: `Torna a «${mother.name}»`, group: "Brano", words: "variante main principale indietro", run: () => goUp(mother) });
  list.push({ name: "Nuovo progetto", group: "Plak", words: "zero vuoto", run: () => void act.newProject() });
  if (p) list.push({ name: "Tutti i progetti", group: "Plak", words: "inizio home", run: () => void openProject(null) });
  list.push({ name: dark ? "Tema chiaro" : "Tema scuro", group: "Plak", words: "aspetto", run: () => setTheme(dark ? "light" : "dark") }, { name: "Attrezzi e proposte", group: "Plak", words: "claude su misura funzioni programmi tool", run: () => setTimeout(() => set({ dialog: "attrezzi" })) }, { name: "Scorciatoie", group: "Plak", keys: "?", run: () => setTimeout(() => set({ dialog: "shortcuts" })) });
  for (const x of projects ?? []) if (x.id !== projectId) list.push({ name: x.parent ? `${x.name} · ${x.parent.song}` : x.name, group: "Progetti", words: `${x.source.artist}${x.parent ? " variante" : ""}`, run: () => void openProject(x.id) });
  return list;
}
const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

export default function Commands() {
  const ref = useRef<HTMLDialogElement>(null), listRef = useRef<HTMLUListElement>(null);
  const [q, setQ] = useState(""), [i, setI] = useState(0);
  const projects = useStore((s) => s.projects), project = useStore((s) => s.project);
  useEffect(() => { ref.current?.showModal(); void refreshProjects(); }, []);
  const all = useMemo(commands, [projects, project]);
  const found = useMemo(() => {
    const words = plain(q).split(/\s+/).filter(Boolean);
    const hits = all.map((c) => {
      const name = plain(c.name), rest = plain(`${c.group} ${c.words ?? ""}`);
      if (!words.every((w) => name.includes(w) || rest.includes(w))) return null;
      return { c, score: words.reduce((n, w) => n + (name.startsWith(w) ? 3 : name.includes(` ${w}`) ? 2 : name.includes(w) ? 1 : 0), 0) };
    }).filter((x) => x !== null);
    if (words.length) hits.sort((a, b) => b.score - a.score);
    const out = hits.map((h) => h.c).slice(0, 60);
    if (q.trim().length > 2) out.push({ name: `Chiedi a Claude: «${q.trim()}»`, group: "Claude", run: () => { if (get().project) void send(q); else focusChat(q); } });
    return out;
  }, [all, q]);
  const close = () => ref.current?.close();
  const pick = (c: Cmd | undefined) => { if (!c) return; close(); set({ dialog: null }); c.run(); };
  useEffect(() => { listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" }); }, [i, found]);
  let group = "";
  return (
    <dialog ref={ref} className="commands" aria-label="Cerca un comando" {...{ closedby: "any" }} onClose={() => set((s) => (s.dialog === "commands" ? { dialog: null } : {}))}>
      <input autoFocus role="combobox" aria-expanded aria-controls="cmds" aria-activedescendant={found[i] ? `cmd-${i}` : undefined} placeholder="Cerca un comando, una traccia, un progetto" aria-label="Cerca" value={q} spellCheck={false}
        onChange={(e) => { setQ(e.target.value); setI(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setI((n) => Math.min(found.length - 1, n + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setI((n) => Math.max(0, n - 1)); }
          else if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); pick(found[i]); }
        }} />
      <ul id="cmds" role="listbox" aria-label="Comandi" ref={listRef}>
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
      {!found.length && <p className="none">Nessun comando con questo nome</p>}
    </dialog>
  );
}
