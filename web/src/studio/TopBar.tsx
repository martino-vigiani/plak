import { Bell, ChevronDown, ChevronLeft, CircleHelp, CornerDownRight, Download, GitBranch, GitBranchPlus, History, Minus, MoreHorizontal, Pause, Play, Plus, Redo2, Repeat, Search, SkipBack, Undo2, Volume2, Wrench, AudioLines } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import { ago, chordName, clock, keyName, num, plural, signed } from "../model/format.ts";
import { barBeat } from "../model/grid.ts";
import { alerts, setAlerts } from "../state/finish.ts";
import { get, set, useStore } from "../state/store.ts";
import { families, below, rootOf } from "../state/roads.ts";
import { commit, fork, openProject, redo, undo } from "../state/sync.ts";
import { view } from "../timeline/view.ts";
import type { ProjectSummary } from "../types.ts";
import { Activity } from "../ui/Activity.tsx";
import { Popover } from "../ui/Popover.tsx";
import { focusChat } from "../ui/focus.ts";
import { Glyphs, Icon, IconButton, type MenuEntry, openMenu } from "../ui/ui.tsx";
import { ExportPopover } from "./Export.tsx";
import { themeMenu } from "./theme.ts";

export function TopBar({ narrow }: { narrow: boolean }) {
  const playing = useStore((s) => s.playing), buffering = useStore((s) => s.buffering);
  const looping = useStore((s) => s.looping);
  const ready = useStore((s) => !!s.project), history = useStore((s) => s.panel === "history");
  const { mother, count } = useRoads();
  const more = (e: React.MouseEvent<HTMLButtonElement>) => { const bell = alerts(); openMenu(e.currentTarget, "Altro", [
    ...(narrow ? [{ label: "Annulla", icon: Undo2, run: () => void undo() }, { label: "Ripristina", icon: Redo2, run: () => void redo() }, { label: "Esporta", icon: Download, run: () => set({ dialog: "export" }) }, { label: "Volume generale", icon: Volume2, run: () => set({ panel: "master", track: null }) }] : innerWidth <= 960 ? [{ label: "Volume generale", icon: Volume2, run: () => set({ panel: "master", track: null }) }] : []),
    { label: "Crea una variante", hint: "Si prova qui, il resto non cambia", icon: GitBranchPlus, disabled: !ready, run: () => void branchOff() },
    { label: "Sposta l'ultima modifica in una variante", icon: GitBranch, disabled: !ready, run: () => void fork({ move: true }) },
    { label: "Storico e varianti", icon: History, run: () => set({ panel: "history", track: null }) },
    "-",
    { label: "Attrezzi", icon: Wrench, run: () => set({ dialog: "attrezzi" }) },
    { label: "Cerca un comando", icon: Search, keys: "⌘K", run: () => set({ dialog: "commands" }) },
    { label: "Scorciatoie", icon: CircleHelp, keys: "?", run: () => set({ dialog: "shortcuts" }) },
    ...(bell ? [{ label: "Avvisa quando Claude finisce", hint: bell.denied ? "Il browser ha negato il permesso" : "Se si è su un'altra finestra", icon: Bell, checked: bell.on, disabled: bell.denied, run: () => setAlerts(!bell.on) }] : []),
    "-", { title: "Aspetto" }, ...themeMenu(),
  ]); };
  return (
    <header className="topbar">
      <div className="left">
        <IconButton icon={ChevronLeft} label="Esci: tutti i progetti" onClick={() => void openProject(null)} />
        <ProjectName mother={mother} count={count} />
        {!narrow && <span className="pair">
          <IconButton small icon={Undo2} label="Annulla" keys="⌘Z" disabled={!ready} onClick={() => void undo()} />
          <IconButton small icon={Redo2} label="Ripristina" keys="⇧⌘Z" disabled={!ready} onClick={() => void redo()} />
          {count > 0 && <button type="button" className="branches num" aria-pressed={history} aria-label={`Storico e varianti: ${count}`} data-tip="Storico e varianti" onClick={() => set({ panel: history ? null : "history", track: null })}><Icon icon={GitBranch} size={16} />{count}</button>}
        </span>}
      </div>
      <div className="transport" role="group" aria-label="Riproduzione">
        <IconButton icon={SkipBack} label="Dall'inizio" keys="Invio" disabled={!ready} onClick={() => { player.seek(0); view.reveal(0); view.wake(); }} />
        <button type="button" className="play" aria-label={playing ? "Pausa" : "Ascolta"} data-tip={playing ? "Pausa" : "Ascolta"} data-keys="Spazio" disabled={!ready} data-wait={playing && buffering ? "" : undefined} onClick={() => player.toggle()}>
          <Glyphs on={playing} a={<Play size={20} fill="currentColor" strokeWidth={0} aria-hidden style={{ marginLeft: 2 }} />} b={<Pause size={20} fill="currentColor" strokeWidth={0} aria-hidden />} />
        </button>
        <IconButton icon={Repeat} label={looping ? "Smetti di ripetere" : "Ripeti"} keys="L" pressed={looping} disabled={!ready} onClick={() => player.toggleLoop()} />
        <Clock />
      </div>
      <div className="right">
        {!narrow && <><Tempo /><Output /><ExportButton /></>}
        <Activity />
        <IconButton icon={MoreHorizontal} label="Altro" menu onClick={more} />
        {narrow && <ExportPopover anchorless />}
      </div>
    </header>
  );
}

/** La strada da cui nasce questa, se c'è ancora, e quante varianti ha tutto il brano. */
function useRoads(): { mother: ProjectSummary | null; count: number } {
  const id = useStore((s) => s.project?.id), up = useStore((s) => s.project?.parent?.id), projects = useStore((s) => s.projects);
  return useMemo(() => ({ mother: projects?.find((p) => p.id === up) ?? null, count: id && projects ? below(rootOf(id), families(projects).kids).length : 0 }), [id, up, projects]);
}
/** Variante nuova da adesso, con la riga di Claude pronta per dire cosa provare. */
export async function branchOff(): Promise<void> {
  if (await fork() && matchMedia("(pointer: fine)").matches) focusChat();
}

/** Tutte le versioni del brano, una sotto quella da cui nasce, con il segno su quella in cui si è. */
function versions(at: HTMLElement): void {
  const { project, projects } = get();
  if (!project || !projects) return;
  const { kids } = families(projects), root = projects.find((p) => p.id === rootOf(project.id)), items: MenuEntry[] = [{ title: "Versioni di questo brano" }];
  const add = (p: ProjectSummary, depth: number): void => {
    const here = p.id === project.id;
    items.push({ label: p.name.length > 44 ? `${p.name.slice(0, 42).trimEnd()}…` : p.name, hint: [here && "Sei qui", p.parent ? ago(p.parent.time) : "Brano di partenza"].filter(Boolean).join(" · "), icon: depth ? CornerDownRight : AudioLines, depth, checked: here, run: () => { if (!here) void openProject(p.id); } });
    for (const k of kids.get(p.id) ?? []) add(k, depth + 1);
  };
  if (root) add(root, 0);
  openMenu(at, "Versioni di questo brano", [...items, "-", { label: "Storico e varianti", icon: History, run: () => set({ panel: "history", track: null }) }]);
}

function ProjectName({ mother, count }: { mother: ProjectSummary | null; count: number }) {
  const name = useStore((s) => s.project?.name ?? ""), artist = useStore((s) => s.project?.source.artist ?? "");
  const [text, setText] = useState<string | null>(null);
  const save = () => {
    const v = text?.trim();
    if (v && v !== name) void commit([{ op: "project.update", patch: { name: v } }], "Nome cambiato");
    setText(null);
  };
  return (
    <div className="pname">
      <div className="grow" data-v={text ?? name}>
        <input value={text ?? name} aria-label="Nome del progetto" spellCheck={false} maxLength={200} title={name.length > 28 ? name : undefined}
          onChange={(e) => setText(e.target.value)} onBlur={save}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") { setText(null); e.stopPropagation(); requestAnimationFrame(() => (document.activeElement as HTMLElement)?.blur()); } }} />
      </div>
      {count > 0 ? <button type="button" className="from cut" aria-haspopup="menu" data-tip="Versioni di questo brano" onClick={(e) => versions(e.currentTarget)}><span className="cut">{mother ? `Variante di ${mother.name}` : `Brano di partenza, ${plural(count, "variante", "varianti")}`}</span><Icon icon={ChevronDown} size={12} /></button> : artist && <small className="cut">{artist}</small>}
    </div>
  );
}

function Clock() {
  const time = useRef<HTMLSpanElement>(null), where = useRef<HTMLSpanElement>(null);
  const duration = useStore((s) => s.project?.duration ?? 0);
  useEffect(() => {
    let a = "", b = "";
    return view.tick((pos) => {
      const t = clock(pos, true);
      if (t !== a && time.current) time.current.textContent = a = t;
      const p = get().project;
      if (!p) return;
      const { bar, beat } = barBeat(view.grid, pos), chord = p.chords.find((c) => pos >= c.start && pos < c.end);
      const w = `${bar < 1 ? "In levare" : `Battuta ${bar}.${beat}`}${chord && chordName(chord.name) ? ` · ${chordName(chord.name)}` : ""}`;
      if (w !== b && where.current) where.current.textContent = b = w;
    });
  }, []);
  return (
    <div className="clock num" aria-hidden>
      <span className="t" ref={time}>0:00.0</span>
      <span className="w"><span ref={where}>Battuta 1.1</span><span className="of"> · {clock(duration)}</span></span>
    </div>
  );
}

function Tempo() {
  const bpm = useStore((s) => s.project?.bpm ?? 120), key = useStore((s) => s.project?.key ?? "");
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={ref} type="button" className="tempo" aria-haspopup="dialog" aria-expanded={open} data-tip="Velocità e tonalità" onClick={() => setOpen(!open)}>
        <span className="num"><b>{num(bpm)}</b> bpm</span>{key && <span>{keyName(key)}</span>}
      </button>
      <Popover anchor={ref} open={open} onClose={() => setOpen(false)} label="Velocità e tonalità" width={276}><TempoForm bpm={bpm} musicKey={key} /></Popover>
    </>
  );
}
function TempoForm({ bpm, musicKey }: { bpm: number; musicKey: string }) {
  const [v, setV] = useState(num(bpm));
  useEffect(() => setV(num(bpm)), [bpm]);
  const save = (n: number) => { if (Number.isFinite(n) && n >= 30 && n <= 300 && Math.abs(n - bpm) > 0.01) void commit([{ op: "project.setTempo", bpm: Math.round(n * 100) / 100 }], `Velocità a ${num(n)} bpm`); else setV(num(bpm)); };
  const move = (s: number) => void commit([{ op: "project.transpose", semitones: s }], `Tutto ${s > 0 ? "più acuto" : "più grave"} di un semitono`);
  return (
    <div className="tform">
      <div className="step"><span><b>Velocità</b><small>Più lento o più veloce, stesse note</small></span>
        <IconButton small icon={Minus} label="Rallenta di 1 bpm" onClick={() => save(bpm - 1)} />
        <input className="num" inputMode="decimal" aria-label="Battiti al minuto" value={v} onChange={(e) => setV(e.target.value)} onBlur={() => save(Number(v.replace(",", ".")))} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
        <IconButton small icon={Plus} label="Accelera di 1 bpm" onClick={() => save(bpm + 1)} />
      </div>
      <div className="step"><span><b>Tonalità</b><small>{musicKey ? keyName(musicKey) : "Non riconosciuta"}, batteria esclusa</small></span>
        <IconButton small icon={Minus} label="Più grave di un semitono" onClick={() => move(-1)} />
        <IconButton small icon={Plus} label="Più acuto di un semitono" onClick={() => move(1)} />
      </div>
    </div>
  );
}

/** Livello d'uscita: due barre e basta, niente scritte che cambiano. Apre il volume generale. */
function Output() {
  const l = useRef<HTMLElement>(null), r = useRef<HTMLElement>(null);
  const on = useStore((s) => s.panel === "master");
  const gain = useStore((s) => s.project?.master.gainDb ?? 0);
  useEffect(() => {
    let L = 0, R = 0;
    const scale = (v: number) => (v > 0.001 ? Math.max(0, 1 + (20 * Math.log10(v)) / 54) : 0);
    return view.tick(() => {
      const m = player.engine?.masterMeter();
      if (!m) return;
      const a = scale(m.peakL), b = scale(m.peakR);
      L = a > L ? a : Math.max(a, L - 0.02); R = b > R ? b : Math.max(b, R - 0.02);
      if (l.current) l.current.style.transform = `scaleX(${Math.min(1, L).toFixed(3)})`;
      if (r.current) r.current.style.transform = `scaleX(${Math.min(1, R).toFixed(3)})`;
    });
  }, []);
  return (
    <button type="button" className="output" aria-pressed={on} aria-label={`Volume generale, ${signed(gain)} dB`} data-tip={`Volume generale, ${signed(gain)} dB`} onClick={() => set({ panel: on ? null : "master", track: null })}>
      <span className="bars"><i><b ref={l} /></i><i><b ref={r} /></i></span>
    </button>
  );
}

function ExportButton() {
  const ref = useRef<HTMLButtonElement>(null);
  const open = useStore((s) => s.dialog === "export");
  const ready = useStore((s) => !!s.project?.tracks.length);
  return (
    <>
      <button ref={ref} type="button" className="btn line" aria-haspopup="dialog" aria-expanded={open} disabled={!ready} onClick={() => set({ dialog: open ? null : "export" })}><Icon icon={Download} size={16} />Esporta</button>
      <ExportPopover anchor={ref} />
    </>
  );
}
