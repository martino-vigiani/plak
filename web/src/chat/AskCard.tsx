/** La domanda di Claude su un punto del brano: si riascolta il tratto e si risponde con un tocco o con 1, 2, 3. */
import { Play, Square } from "lucide-react";
import { useEffect, useRef } from "react";
import { t } from "../i18n.ts";
import type { Ask } from "../state/api.ts";
import { answer, hear, heardSoFar, useAsk } from "../state/ask.ts";
import { useLast } from "../ui/hooks.ts";
import { cx, Glyphs } from "../ui/ui.tsx";
import "../styles/marks.css";

export function AskCard() {
  const ask = useAsk((s) => s.ask), last = useLast(ask, !!ask);
  return <div className={cx("unfold asked", ask && "open")} inert={!ask}><div aria-live="polite">{last && <Card key={last.id} ask={last} />}</div></div>;
}

function Card({ ask }: { ask: Ask }) {
  const on = useAsk((s) => s.on), heard = useAsk((s) => s.heard), line = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!on) return;
    let raf = requestAnimationFrame(function step() {
      if (line.current) line.current.style.transform = `scaleX(${heardSoFar().toFixed(4)})`;
      raf = requestAnimationFrame(step);
    });
    return () => { cancelAnimationFrame(raf); if (line.current) line.current.style.transform = ""; };
  }, [on]);
  const spot = Math.max(0, Math.min(1, (ask.point - ask.start) / (ask.end - ask.start)));
  return (
    <div className="question" role="group" aria-label={t("Claude asks")}>
      <p>{ask.question}</p>
      <div className="stretch" aria-hidden><i ref={line} /><b style={{ left: `${spot * 100}%` }} /></div>
      <div className="acts">
        <button type="button" className="btn line hear" onClick={hear}>
          <Glyphs on={on} a={<Play size={14} fill="currentColor" strokeWidth={0} aria-hidden />} b={<Square size={12} fill="currentColor" strokeWidth={0} aria-hidden />} />{on ? t("Stop") : heard ? t("Listen again") : t("Listen")}</button>
        {ask.options.map((o, i) => <button key={i} type="button" className="btn line" aria-keyshortcuts={String(i + 1)} onClick={() => void answer(i)}><span className="cut" title={o.length > 40 ? o : undefined}>{o}</span><kbd aria-hidden>{i + 1}</kbd></button>)}
      </div>
    </div>
  );
}
