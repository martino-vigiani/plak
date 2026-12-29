import { Check } from "lucide-react";
import { useRef } from "react";
import { STEMS, Line } from "../home/Line.tsx";
import { t } from "../i18n.ts";
import { active, home, LOOKS, QUIET, type Look } from "../model/work.ts";
import { useStore } from "../state/store.ts";
import { Icon } from "../ui/ui.tsx";

const RECENT = 20 * 60;       // secondi: ricaricando la pagina si ritrova ciò che Claude ha già finito

export function Working() {
  const jobs = useStore((s) => s.jobs), projects = useStore((s) => s.projects), busy = useStore((s) => s.chatBusy), here = useStore((s) => s.projectId);
  const status = useStore((s) => {
    const last = s.chat.at(-1), step = last?.role === "claude" ? last.parts.findLast((p) => p.kind === "step" && p.step.state === "run") : undefined;
    return step?.kind === "step" ? step.step.label : "";
  });
  const began = useRef(Date.now() / 1000 - (busy ? RECENT : 0));
  // Solo ciò che nasce da questa conversazione: i lavori degli altri progetti hanno il loro segno in alto. Il finito è una riga, chi suona è ciò che sta andando.
  const list = Object.values(jobs).filter((j) => j.type !== "export" && !QUIET.has(j.type) && (home(j) === here || (!!j.chat && j.chat === here)) && (active(j) || (j.status === "done" && j.created > began.current))).sort((a, b) => a.created - b.created).slice(-5);
  const head = status || (list.some(active) ? t("Working") : t("Thinking"));
  return (
    <div className="doing" aria-live="polite">
      <h2><span key={head}>{head}…</span></h2>
      {list.length > 0 && <ul>{list.map((j) => {
        const look: Look = LOOKS[j.type] ?? { title: t("Working"), done: t("Ready"), voices: ["#0A0A0A"], from: 0 }, percent = Math.round(j.progress * 100);
        const song = j.type.startsWith("import.") || j.type === "remix" ? projects?.find((p) => p.id === (j.projectId ?? j.result?.projectId))?.name : undefined;
        if (j.status === "done") return <li key={j.id} className="done"><Icon icon={Check} size={16} /><span className="cut">{look.done}{song && `, ${song}`}</span></li>;
        return (
          <li key={j.id} role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} aria-label={song ?? look.title}>
            <b className="cut">{song ?? look.title}</b><span className="num">{j.status === "queued" ? "" : `${percent}%`}</span>
            <Line seed={j.id} open progress={j.progress} voices={look.voices ?? STEMS} from={look.from} />
            <small>{j.status === "queued" ? t("Waiting its turn") : j.message || t("Starting##job")}</small>
          </li>
        );
      })}</ul>}
    </div>
  );
}
