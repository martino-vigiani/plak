import { useRef, useState } from "react";
import { t } from "../i18n.ts";
import { num, signed } from "../model/format.ts";
import type { Effect } from "../types.ts";
import { openMenu } from "../ui/ui.tsx";
import { EQ_DEFAULTS, EQ_PRESETS } from "./effects.ts";
import { useEffectControl } from "./rack.ts";

const W = 288, H = 136, MAX = 15, LO = 30, HI = 18000, SR = 48000;
const fx = (f: number) => (Math.log(f / LO) / Math.log(HI / LO)) * W;
const xf = (x: number) => LO * (HI / LO) ** Math.max(0, Math.min(1, x / W));
const gy = (g: number) => H / 2 - (g / MAX) * (H / 2 - 12);

type Band = "low" | "mid" | "high";
const BANDS: { k: Band; name: string; tech: string; min: number; max: number }[] = [
  { k: "low", name: t("Lows"), tech: t("weight"), min: 40, max: 600 }, { k: "mid", name: t("Mids"), tech: t("body"), min: 150, max: 8000 }, { k: "high", name: t("Highs"), tech: t("air"), min: 2000, max: 16000 },
];

/** Risposta in dB dei tre filtri (le formule RBJ, le stesse del motore). */
function response(p: Record<string, number>, f: number): number {
  const w = (2 * Math.PI * f) / SR, c1 = Math.cos(w), c2 = Math.cos(2 * w), s1 = Math.sin(w), s2 = Math.sin(2 * w);
  const mag = (b: number[], a: number[]) => {
    const [b0, b1, b2] = b as [number, number, number], [a0, a1, a2] = a as [number, number, number];
    const n = (b0 + b1 * c1 + b2 * c2) ** 2 + (b1 * s1 + b2 * s2) ** 2, d = (a0 + a1 * c1 + a2 * c2) ** 2 + (a1 * s1 + a2 * s2) ** 2;
    return 10 * Math.log10(n / d);
  };
  let sum = 0;
  for (const [g, f0, side] of [[p.lowGain, p.lowFreq, 1], [p.highGain, p.highFreq, -1]] as [number, number, number][]) {
    if (Math.abs(g) < 0.01) continue;
    const A = 10 ** (g / 40), w0 = (2 * Math.PI * f0) / SR, c = Math.cos(w0) * side, al = Math.sin(w0) / Math.SQRT2, q = 2 * Math.sqrt(A) * al;
    sum += mag([A * (A + 1 - (A - 1) * c + q), side * 2 * A * (A - 1 - (A + 1) * c), A * (A + 1 - (A - 1) * c - q)], [A + 1 + (A - 1) * c + q, side * -2 * (A - 1 + (A + 1) * c), A + 1 + (A - 1) * c - q]);
  }
  const g = p.midGain as number;
  if (Math.abs(g) >= 0.01) {
    const A = 10 ** (g / 40), w0 = (2 * Math.PI * (p.midFreq as number)) / SR, al = Math.sin(w0) / (2 * (p.midQ as number)), c = Math.cos(w0);
    sum += mag([1 + al * A, -2 * c, 1 - al * A], [1 + al / A, -2 * c, 1 - al / A]);
  }
  return sum;
}

/** «Tono»: tre punti da trascinare. Su e giù la quantità, a destra e a sinistra dove agiscono. */
export function Eq({ target, effect, list, nth }: { target: string; effect: Effect | undefined; list: Effect[]; /** dal secondo in poi: Claude può metterne più d'uno */ nth?: number }) {
  const ctl = useEffectControl(target, "eq", effect, list, t("Tone"));
  const [local, setLocal] = useState<Record<string, number> | null>(null);
  const svg = useRef<SVGSVGElement>(null), now = useRef(ctl);
  now.current = ctl;
  const saved = { ...EQ_DEFAULTS, ...effect?.params } as Record<string, number>;
  const p = local ?? saved, off = effect ? !effect.enabled : false;

  let d = "";
  for (let i = 0; i <= 96; i++) { const x = (i / 96) * W; d += `${i ? "L" : "M"}${x.toFixed(1)} ${gy(Math.max(-MAX - 3, Math.min(MAX + 3, response(p, xf(x))))).toFixed(1)}`; }
  const press = (e: React.PointerEvent, b: (typeof BANDS)[number]) => {
    if (e.button !== 0) return;
    e.preventDefault();
    flush();
    const el = e.currentTarget as SVGGElement, r = (svg.current as SVGSVGElement).getBoundingClientRect(), k = W / r.width;
    el.focus({ preventScroll: true });
    el.setPointerCapture(e.pointerId);
    const x0 = e.clientX, y0 = e.clientY, f0 = p[`${b.k}Freq`] as number, g0 = p[`${b.k}Gain`] as number;
    let next = p, moved = false;
    // Bassi e alti stanno disegnati a tre quarti della loro quantità, vicino alla curva: qui il conto torna, e il punto resta sotto al dito.
    const span = (H / 2 - 12) * (b.k === "mid" ? 1 : 0.75);
    const move = (m: PointerEvent) => {
      moved = true;
      let g = g0 - ((m.clientY - y0) * k * MAX) / span;
      if (Math.abs(g) < 0.5) g = 0;
      const f = Math.max(b.min, Math.min(b.max, xf(fx(f0) + (m.clientX - x0) * k)));
      next = { ...next, [`${b.k}Gain`]: Math.round(Math.max(-MAX, Math.min(MAX, g)) * 10) / 10, [`${b.k}Freq`]: Math.round(f) };
      setLocal(next);
      now.current.live({ [`${b.k}Gain`]: next[`${b.k}Gain`] as number, [`${b.k}Freq`]: next[`${b.k}Freq`] as number });
    };
    const up = () => {
      el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up);
      if (moved) now.current.save(next);
      setLocal(null);
    };
    el.addEventListener("pointermove", move); el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
  };
  // Da tastiera ogni passo si sente, e si salva una volta sola quando ci si ferma.
  const typed = useRef<{ next: Record<string, number>; timer: number } | null>(null);
  const flush = () => { const t = typed.current; if (!t) return; clearTimeout(t.timer); typed.current = null; now.current.save(t.next); setLocal(null); };
  const keys = (e: React.KeyboardEvent, b: (typeof BANDS)[number]) => {
    const p = typed.current?.next ?? saved, g = p[`${b.k}Gain`] as number, f = p[`${b.k}Freq`] as number;
    const to = { ArrowUp: { [`${b.k}Gain`]: Math.min(MAX, g + 0.5) }, ArrowDown: { [`${b.k}Gain`]: Math.max(-MAX, g - 0.5) }, ArrowLeft: { [`${b.k}Freq`]: Math.max(b.min, Math.round(f / 1.12)) }, ArrowRight: { [`${b.k}Freq`]: Math.min(b.max, Math.round(f * 1.12)) }, Home: { [`${b.k}Gain`]: 0 } }[e.key];
    if (!to) return;
    e.preventDefault(); e.stopPropagation();
    if (typed.current) clearTimeout(typed.current.timer);
    typed.current = { next: { ...p, ...to }, timer: window.setTimeout(flush, 500) };
    setLocal(typed.current.next); ctl.live(to);
  };
  const area = `${d}L${W} ${H / 2}L0 ${H / 2}Z`;
  return (
    <div className={off ? "eq off" : "eq"}>
      <div className="lab"><b>{nth ? t("Tone {n}", { n: nth }) : t("Tone")}</b>
        <button type="button" className="mini" aria-haspopup="menu" onClick={(e) => openMenu(e.currentTarget, t("Tone"), [{ title: t("Starting points") }, ...EQ_PRESETS.map(([label, v]) => ({ label, run: () => ctl.save({ ...EQ_DEFAULTS, ...v }) })), ...(effect ? ["-" as const, { label: t(effect.enabled ? "Turn off" : "Turn on"), run: ctl.toggle }, { label: t("Remove"), run: () => ctl.remove(t("{name}: removed", { name: t("Tone") })) }] : [])])}>{t("Preset")}</button></div>
      <svg ref={svg} className={local ? "held" : undefined} viewBox={`0 0 ${W} ${H}`} role="group" aria-label={t("Tone: lows, mids, highs")}>
        <line x1="0" x2={W} y1={H / 2} y2={H / 2} className="zero" />
        {[100, 1000, 10000].map((f) => <line key={f} x1={fx(f)} x2={fx(f)} y1="0" y2={H} className="tick" />)}
        <path d={area} style={{ d: `path("${area}")` } as React.CSSProperties} className="area" />
        <path d={d} style={{ d: `path("${d}")` } as React.CSSProperties} className="curve" />
        {BANDS.map((b) => {
          const g = p[`${b.k}Gain`] as number, f = p[`${b.k}Freq`] as number, y = b.k === "mid" ? gy(g) : gy(Math.max(-MAX, Math.min(MAX, response(p, f) * 0.5 + g * 0.5)));
          return (
            <g key={b.k} className="knob" tabIndex={0} role="slider" aria-label={`${b.name} (${b.tech})`} aria-valuemin={-MAX} aria-valuemax={MAX} aria-valuenow={g} aria-valuetext={t("{db} dB at {hz} hertz", { db: signed(g), hz: num(f, 0) })}
              style={{ transform: `translate(${fx(f).toFixed(1)}px, ${y.toFixed(1)}px)` }} onPointerDown={(e) => press(e, b)} onKeyDown={(e) => keys(e, b)} onBlur={flush} onDoubleClick={() => ctl.save({ ...p, [`${b.k}Gain`]: 0 })}>
              <circle r="16" className="hit" /><circle r="7" className="dot" />
            </g>
          );
        })}
      </svg>
      <div className="bands num">{BANDS.map((b) => <span key={b.k}>{b.name}<small>{signed(p[`${b.k}Gain`] as number)}</small></span>)}</div>
    </div>
  );
}
