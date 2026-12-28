import { useCallback, useEffect, useRef, useState } from "react";
import { language, locale, mark, t } from "../i18n.ts";
import { num } from "../model/format.ts";
import { api, type Quota as Read } from "../state/api.ts";
import { useStore } from "../state/store.ts";
import { Popover } from "../ui/Popover.tsx";
import { cx } from "../ui/ui.tsx";

const NAMES = { five_hour: mark("5 hours"), seven_day: mark("Week") } as const;
const hour = new Intl.DateTimeFormat(locale, { hour: language === "it" ? "2-digit" : "numeric", minute: "2-digit" }), day = new Intl.DateTimeFormat(locale, { weekday: "long" });
const percent = (v: number) => (v > 0 && v < 0.1 ? t("less than 0.1%") : `${num(v, v < 10 ? 1 : 0)}%`);
const left = (used: number) => Math.max(0, Math.round(100 - used));
/** «resta il 62%», «resta l'85%»: Italian has two articles, so there are two texts. */
const rests = (used: number) => { const n = left(used); return n === 0 ? t("used up") : t(n === 8 || n === 11 || (n > 79 && n < 90) ? "{n}% left##vowel" : "{n}% left", { n }); };
const R = 16.25, ROUND = 2 * Math.PI * R;

/**
 * Le quote di Claude in basso a destra. L'anello è quanto resta della settimana, il numero quanto resta delle 5 ore, che finiscono prima;
 * un conto senza le 5 ore ha la settimana in tutti e due. Il resto, con la parte di questo brano, sta nel riquadro.
 */
export function Quota() {
  const id = useStore((s) => s.projectId), at = useStore((s) => s.quotaAt), agent = useStore((s) => s.capabilities.agent !== false), online = useStore((s) => s.conn === "online");
  const [read, setRead] = useState<Read | null>(null), [turn, setTurn] = useState(0), [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null), close = useCallback(() => setOpen(false), []);
  useEffect(() => {
    if (!id || !agent || !online) return;
    let on = true;
    void api.quota(id).then((q) => { if (on) setRead(q); }).catch(() => {});
    return () => { on = false; };
  }, [id, at, agent, online, turn]);
  // Quando una finestra riparte il conto torna pieno da solo.
  const next = Math.min(...(read?.windows ?? []).map((w) => w.resetsAt ?? Infinity));
  useEffect(() => {
    if (!Number.isFinite(next)) return;
    const t = setTimeout(() => setTurn((n) => n + 1), Math.min(Math.max(1000, next * 1000 - Date.now() + 1000), 2 ** 31 - 1));
    return () => clearTimeout(t);
  }, [next, turn]);
  if (!agent || !read?.windows.length) return null;
  const windows = read.windows, first = windows[0] as (typeof windows)[number], week = windows.at(-1) as typeof first, rest = left(week.used);
  const says = windows.map((w) => `${t(NAMES[w.id])}: ${rests(w.used)}`).join(" · ");
  return (
    <div className="quotas">
      <button ref={ref} type="button" className={cx("quota", Math.min(left(first.used), rest) <= 10 && "low")} aria-label={t("Claude limits. {list}", { list: says })} aria-haspopup="dialog" aria-expanded={open} data-tip={open ? undefined : says} onClick={() => setOpen((o) => !o)}>
        <svg viewBox="0 0 36 36" aria-hidden><circle cx="18" cy="18" r={R} />{rest > 0 && <circle cx="18" cy="18" r={R} strokeDasharray={`${(ROUND * rest) / 100} ${ROUND}`} />}</svg>
        {left(first.used)}
      </button>
      <Popover anchor={ref} open={open} onClose={close} label={t("Claude limits")} width={280}>
        <div className="quota-more">
          {windows.map((w) => (
            <div key={w.id}>
              <b>{t(NAMES[w.id])}</b><b>{rests(w.used)}</b>
              <i aria-hidden style={{ "--used": Math.min(100, w.used), "--here": Math.min(w.used, w.here), "--least": w.here > 0 ? "2px" : 0 } as React.CSSProperties} />
              <span>{t("{percent} in this project", { percent: percent(w.here) })}</span>
              <span>{w.resetsAt ? t(w.id === "five_hour" ? "resets at {time}" : "resets {day} at {time}", { day: day.format(w.resetsAt * 1000), time: hour.format(w.resetsAt * 1000) }) : ""}</span>
            </div>
          ))}
        </div>
      </Popover>
    </div>
  );
}
