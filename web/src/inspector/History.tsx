import { CornerDownRight, GitBranch, GitBranchPlus, MoreHorizontal, Trash2, Undo2 } from "lucide-react";
import { useFlow } from "../ui/motion.ts";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { plural, t } from "../i18n.ts";
import { ago } from "../model/format.ts";
import { layTree, type Line, type Row } from "../model/tree.ts";
import { api, type Road } from "../state/api.ts";
import { removeProject } from "../state/actions.ts";
import { useStore } from "../state/store.ts";
import { backTo, doomed, fork, openProject } from "../state/sync.ts";
import type { Project } from "../types.ts";
import { cx, IconButton, openMenu, type MenuEntry, Seg } from "../ui/ui.tsx";
import { Side } from "./SidePanel.tsx";

const WHO: Record<string, string> = { claude: "Claude", sistema: "Plak", utente: "" };
const HIGH = 46;

/** Lo storico è un albero che scende: ogni riga una modifica, ogni linea una strada. */
export function HistoryPanel({ project }: { project: Project }) {
  const [roads, setRoads] = useState<Road[] | null>(null), [bad, setBad] = useState(false), [all, setAll] = useState(false);
  const projects = useStore((s) => s.projects);
  useEffect(() => {
    let on = true;
    api.tree(project.id).then((l) => { if (on) { setRoads(l.filter((r) => !doomed.has(r.id))); setBad(false); } }).catch(() => on && setBad(true));
    return () => { on = false; };
  }, [project.id, project.revision, projects]);
  const tree = useMemo(() => roads && layTree(roads, project.id, (id) => all || id === project.id), [roads, project.id, all]);
  const list = useRef<HTMLOListElement>(null), here = roads?.find((r) => r.id === project.id), now = here?.steps.filter((s) => !s.undone).length ?? 0;
  // Il presente sta in fondo: si parte da lì.
  const loaded = !!tree;
  useLayoutEffect(() => { list.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "center" }); }, [loaded, project.id]);
  // Annullando più volte di fila «sei qui» resta in vista. Chi sta guardando altrove non viene spostato.
  useLayoutEffect(() => {
    const li = list.current?.querySelector("[aria-current]"), side = list.current?.closest(".side");
    if (!li || !side) return;
    const r = li.getBoundingClientRect(), b = side.getBoundingClientRect();
    if (r.bottom > b.top - HIGH && r.top < b.bottom + HIGH) li.scrollIntoView({ block: "nearest" });
  }, [now]);
  useFlow(list, tree?.rows.map((r) => r.key).join() ?? "");
  // Le linee si disegnano quando l'albero cresce, non quando il pannello si apre.
  const [drawn, setDrawn] = useState(false);
  useEffect(() => { if (!loaded) return; const t = setTimeout(() => setDrawn(true), 400); return () => clearTimeout(t); }, [loaded]);
  const others = (roads?.length ?? 1) > 1;

  const go = (r: Row) => { if (r.road.id !== project.id) void openProject(r.road.id); else if (r.at !== now) void backTo(now - r.at); };
  const menu = (at: { x: number; y: number } | HTMLElement, r: Row) => {
    const mine = r.road.id === project.id, revision = r.step?.revision ?? 0, items: MenuEntry[] = [];
    if (mine && r.at !== now) items.push({ label: t("Go back here"), icon: Undo2, run: () => go(r) });
    if (!mine) items.push({ label: t("Open “{name}”", { name: r.road.name.length > 28 ? `${r.road.name.slice(0, 27)}…` : r.road.name }), icon: CornerDownRight, run: () => go(r) });
    items.push({ label: t(r.step || r.road.steps.length ? "Variant from here" : "Create a variant"), icon: GitBranchPlus, run: () => void fork({ revision }, r.road.id) });
    if (mine && r.step && r.at <= now + 1) items.push({ label: t(r.at >= now ? "Move to a variant" : "Move from here to a variant"), hint: r.at < now ? plural(now - r.at, "This one and the next one", "This one and the next {n}") : undefined, icon: GitBranch, run: () => void fork({ revision, move: true }) });
    const gone = !r.step && r.road.parent ? projects?.find((p) => p.id === r.road.id) : undefined;
    if (gone) items.push("-", { label: t("Delete the variant"), icon: Trash2, run: () => { if (mine) void openProject(r.road.parent && roads?.some((x) => x.id === r.road.parent?.id) ? r.road.parent.id : null); removeProject(gone); } });
    openMenu(at, r.step?.label ?? r.road.name, items);
  };

  const gap = Math.min(16, 96 / Math.max(1, tree?.cols ?? 1));
  return (
    <Side label={t("History and variants")} title={<h2>{t("History")}</h2>}>
      {bad && <p>{t("The history didn’t load. It will retry at the next change.")}</p>}
      {others && <Seg className="two" role="group" aria-label={t("What to show")}>
        <button type="button" aria-pressed={!all} onClick={() => setAll(false)}>{t("This path")}</button>
        <button type="button" aria-pressed={all} onClick={() => setAll(true)}>{t("Whole tree")}</button>
      </Seg>}
      {tree && here?.steps.length === 0 && !others && <p className="dim">{t("Every change will show up here: you can go back, or start a variant and try another path.")}</p>}
      {tree && <ol className={cx("tree", drawn && "alive")} ref={list} style={{ "--gutter": `${20 + (tree.cols - 1) * gap}px` } as React.CSSProperties}>
        <Lines rows={tree.rows} lines={tree.lines} gap={gap} cols={tree.cols} current={project.id} />
        {tree.rows.map((r) => {
          const mine = r.road.id === project.id, at = mine && r.at === now;
          return (
            <li key={r.key} data-flow={r.key} className={cx(!r.step && "road", !mine && "other", r.step?.undone && "undone")} onContextMenu={(e) => { e.preventDefault(); menu({ x: e.clientX, y: e.clientY }, r); }}>
              <button type="button" aria-current={at ? "step" : undefined} onClick={() => go(r)}>
                <span className="what cut" title={(r.step?.label ?? r.road.name).length > 28 ? r.step?.label ?? r.road.name : undefined}>{r.step ? r.step.label || t("Edit##history") : r.road.name}</span>
                <small className="cut">{about(r, at, mine)}</small>
              </button>
              <IconButton small quiet icon={MoreHorizontal} label={t("Actions for {name}", { name: r.step?.label || r.road.name })} menu onClick={(e) => menu(e.currentTarget, r)} />
            </li>
          );
        })}
      </ol>}
    </Side>
  );
}

function about(r: Row, here: boolean, mine: boolean): string {
  const n = r.road.steps.filter((s) => !s.undone).length;
  if (r.step) return [here ? t("you are here") : "", r.step.undone ? t("undone") : "", WHO[r.step.author] ?? r.step.author, ago(r.step.time)].filter(Boolean).join(" · ");
  return [here ? t("you are here") : "", t(r.road.parent ? "variant" : mine ? "the start" : "main path"), !mine && n ? plural(n, "{n} change", "{n} changes") : "", r.road.parent ? ago(r.road.parent.time) : ""].filter(Boolean).join(" · ");
}

function Lines({ rows, lines, gap, cols, current }: { rows: Row[]; lines: Line[]; gap: number; cols: number; current: string }) {
  const x = (c: number) => 10 + c * gap, y = (r: number) => r * HIGH + HIGH / 2;
  const last = (l: Line) => rows.findLastIndex((r) => r.road.id === l.road && !r.step?.undone);
  // La strada in cui si è passa sopra alle altre.
  const sorted = [...lines].sort((a, b) => Number(a.road === current) - Number(b.road === current));
  return (
    <svg className="lines" width={x(cols - 1) + 10} height={rows.length * HIGH} aria-hidden>
      {sorted.map((l) => {
        const X = x(l.col), end = Math.max(l.from, last(l));
        const d = l.off ? `M${x(l.off.col)} ${y(l.off.row)}C${x(l.off.col)} ${y(l.off.row) + HIGH * 0.55} ${X} ${y(l.off.row) + HIGH * 0.35} ${X} ${y(l.off.row) + HIGH * 0.9}V${y(end)}` : `M${X} ${y(l.from)}V${y(end)}`;
        return <g key={l.road} className={l.road === current ? "mine" : undefined}><path d={d} pathLength={1} style={{ d: `path("${d}")` } as React.CSSProperties} />{end < l.to && <path className="ghost" d={`M${X} ${y(end)}V${y(l.to)}`} />}</g>;
      })}
      {rows.map((r, i) => <circle key={r.key} className={cx(r.road.id === current && "mine", !r.step && "start", r.step?.undone && "ghost")} style={{ cx: x(r.col), cy: y(i) }} r={r.step ? 3.5 : 4.5} />)}
    </svg>
  );
}
