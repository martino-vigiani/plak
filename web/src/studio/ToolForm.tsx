import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { player } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { clock, num } from "../model/format.ts";
import { run } from "../state/actions.ts";
import { api, type Param, type Tool } from "../state/api.ts";
import { get, oops, useStore } from "../state/store.ts";
import { openProject } from "../state/sync.ts";
import type { Project } from "../types.ts";
import { Seg, Slider } from "../ui/ui.tsx";

type Values = Record<string, Param["valore"]>; // it
interface Choice { value: string; name: string; group?: string }

/** Two moments that open and close the same stretch: one control for both. */
const PAIRS = [["start", "end"], ["da", "a"]] as const; // it
const pairOf = (tool: Tool) => PAIRS.find((names) => names.every((n) => tool.parametri[n]?.kind === "moment"));

/** A tool used by hand: its parameters as things of the song, then what it says. */
export function ToolForm({ tool, ask, leave }: { tool: Tool; ask: () => void; leave: () => void }) {
  const project = useStore((s) => s.project), projects = useStore((s) => s.projects);
  const places = useMemo(() => (project ? around(project) : null), [project?.id]);
  const pair = pairOf(tool);
  const [values, setValues] = useState<Values>(() => (project && places ? starting(tool, project, places, pair) : {}));
  const [id, setId] = useState<string | null>(() => Object.values(get().jobs).find((j) => mine(j.params, tool) && j.projectId === get().projectId && (j.status === "running" || j.status === "queued"))?.id ?? null);
  const [undone, setUndone] = useState(false);
  const job = useStore((s) => (id ? s.jobs[id] : undefined)), busy = job?.status === "running" || job?.status === "queued";
  const foot = useRef<HTMLDivElement>(null);
  useEffect(() => { if (job) foot.current?.scrollIntoView({ block: "nearest" }); }, [job?.status, undone]);
  if (!project || !places) return null;
  const put = (more: Values) => setValues((v) => ({ ...v, ...more }));
  const go = async () => { setUndone(false); setId(await run("attrezzo", { nome: tool.nome, parametri: values, person: true })); }; // it
  const result = job?.status === "done" ? (job.result as unknown as Result) : null, steps = result?.revisions ?? [];
  const back = () => void api.retract(project.id, steps, t("Undid {name}", { name: tool.nome })).then(() => setUndone(true), oops);

  const field = ([name, p]: [string, Param]): ReactNode => {
    if (pair?.[1] === name) return null;
    const v = values[name], label = pair?.[0] === name ? { text: t("Which part"), more: "" } : words(name, p), key = `${tool.nome}-${name}`;
    const row = (control: ReactNode) => <label key={name} className="entry"><span>{label.text}{label.more && <small>{label.more}</small>}</span>{control}</label>;
    if (pair?.[0] === name) {
      const first = opening(tool, pair), now = `${values[pair[0]]}|${values[pair[1]]}`;
      return row(<Pick value={now} options={[...places.stretches.map((s) => ({ ...s, value: s.value.replace("-", "|") })), first]} set={(x) => { const [a, b] = x.split("|"); put({ [pair[0]]: a, [pair[1]]: b }); }} />);
    }
    if (p.kind === "stretch") return row(<Pick value={String(v)} options={[...places.stretches, { value: String(p.valore), name: p.valore ? spoken(String(p.valore)) : t("Whole song") }]} set={(x) => put({ [name]: x })} />);
    if (p.kind === "moment") return row(<Pick value={String(v)} options={[...places.moments, { value: String(p.valore), name: p.valore ? spoken(String(p.valore)) : t("None##moment") }]} set={(x) => put({ [name]: x })} />);
    if (p.kind === "track") return row(<Pick value={String(v)} options={[...(everyone(p) ? [{ value: String(p.valore), name: t("All tracks") }] : []), ...project.tracks.map((x) => ({ value: x.id, name: x.name }))]} set={(x) => put({ [name]: x })} />);
    if (p.kind === "tracks") {
      const on = String(v).split(",").filter(Boolean);
      return (
        <div key={name} className="entry tall" role="group" aria-label={label.text}><span>{label.text}{label.more && <small>{label.more}</small>}</span>
          <div className="chips">{project.tracks.map((x) => <button key={x.id} type="button" aria-pressed={on.includes(x.id)} onClick={() => put({ [name]: (on.includes(x.id) ? on.filter((i) => i !== x.id) : [...on, x.id]).join() })}>{x.name}</button>)}</div>
        </div>
      );
    }
    if (p.kind === "song") return row(<Pick value={String(v)} options={[{ value: "", name: t("Choose") }, ...(projects ?? []).filter((x) => x.id !== project.id && !x.parent).map((x) => ({ value: x.id, name: x.name }))]} set={(x) => put({ [name]: x })} />);
    if (p.choices) {
      const options = p.choices.map((c, i) => ({ value: String(c), name: p.names?.[i] ?? String(c) })), set = (x: string) => put({ [name]: p.choices?.find((c) => String(c) === x) ?? x });
      if (options.length > 4 || options.map((o) => o.name).join("").length > 24) return row(<Pick value={String(v)} options={options} set={set} />);
      return (
        <div key={name} className="entry" role="group" aria-label={label.text}><span>{label.text}{label.more && <small>{label.more}</small>}</span>
          <Seg>{options.map((o) => <label key={o.value}><input type="radio" name={key} checked={String(v) === o.value} onChange={() => set(o.value)} />{o.name}</label>)}</Seg>
        </div>
      );
    }
    if (typeof p.valore === "boolean") return <label key={name} className="entry switch"><span>{label.text}{label.more && <small>{label.more}</small>}</span><input type="checkbox" role="switch" checked={v === true} onChange={(e) => put({ [name]: e.target.checked })} /></label>;
    if (p.range && typeof p.valore === "number") {
      const [min, max] = p.range, step = Number.isInteger(p.valore) && !wide(p) ? 1 : max - min > 20 ? 1 : max - min > 5 ? 0.25 : max - min > 2 ? 0.1 : 0.01;
      const near = (x: number) => Math.min(max, Math.max(min, Number((Math.round(x / step) * step).toFixed(2)))), text = (x: number) => num(near(x), 2);
      return (
        <div key={name} className="entry"><span>{label.text}{label.more && <small>{label.more}</small>}</span>
          <div className="amount"><Slider id={key} label={label.text} value={Number(v)} min={min} max={max} reset={p.valore} text={text} onLive={(x) => put({ [name]: near(x) })} onCommit={(x) => put({ [name]: near(x) })} /><span className="num">{text(Number(v))}</span></div>
        </div>
      );
    }
    return row(<input className="field" type="text" inputMode={typeof p.valore === "number" ? "decimal" : undefined} value={Array.isArray(v) ? v.join(", ") : String(v ?? "")} spellCheck={false} autoComplete="off"
      onChange={(e) => put({ [name]: Array.isArray(p.valore) ? e.target.value.split(",").map((x) => x.trim()).filter(Boolean) : e.target.value })} />);
  };

  return (
    <form className="use" onSubmit={(e) => { e.preventDefault(); if (!busy) void go(); }}>
      <fieldset disabled={busy}>{Object.entries(tool.parametri).map(field)}</fieldset>
      {busy && job && (
        <div className="going">
          <p>{job.message || t("Starting##job")}</p>
          <div className="wire" role="progressbar" aria-valuenow={Math.round(job.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label={t("Progress")}><i style={{ transform: `scaleX(${job.progress})` }} /></div>
        </div>
      )}
      {job?.status === "error" && <p className="said" role="alert">{job.error}</p>}
      {result && (
        <div className="said" role="status">
          {(result.testo || t(steps.length ? "Done" : "Done: the song has not changed.")).split("\n").map((line, i) => <p key={i} className={/[·|\d]{6,}/.test(line) && line.includes("|") ? "marks" : /[▁-█]{3,}/.test(line) ? "marks flow" : undefined}>{line || "\u00a0"}</p>)}
          {undone && <p>{t("Undone: what it changed is gone.")}</p>}
        </div>
      )}
      <div className="acts" ref={foot}>
        {busy && job ? <button type="button" className="btn line" onClick={() => void api.cancelJob(job.id).catch(oops)}>{t("Cancel##job")}</button>
          : <button type="submit" className="btn main">{t(result ? "Run again" : "Run##tool")}</button>}
        {steps.length > 0 && !undone && <button type="button" className="btn line" onClick={back}>{t("Undo")}</button>}
        {result?.variants?.map((v) => <button key={v.id} type="button" className="btn line" onClick={() => { leave(); void openProject(v.id); }}>{t("Open “{name}”", { name: v.name })}</button>)}
        <button type="button" className="btn" onClick={ask}>{t("Ask Claude")}</button>
      </div>
    </form>
  );
}

interface Result { testo: string; revisions?: number[]; variants?: { id: string; name: string }[] }
const mine = (params: Record<string, unknown>, tool: Tool): boolean => params["nome"] === tool.nome && params["person"] === true; // it
const wide = (p: Param): boolean => !!p.range?.some((x) => !Number.isInteger(x));
/** A track left empty, or “all”, is every track. */
const everyone = (p: Param): boolean => p.valore === "" || p.valore === "all";

function Pick({ value, options, set }: { value: string; options: Choice[]; set: (v: string) => void }) {
  const groups = [...new Set(options.map((o) => o.group))];
  const item = (o: Choice) => <option key={o.value} value={o.value}>{o.name}</option>;
  return <select className="field" value={value} onChange={(e) => set(e.target.value)}>{groups.map((g) => { const some = options.filter((o) => o.group === g).map(item); return g ? <optgroup key={g} label={g}>{some}</optgroup> : some; })}</select>;
}

/** The label is what the tool says of the parameter; what is in brackets at the end goes below, smaller. */
function words(name: string, p: Param): { text: string; more: string } {
  const said = (p.label || p.spiega || name.replaceAll("_", " ")).trim(), [, head = said, tail = ""] = said.match(/^(.{3,}?)\s*\(([^()]+)\)$/) ?? [];
  const up = (s: string) => /^.\p{Lu}/u.test(s) ? s : s.charAt(0).toUpperCase() + s.slice(1);
  return { text: up(head), more: up(tail) };
}

/** “bar 5” in the user's language. */
const spoken = (v: string): string => { const n = v.match(/^bar (\d+)$/)?.[1]; return n ? t("bar {n}", { n }) : v; };
const opening = (tool: Tool, [a, b]: readonly [string, string]): Choice => {
  const x = String(tool.parametri[a]?.valore ?? ""), y = String(tool.parametri[b]?.valore ?? "");
  return { value: `${x}|${y}`, name: x || y ? `${spoken(x)} – ${spoken(y)}` : t("Whole song") };
};

/** What a person can point at in this song: what is selected first, then the loop, the playhead, sections and markers. */
function around(p: Project): { stretches: Choice[]; moments: Choice[]; selected: boolean } {
  const { selection, loop, clips } = get(), at = (s: number) => s.toFixed(3), ends = (a: number, b: number) => `${clock(a)}–${clock(b)}`;
  const picked = p.tracks.flatMap((x) => x.clips.filter((c) => clips.includes(c.id)));
  const area = selection ?? (picked.length ? { start: Math.min(...picked.map((c) => c.start)), end: Math.min(p.duration, Math.max(...picked.map((c) => c.start + c.duration))) } : null);
  const stretches: Choice[] = [], moments: Choice[] = [];
  const add = (a: number, b: number, name: string, group?: string) => { if (!stretches.some((s) => s.value === `${at(a)}-${at(b)}`)) stretches.push({ value: `${at(a)}-${at(b)}`, name, group }); };
  const point = (a: number, name: string, group?: string) => { if (!moments.some((m) => m.value === at(a))) moments.push({ value: at(a), name, group }); };
  if (area) { add(area.start, area.end, t("Selection, {time}", { time: ends(area.start, area.end) })); point(area.start, t("Start of the selection, {time}", { time: clock(area.start) })); }
  point(player.position, t("Playhead, {time}", { time: clock(player.position) }));
  if (loop) add(loop.start, loop.end, t("Loop, {time}", { time: ends(loop.start, loop.end) }));
  for (const s of p.sections) { add(s.start, s.end, `${s.label}, ${ends(s.start, s.end)}`, t("Sections")); point(s.start, `${s.label}, ${clock(s.start)}`, t("Sections")); }
  for (const m of p.markers) { if (m.end) add(m.start, m.end, `${m.text || t("Marker")}, ${ends(m.start, m.end)}`, t("Markers")); point(m.start, `${m.text || t("Marker")}, ${clock(m.start)}`, t("Markers")); }
  return { stretches, moments, selected: !!area };
}

function starting(tool: Tool, project: Project, places: ReturnType<typeof around>, pair: readonly [string, string] | undefined): Values {
  // “vocals” in a tool is a role: here it becomes the tracks this song has.
  const named = (w: string) => { const one = project.tracks.filter((x) => x.name.toLowerCase() === w), role = project.tracks.filter((x) => x.role === w); return one.length ? one : role.length ? role : project.tracks.filter((x) => w && x.name.toLowerCase().includes(w)); };
  const out: Values = {}, first = places.selected ? places.stretches[0]?.value : undefined, chosen = project.tracks.find((x) => x.id === get().track);
  for (const [name, p] of Object.entries(tool.parametri)) {
    const v = p.valore;
    if (p.kind === "stretch" && first) out[name] = first;
    else if (p.kind === "moment" && !pair?.includes(name)) out[name] = v || (places.moments[0]?.value ?? "");
    else if (p.kind === "track") {
      const same = named(String(v).toLowerCase())[0];
      out[name] = everyone(p) ? v : (chosen && (chosen.role === same?.role || !same) ? chosen : same ?? project.tracks[0])?.id ?? v;
    } else if (p.kind === "tracks") out[name] = String(v).split(",").flatMap((w) => named(w.trim().toLowerCase()).map((x) => x.id)).join();
    else out[name] = v;
  }
  if (pair && first) { const [a = "", b = ""] = first.split("-"); out[pair[0]] = a; out[pair[1]] = b; }
  return out;
}
