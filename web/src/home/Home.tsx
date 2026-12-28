import { ArrowRight, AudioLines, Blend, CircleAlert, Copy, Drum, FileAudio, GitBranch, GitBranchPlus, MoreHorizontal, Plus, Trash2 } from "lucide-react";
import { createContext, memo, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ago, clock, keyName, num, plural, youtubeUrl } from "../model/format.ts";
import { newProject, removeProject, run } from "../state/actions.ts";
import { api } from "../state/api.ts";
import { send } from "../state/chat.ts";
import { below, families, type Families } from "../state/roads.ts";
import { get, oops, remember, set, useStore } from "../state/store.ts";
import { openProject, refreshProjects } from "../state/sync.ts";
import type { ProjectSummary } from "../types.ts";
import { themeMenu } from "../studio/theme.ts";
import { cx, Icon, IconButton, openMenu } from "../ui/ui.tsx";
import { Activity } from "../ui/Activity.tsx";
import { focusChat } from "../ui/focus.ts";
import { useFlow, useFresh } from "../ui/motion.ts";
import { chooseFile, useDrop } from "./files.ts";
import { Line } from "./Line.tsx";

const ASK = "Un beat lo-fi a 82 bpm, con un piano caldo";
const isImport = (type: string) => type === "import.url" || type === "import.file";

export function Home() {
  const projects = useStore((s) => s.projects), online = useStore((s) => s.conn !== "offline");
  const [text, setText] = useState(""), [asking, setAsking] = useState(false), [error, setError] = useState<string | null>(null), [pulse, setPulse] = useState(0);
  const [jobId, setJobId] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  // Un import già in corso si ritrova anche ricaricando la pagina.
  const job = useStore((s) => (jobId ? s.jobs[jobId] : Object.values(s.jobs).find((j) => isImport(j.type) && (j.status === "running" || j.status === "queued") && !j.params.projectId)));
  const began = useCallback((id: string | null) => { setJobId(id); setError(null); }, []);
  const over = useDrop(began);
  const url = youtubeUrl(text), busy = !!job && (job.status === "running" || job.status === "queued");
  const goal = (job?.result?.projectId as string | undefined) ?? job?.projectId ?? null;

  useEffect(() => { if (matchMedia("(pointer: fine)").matches) input.current?.focus(); }, []);
  useEffect(() => {
    if (!job || job.id !== jobId) return;
    if (job.status === "done") { setJobId(null); if (goal && document.visibilityState === "visible") void openProject(goal); else void refreshProjects(); }
    if (job.status === "error") { setError(job.error ?? "L'importazione non è riuscita"); setJobId(null); }
    if (job.status === "cancelled") setJobId(null);
  }, [job, jobId, goal]);

  const go = async () => {
    const v = text.trim();
    if (!v) return;
    setError(null);
    if (url) { setJobId(await run("import.url", { url })); return; }
    if (/^https?:\/\//i.test(v)) { setError("Questo link non è di YouTube. Si può anche trascinare qui un file audio."); return; }
    const id = await newProject(v.length > 40 ? `${v.slice(0, 38).trimEnd()}…` : v);
    if (id) { while (!get().project) await new Promise((r) => setTimeout(r, 30)); set({ chatOpen: true }); void send(v); }
  };

  return (
    <div className="home">
      <header><span className="mark"><AudioLines size={20} strokeWidth={2} aria-hidden />Plak</span>
        <nav><a className="btn" href="#/projects">My Projects</a><Activity /><More /></nav>
      </header>
      <main>
        <section className={cx("start", over && "over")}>
          <h1 className="sr">Comincia un progetto</h1>
          {busy && job ? (
            <div className="importing" aria-live="polite">
              <p className="big">{job.message || "In coda"}</p>
              <span className="num pct" aria-hidden>{Math.round(job.progress * 100)}%</span>
            </div>
          ) : (
            <form className="paste" onSubmit={(e) => { e.preventDefault(); void go(); }}>
              <input ref={input} value={over ? "" : text} aria-label={asking ? "Descrivi un beat a Claude" : "Link di YouTube, oppure la descrizione di un beat"} aria-invalid={!!error} aria-describedby={error ? "start-err" : undefined}
                placeholder={over ? "Lascia qui il file" : asking ? ASK : "Incolla un link di YouTube"} spellCheck={false} autoComplete="off" enterKeyHint="go"
                onChange={(e) => { setText(e.target.value); setPulse((n) => n + 1); setError(null); }}
                onPaste={(e) => { const v = e.clipboardData.getData("text"); if (youtubeUrl(v) && !text) { e.preventDefault(); setText(v.trim()); setPulse((n) => n + 1); } }} />
              {text.trim() && <button type="submit" className="btn main big" disabled={!online}>{url ? <>Apri il brano<Icon icon={ArrowRight} /></> : /^https?:/i.test(text) ? <>Apri<Icon icon={ArrowRight} /></> : <>Crea con Claude<Icon icon={ArrowRight} /></>}</button>}
            </form>
          )}
          <Line seed={url ?? (job ? job.id : "")} open={!!url || !!over} progress={busy && job ? job.progress : null} pulse={pulse} />
          {error && <p className="err" id="start-err" role="alert"><Icon icon={CircleAlert} size={18} />{error}</p>}
          {busy && job ? (
            <div className="ways">
              <button type="button" className="btn main" disabled={!goal} onClick={() => goal && void openProject(goal)}>{goal ? "Entra subito" : "Tra poco si può entrare"}</button>
              <button type="button" className="btn" onClick={() => void api.cancelJob(job.id).catch(oops)}>Interrompi</button>
              {goal && <span className="dim">Le tracce arrivano man mano, dentro il progetto.</span>}
            </div>
          ) : !error && (
            <div className="ways">
              <button type="button" className="btn" onClick={() => chooseFile(began)}><Icon icon={FileAudio} size={16} />Scegli un file</button>
              <button type="button" className="btn" onClick={() => void newProject()}><Icon icon={Plus} size={16} />Parti da zero</button>
              <button type="button" className="btn" aria-pressed={asking} onClick={() => { setAsking(true); input.current?.focus(); }}><Icon icon={Drum} size={16} />Descrivi un beat</button>
            </div>
          )}
        </section>
        <section className="shelf" aria-labelledby="shelf-t">
          {projects && projects.length > 0 && <h2 id="shelf-t">My Projects</h2>}
          {projects === null ? <div className="wait" aria-busy={online}>{online && [0, 1, 2].map((i) => <i key={i} />)}</div>
            : projects.length === 0 ? <p className="first">Il primo brano aperto resta qui, pronto da riprendere.</p>
              : <Shelf projects={projects} />}
        </section>
      </main>
    </div>
  );
}

export const More = () => (
  <IconButton icon={MoreHorizontal} label="Altro" menu onClick={(e) => openMenu(e.currentTarget, "Altro", [{ label: "Cerca un comando", keys: "⌘K", run: () => set({ dialog: "commands" }) }, { label: "Scorciatoie", keys: "?", run: () => set({ dialog: "shortcuts" }) }, "-", { title: "Aspetto" }, ...themeMenu()])} />
);

/** Aspetta che il progetto sia sullo schermo; rinuncia se non si apre o se intanto si va altrove. */
async function opened(id: string): Promise<boolean> {
  for (let i = 0; i < 200; i++) {
    const s = get();
    if (s.project?.id === id && document.querySelector("#chiedi")) return true;
    if (s.projectError || (i > 10 && s.projectId !== id)) return false;
    await new Promise((r) => setTimeout(r, 50));
  }
  return false;
}
const Rows = createContext<Families["kids"]>(new Map());
/** I progetti, ciascuno con le sue varianti sotto. */
export function Shelf({ projects, flat }: { projects: ProjectSummary[]; flat?: boolean }) {
  const { roots, kids } = useMemo(() => flat ? { roots: projects, kids: new Map() as Families["kids"] } : families(projects), [projects, flat]);
  const list = useRef<HTMLUListElement>(null), fresh = useFresh();
  useFlow(list, roots.map((p) => p.id).join());
  return <Rows value={kids}><ul ref={list} className={cx("flow", fresh && "enter")}>{roots.map((p) => <Family key={p.id} p={p} />)}</ul></Rows>;
}
function Family({ p }: { p: ProjectSummary }) {
  const kids = useContext(Rows), all = below(p.id, kids), n = all.length, last = all.reduce((a, b) => (b.updated > a.updated ? b : a), p), k = `aperto.${p.id}`;
  const [open, setOpen] = useState(() => localStorage.getItem(`plak.${k}`) === "1");
  return (
    <li data-flow={p.id}>
      <ProjectRow p={last} song={p} kin={n} open={open} onOpen={() => { remember(k, open ? "0" : "1"); setOpen(!open); }} />
      {n > 0 && <div className={cx("unfold", open && "open")} inert={!open}><div><ul className="roads"><li><ProjectRow p={p} branch last={last === p} /><Roads of={p.id} last={last} /></li></ul></div></div>}
    </li>
  );
}
/** Le linee scendono dal brano alle varianti, e da una variante alle sue. */
function Roads({ of, last }: { of: string; last: ProjectSummary }) {
  const own = useContext(Rows).get(of);
  return own ? <ul className="roads">{own.map((k) => <li key={k.id}><ProjectRow p={k} branch last={k === last} /><Roads of={k.id} last={last} /></li>)}</ul> : null;
}

/** `song`: la riga di un brano. Porta il suo nome e apre `p`, la versione su cui si è lavorato per ultima; le altre stanno sotto. */
const ProjectRow = memo(function ProjectRow({ p, song = p, kin = 0, open, onOpen, branch, last }: { p: ProjectSummary; song?: ProjectSummary; kin?: number; open?: boolean; onOpen?: () => void; branch?: boolean; last?: boolean }) {
  const actions = (at: { x: number; y: number } | HTMLElement) => openMenu(at, p.name, [
    { label: "Crea una variante", icon: GitBranchPlus, run: () => void api.fork(p.id, {}).then((v) => openProject(v.id), oops) },
    { label: "Fai un remix con…", icon: Blend, run: () => void openProject(p.id).then(() => opened(p.id)).then((ok) => { if (ok) focusChat("Fai un remix di questo brano con "); }) },
    { label: "Duplica", icon: Copy, run: () => void api.duplicate(p.id).then(refreshProjects, oops) },
    // Un brano con varianti si toglie una versione alla volta, dall'elenco sotto: qui non si saprebbe quale.
    ...(kin ? [] : [{ label: "Elimina", icon: Trash2, run: () => removeProject(p) }]),
  ]);
  const arriving = useStore((s) => Object.values(s.jobs).some((j) => j.projectId === p.id && isImport(j.type) && (j.status === "running" || j.status === "queued")));
  const from = p !== song ? `Ultima versione: ${p.name}` : branch ? [!p.parent && "Versione di partenza", last && "La più recente"].filter(Boolean).join(", ") : p.parent && `variante di ${p.parent.song}`;
  const meta = [from, p.trackCount ? plural(p.trackCount, "traccia", "tracce") : arriving ? "in arrivo" : "vuoto", p.key && keyName(p.key), p.bpm && p.trackCount ? `${num(p.bpm, 0)} bpm` : "", !from && !branch && p.source.artist].filter(Boolean).join(" · ");
  return (
    <div className="prow" onContextMenu={(e) => { e.preventDefault(); actions({ x: e.clientX, y: e.clientY }); }}>
      <a href={`#/p/${p.id}`} className="pmain">
        <span className="ptext"><b className="cut" title={song.name.length > 34 ? song.name : undefined}>{song.name}</b><small className="cut" title={from ? meta : undefined}>{meta}</small></span>
        <Overview data={p.overview} />
        <span className="pwhen num"><span>{p.duration ? clock(p.duration) : "–"}</span><small>{ago(p.updated)}</small></span>
      </a>
      {kin > 0 && <button type="button" className="branches num" aria-expanded={open} aria-label={`${open ? "Chiudi" : "Mostra"} ${plural(kin, "la variante", "le varianti")} di ${song.name}`} data-tip={plural(kin, "variante", "varianti")} onClick={onOpen}><Icon icon={GitBranch} size={16} />{kin}</button>}
      <IconButton small quiet icon={MoreHorizontal} label={`Azioni per ${p.name}`} menu onClick={(e) => actions(e.currentTarget)} />
    </div>
  );
});

function Overview({ data }: { data: number[] }) {
  const w = 600, h = 48, n = data.length, step = w / Math.max(1, n);
  let d = "";
  for (let i = 0; i < n; i++) { const v = Math.max(0.6, (data[i] as number) * (h / 2 - 1)); d += `M${(i * step + step / 2).toFixed(1)} ${(h / 2 - v).toFixed(1)}v${(v * 2).toFixed(1)}`; }
  return <svg className="over" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden>{n ? <path d={d} vectorEffect="non-scaling-stroke" /> : <path className="flat" d={`M0 ${h / 2}H${w}`} vectorEffect="non-scaling-stroke" />}</svg>;
}
