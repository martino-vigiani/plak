import { ArrowRight, AudioLines, Blend, CircleAlert, Copy, Drum, FileAudio, GitBranch, GitBranchPlus, MoreHorizontal, Plus, Trash2 } from "lucide-react";
import { createContext, memo, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { plural, t } from "../i18n.ts";
import { ago, clock, keyName, num, youtubeUrl } from "../model/format.ts";
import { newProject, removeProject, run } from "../state/actions.ts";
import { api } from "../state/api.ts";
import { send } from "../state/chat.ts";
import { below, families, type Families } from "../state/roads.ts";
import { get, oops, remember, set, useStore } from "../state/store.ts";
import { openProject, refreshProjects } from "../state/sync.ts";
import type { ProjectSummary } from "../types.ts";
import { languageMenu, themeMenu } from "../studio/theme.ts";
import { cx, Icon, IconButton, openMenu } from "../ui/ui.tsx";
import { Activity } from "../ui/Activity.tsx";
import { focusChat } from "../ui/focus.ts";
import { useFlow, useFresh } from "../ui/motion.ts";
import { chooseFile, useDrop } from "./files.ts";
import { Line } from "./Line.tsx";

const ASK = t("A lo-fi beat at 82 bpm with a warm piano");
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
    if (job.status === "error") { setError(job.error ?? t("The import failed")); setJobId(null); }
    if (job.status === "cancelled") setJobId(null);
  }, [job, jobId, goal]);

  const go = async () => {
    const v = text.trim();
    if (!v) return;
    setError(null);
    if (url) { setJobId(await run("import.url", { url })); return; }
    if (/^https?:\/\//i.test(v)) { setError(t("This isn’t a YouTube link. You can also drop an audio file here.")); return; }
    const id = await newProject(v.length > 40 ? `${v.slice(0, 38).trimEnd()}…` : v);
    if (id) { while (!get().project) await new Promise((r) => setTimeout(r, 30)); set({ chatOpen: true }); void send(v); }
  };

  return (
    <div className="home">
      <header><span className="mark"><AudioLines size={20} strokeWidth={2} aria-hidden />Plak</span>
        <nav><a className="btn" href="#/projects">{t("My Projects")}</a><Activity /><More /></nav>
      </header>
      <main>
        <section className={cx("start", over && "over")}>
          <h1 className="sr">{t("Start a project")}</h1>
          {busy && job ? (
            <div className="importing" aria-live="polite">
              <p className="big">{job.message || t("Queued")}</p>
              <span className="num pct" aria-hidden>{Math.round(job.progress * 100)}%</span>
            </div>
          ) : (
            <form className="paste" data-yours="" onSubmit={(e) => { e.preventDefault(); void go(); }}>
              <input ref={input} value={over ? "" : text} aria-label={t(asking ? "Describe a beat to Claude" : "A YouTube link, or a beat description")} aria-invalid={!!error} aria-describedby={error ? "start-err" : undefined}
                placeholder={over ? t("Drop the file here") : asking ? ASK : t("Paste a YouTube link")} spellCheck={false} autoComplete="off" enterKeyHint="go"
                onChange={(e) => { setText(e.target.value); setPulse((n) => n + 1); setError(null); }}
                onPaste={(e) => { const v = e.clipboardData.getData("text"); if (youtubeUrl(v) && !text) { e.preventDefault(); setText(v.trim()); setPulse((n) => n + 1); } }} />
              {text.trim() && <button type="submit" className="btn main big" disabled={!online}>{url ? <>{t("Open song")}<Icon icon={ArrowRight} /></> : /^https?:/i.test(text) ? <>{t("Open")}<Icon icon={ArrowRight} /></> : <>{t("Create with Claude")}<Icon icon={ArrowRight} /></>}</button>}
            </form>
          )}
          <Line seed={url ?? (job ? job.id : "")} open={!!url || !!over} progress={busy && job ? job.progress : null} pulse={pulse} />
          {error && <p className="err" id="start-err" role="alert"><Icon icon={CircleAlert} size={18} />{error}</p>}
          {busy && job ? (
            <div className="ways">
              <button type="button" className="btn main" disabled={!goal} onClick={() => goal && void openProject(goal)}>{t(goal ? "Open now" : "Ready to open soon")}</button>
              <button type="button" className="btn" onClick={() => void api.cancelJob(job.id).catch(oops)}>{t("Cancel##job")}</button>
              {goal && <span className="dim">{t("Tracks show up in the project as they’re ready.")}</span>}
            </div>
          ) : !error && (
            <div className="ways">
              <button type="button" className="btn" data-yours="" onClick={() => chooseFile(began)}><Icon icon={FileAudio} size={16} />{t("Choose a file")}</button>
              <button type="button" className="btn" onClick={() => void newProject()}><Icon icon={Plus} size={16} />{t("Start from scratch")}</button>
              <button type="button" className="btn" aria-pressed={asking} onClick={() => { setAsking(true); input.current?.focus(); }}><Icon icon={Drum} size={16} />{t("Describe a beat")}</button>
            </div>
          )}
        </section>
        <section className="shelf" aria-labelledby="shelf-t">
          {projects && projects.length > 0 && <h2 id="shelf-t">{t("My Projects")}</h2>}
          {projects === null ? <div className="wait" aria-busy={online}>{online && [0, 1, 2].map((i) => <i key={i} />)}</div>
            : projects.length === 0 ? <p className="first">{t("The first song you open stays here, ready to pick up.")}</p>
              : <Shelf projects={projects} />}
        </section>
      </main>
    </div>
  );
}

export const More = () => (
  <IconButton icon={MoreHorizontal} label={t("More")} menu onClick={(e) => openMenu(e.currentTarget, t("More"), [{ label: t("Disk space"), run: () => set({ dialog: "space" }) }, { label: t("Search commands"), keys: "⌘K", run: () => set({ dialog: "commands" }) }, { label: t("Shortcuts"), keys: "?", run: () => set({ dialog: "shortcuts" }) }, "-", { title: t("Appearance") }, ...themeMenu(), "-", { title: t("Language") }, ...languageMenu()])} />
);

/** Aspetta che il progetto sia sullo schermo; rinuncia se non si apre o se intanto si va altrove. */
async function opened(id: string): Promise<boolean> {
  for (let i = 0; i < 200; i++) {
    const s = get();
    if (s.project?.id === id && document.querySelector("#chiedi")) return true; // it
    if (s.projectError || (i > 10 && s.projectId !== id)) return false;
    await new Promise((r) => setTimeout(r, 50));
  }
  return false;
}
const NONE: Omit<Families, "roots"> = { kids: new Map(), tries: new Map(), songs: new Map() };
const Rows = createContext(NONE);
/** I progetti, ciascuno con le sue varianti sotto; a remix also with its other attempts and the songs it is made from. */
export function Shelf({ projects, flat }: { projects: ProjectSummary[]; flat?: boolean }) {
  const all = useMemo(() => flat ? { roots: projects, ...NONE } : families(projects), [projects, flat]), { roots } = all;
  const list = useRef<HTMLUListElement>(null), fresh = useFresh();
  useFlow(list, roots.map((p) => p.id).join());
  return <Rows value={all}><ul ref={list} className={cx("flow", fresh && "enter")}>{roots.map((p) => <Family key={p.id} p={p} />)}</ul></Rows>;
}
function Family({ p }: { p: ProjectSummary }) {
  const { kids, tries, songs } = useContext(Rows), all = below(p.id, kids), n = all.length, others = tries.get(p.id) ?? [], from = songs.get(p.id) ?? [], last = all.reduce((a, b) => (b.updated > a.updated ? b : a), p), k = `aperto.${p.id}`;
  const [open, setOpen] = useState(() => localStorage.getItem(`plak.${k}`) === "1");
  const kin = n + others.length + from.length, what = [n && plural(n, "{n} variant", "{n} variants"), others.length && plural(others.length, "{n} other attempt", "{n} other attempts"), from.length && plural(from.length, "{n} song used", "{n} songs used")].filter(Boolean).join(", ");
  return (
    <li data-flow={p.id}>
      <ProjectRow p={last} song={p} kin={kin} what={what} versions={n > 0} open={open} onOpen={() => { remember(k, open ? "0" : "1"); setOpen(!open); }} />
      {kin > 0 && <div className={cx("unfold", open && "open")} inert={!open}><div><ul className="roads">
        {n > 0 && <li><ProjectRow p={p} branch last={last === p} /><Roads of={p.id} last={last} /></li>}
        {others.map((o) => <li key={o.id}><ProjectRow p={o} note={t("Another attempt")} /><Roads of={o.id} last={last} /></li>)}
        {from.map((s) => <li key={s.id}><ProjectRow p={s} note={t("Song used")} /></li>)}
      </ul></div></div>}
    </li>
  );
}
/** Le linee scendono dal brano alle varianti, e da una variante alle sue. */
function Roads({ of, last }: { of: string; last: ProjectSummary }) {
  const own = useContext(Rows).kids.get(of);
  return own ? <ul className="roads">{own.map((k) => <li key={k.id}><ProjectRow p={k} branch last={k === last} /><Roads of={k.id} last={last} /></li>)}</ul> : null;
}

/** `song`: la riga di un brano. Porta il suo nome e apre `p`, la versione su cui si è lavorato per ultima; le altre stanno sotto. */
const ProjectRow = memo(function ProjectRow({ p, song = p, kin = 0, what, versions, note, open, onOpen, branch, last }: { p: ProjectSummary; song?: ProjectSummary; kin?: number; /** what is under it, in words */ what?: string; versions?: boolean; /** why it is under another one */ note?: string; open?: boolean; onOpen?: () => void; branch?: boolean; last?: boolean }) {
  const actions = (at: { x: number; y: number } | HTMLElement) => openMenu(at, p.name, [
    { label: t("Create a variant"), icon: GitBranchPlus, run: () => void api.fork(p.id, {}).then((v) => openProject(v.id), oops) },
    { label: t("Remix with…"), icon: Blend, run: () => void openProject(p.id).then(() => opened(p.id)).then((ok) => { if (ok) focusChat(t("Remix this song with ")); }) },
    { label: t("Duplicate"), icon: Copy, run: () => void api.duplicate(p.id).then(refreshProjects, oops) },
    // Un brano con varianti si toglie una versione alla volta, dall'elenco sotto: qui non si saprebbe quale.
    ...(versions ? [] : [{ label: t("Delete"), icon: Trash2, run: () => removeProject(p) }]),
  ]);
  const arriving = useStore((s) => Object.values(s.jobs).some((j) => j.projectId === p.id && isImport(j.type) && (j.status === "running" || j.status === "queued")));
  const from = note ?? (p !== song ? t("Latest version: {name}", { name: p.name }) : branch ? [!p.parent && t("Original version"), last && t("Most recent")].filter(Boolean).join(", ") : p.parent && t("variant of {name}", { name: p.parent.song }));
  const meta = [from, p.trackCount ? plural(p.trackCount, "{n} track", "{n} tracks") : t(arriving ? "on the way" : "empty"), p.key && keyName(p.key), p.bpm && p.trackCount ? `${num(p.bpm, 0)} bpm` : "", !from && !branch && p.source.artist].filter(Boolean).join(" · ");
  return (
    <div className="prow" onContextMenu={(e) => { e.preventDefault(); actions({ x: e.clientX, y: e.clientY }); }}>
      <a href={`#/p/${p.id}`} className="pmain">
        <span className="ptext"><b className="cut" title={song.name.length > 34 ? song.name : undefined}>{song.name}</b><small className="cut" title={from ? meta : undefined}>{meta}</small></span>
        <Overview data={p.overview} />
        <span className="pwhen num"><span>{p.duration ? clock(p.duration) : "–"}</span><small>{ago(p.updated)}</small></span>
      </a>
      {kin > 0 && <button type="button" className="branches num" aria-expanded={open} aria-label={t(open ? "Hide what is under {name}: {what}" : "Show what is under {name}: {what}", { name: song.name, what: what ?? "" })} data-tip={what} onClick={onOpen}><Icon icon={GitBranch} size={16} />{kin}</button>}
      <IconButton small quiet icon={MoreHorizontal} label={t("Actions for {name}", { name: p.name })} menu onClick={(e) => actions(e.currentTarget)} />
    </div>
  );
});

function Overview({ data }: { data: number[] }) {
  const w = 600, h = 48, n = data.length, step = w / Math.max(1, n);
  let d = "";
  for (let i = 0; i < n; i++) { const v = Math.max(0.6, (data[i] as number) * (h / 2 - 1)); d += `M${(i * step + step / 2).toFixed(1)} ${(h / 2 - v).toFixed(1)}v${(v * 2).toFixed(1)}`; }
  return <svg className="over" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden>{n ? <path d={d} vectorEffect="non-scaling-stroke" /> : <path className="flat" d={`M0 ${h / 2}H${w}`} vectorEffect="non-scaling-stroke" />}</svg>; // it
}
