import { Check, CircleAlert } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { plural, t } from "../i18n.ts";
import { active, home, LOOKS } from "../model/work.ts";
import { clock } from "../model/format.ts";
import { set, useStore } from "../state/store.ts";
import { near, usePlaces } from "../state/places.ts";
import { openProject } from "../state/sync.ts";
import { Popover } from "./Popover.tsx";
import { cx, Icon } from "./ui.tsx";

interface Row { id: string; name: string; text: string; state: "run" | "done" | "error" | "open"; claude: boolean; progress: number | null; to: string | null }

/** Gli altri progetti a portata: chi lavora, chi ha finito, e quelli lasciati aperti. */
export function Activity() {
  const work = useStore((s) => s.work), jobs = useStore((s) => s.jobs), here = useStore((s) => s.projectId), projects = useStore((s) => s.projects), busy = useStore((s) => s.chatBusy), places = usePlaces();
  const [open, setOpen] = useState(false), ref = useRef<HTMLButtonElement>(null);
  const rows = useMemo(() => {
    const name = (id: string | null) => projects?.find((p) => p.id === id)?.name ?? t("A project");
    const out = new Map<string, Row>();
    for (const [id, w] of Object.entries(work)) if (id !== here) out.set(id, { id, name: name(id), text: w.text, state: w.state, claude: w.claude, progress: null, to: w.to ?? id });
    for (const j of Object.values(jobs)) {
      const id = home(j), look = LOOKS[j.type];
      if (!look || !active(j) || (id === here && here !== null) || (id === null && here === null)) continue;
      if (busy && !out.has(id ?? j.id)) continue;       // lo ha messo in moto Claude da qui: si vede già qui
      const row = out.get(id ?? j.id), progress = j.status === "queued" ? null : j.progress;
      if (row?.state === "run") out.set(id ?? j.id, { ...row, text: look.title, progress });
      else out.set(id ?? j.id, { id: id ?? j.id, name: id ? name(id) : look.title, text: id ? look.title : j.message, state: "run", claude: false, progress, to: id });
    }
    const left = Object.entries(places).filter(([id]) => id !== here && !out.has(id) && projects?.some((p) => p.id === id)).sort((a, b) => b[1].at - a[1].at);
    for (const [id, p] of left) out.set(id, { id, name: name(id), text: p.text.trim() ? t("With an unfinished message") : p.pos > 0.5 ? t(p.playing ? "Playing at {time}" : "Stopped at {time}", { time: clock(p.pos) }) : t("Open##state"), state: "open", claude: false, progress: null, to: id });
    const order = { run: 0, error: 1, done: 1, open: 2 };
    return [...out.values()].sort((a, b) => order[a.state] - order[b.state]);
  }, [work, jobs, here, projects, busy, places]);
  const running = rows.filter((r) => r.state === "run").length, claude = rows.some((r) => r.state === "run" && r.claude), over = rows.filter((r) => r.state === "done" || r.state === "error").length;
  // Chiuso l'elenco, ciò che è finito è stato visto: resta lì come gli altri.
  const close = () => { setOpen(false); for (const r of rows) if (r.state === "done" && r.to) near(r.to); set((s) => ({ work: Object.fromEntries(Object.entries(s.work).filter(([, w]) => w.state === "run")) })); };
  if (!rows.length && !open) return null;
  const label = [running && t("{n} working", { n: running }), over && plural(over, "{n} finished", "{n} finished##many")].filter(Boolean).join(", ") || t(rows.length > 1 ? "{n} open##many" : "{n} open", { n: rows.length });
  return (
    <>
      <button ref={ref} type="button" className={cx("abroad num", running > 0 && "on", claude && "ai")} aria-haspopup="dialog" aria-expanded={open} aria-label={t("Other projects: {list}", { list: label })} data-tip={t("Other projects: {list}", { list: label })} onClick={() => (open ? close() : setOpen(true))}>
        {running ? <i className="pulse" aria-hidden /> : over ? <Icon icon={Check} size={14} /> : <i className="still" aria-hidden />}{running + over || rows.length}
      </button>
      <Popover anchor={ref} open={open} onClose={close} label={t("Other projects")} width={320}>
        <ul className="abroad-list">{rows.map((r) => (
          <li key={r.id}><button type="button" disabled={!r.to} onClick={() => { close(); if (r.to) void openProject(r.to); }}>
            <span className={cx("mark", r.state, r.claude && "ai")} aria-hidden>{r.state === "run" ? <i className="pulse" /> : r.state === "open" ? <i className="still" /> : <Icon icon={r.state === "error" ? CircleAlert : Check} size={14} />}</span>
            <b className="cut">{r.name}</b>{r.progress !== null && <span className="num pct">{Math.round(r.progress * 100)}%</span>}
            <small className="cut">{r.text}</small>
          </button></li>))}</ul>
      </Popover>
    </>
  );
}
