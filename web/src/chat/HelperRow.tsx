import { Check, ChevronRight, CircleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import { t } from "../i18n.ts";
import type { ChatStep } from "../state/store.ts";
import { cx, Icon } from "../ui/ui.tsx";

const mark = (state: ChatStep["state"]): ReactNode => (state === "run" ? <i className="pulse" /> : <Icon icon={state === "error" ? CircleAlert : Check} size={14} />);

/** A helper at work: who it is, what it was asked, and below what it is doing now. Finished, a click opens its steps and what it answered. */
export function HelperRow({ step, away, span, words, tell, onToggle }: { step: ChatStep; away: boolean; span: (s: number) => string; words: (s: ChatStep) => ReactNode; tell: (text: string) => ReactNode; onToggle: () => void }) {
  const [open, setOpen] = useState(false), inside = step.inside ?? [], now = inside.at(-1), live = step.state === "run", more = inside.length > 0 || !!step.said;
  return (
    <div className={cx("helper", away && "away", open && "open")} aria-hidden={away || undefined} inert={away}>
      <button type="button" className={cx("did", step.state)} aria-expanded={more ? open : undefined} disabled={!more} onClick={() => { onToggle(); setOpen(!open); }}>
        {mark(step.state)}<span className="cut"><b>{step.helper}</b> {step.label}</span>
        {step.state === "error" ? <small>{t("failed##step")}</small> : !!step.took && <small>{span(step.took)}</small>}
        {more && <Icon icon={ChevronRight} size={14} />}
      </button>
      {live && !open && <p className="did now" key={now?.id}><span className="cut">{now ? now.label : t("Thinking")}</span></p>}
      {open && <div className="inside">
        {inside.map((s) => <p key={s.id} className={cx("did", s.state)}>{mark(s.state)}{words(s)}</p>)}
        {step.said && <div className="words">{tell(step.said)}</div>}
      </div>}
    </div>
  );
}
