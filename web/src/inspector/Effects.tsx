import { ChevronDown, Plus, Power, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useFlow } from "../ui/motion.ts";
import { t } from "../i18n.ts";
import { useDraft, useStore } from "../state/store.ts";
import type { Effect } from "../types.ts";
import { cx, Icon, IconButton, openMenu, Seg, Slider, Unfold } from "../ui/ui.tsx";
import { EFFECTS, MAIN } from "./effects.ts";
import { Eq } from "./Eq.tsx";
import { useEffectControl, type Params } from "./rack.ts";

type Kind = keyof typeof EFFECTS;

export function Effects({ target, list }: { target: string; list: Effect[] }) {
  const eqs = list.filter((e) => e.type === "eq");
  const [fresh, setFresh] = useState<string | null>(null);
  const main = target === "master" ? (["compressor", "saturation"] as Kind[]) : MAIN;
  const seen = new Set<string>();
  const first = main.map((k) => { const e = list.find((x) => x.type === k); if (e) seen.add(e.id); return { k, e }; });
  const rest = list.filter((e) => e.type !== "eq" && !seen.has(e.id));
  const rows = useRef<HTMLDivElement>(null);
  useFlow(rows, rest.map((e) => e.id).join());
  return (
    <>
      <Eq target={target} effect={eqs[0]} list={list} />
      {eqs.slice(1).map((e, i) => <Eq key={e.id} target={target} effect={e} list={list} nth={i + 2} />)}
      <div className="fx" ref={rows}>
        {first.map(({ k, e }) => <EffectRow key={k} target={target} type={k} effect={e} list={list} />)}
        {rest.map((e) => <EffectRow key={e.id} flow={e.id} target={target} type={e.type as Kind} effect={e} list={list} extra open={fresh === e.type} />)}
      </div>
      <AddEffect target={target} list={list} except={main} onAdd={setFresh} />
    </>
  );
}

function AddEffect({ target, list, except, onAdd }: { target: string; list: Effect[]; except: Kind[]; onAdd: (t: string) => void }) {
  const [type, setType] = useState<Kind | null>(null);
  const tracks = useStore((s) => s.project?.tracks);
  const ctl = useEffectControl(target, type ?? "chorus", undefined, list, type ? EFFECTS[type].name : "");
  const go = useRef(ctl.save);
  go.current = ctl.save;
  useEffect(() => {
    if (!type) return;
    const kick = tracks?.find((x) => x.id !== target && (x.role === "kick" || x.role === "drums")) ?? tracks?.find((x) => x.id !== target);
    go.current({ ...EFFECTS[type].defaults, ...(type === "duck" && kick ? { source: kick.id } : {}) });
    onAdd(type);
    setType(null);
  }, [type, target, tracks, onAdd]);
  const free = (Object.keys(EFFECTS) as Kind[]).filter((k) => !except.includes(k) && !list.some((e) => e.type === k) && (k !== "duck" || (target !== "master" && (tracks?.length ?? 0) > 1)));
  if (!free.length) return null;
  return (
    <button type="button" className="btn line wide" aria-haspopup="menu" onClick={(e) => openMenu(e.currentTarget, t("Add an effect"), free.map((k) => ({ label: EFFECTS[k].name, hint: EFFECTS[k].hint, icon: EFFECTS[k].icon, run: () => setType(k) })))}>
      <Icon icon={Plus} size={16} />{t("Add an effect")}
    </button>
  );
}

function EffectRow({ target, type, effect, list, extra, flow, open: start }: { flow?: string; target: string; type: Kind; effect: Effect | undefined; list: Effect[]; extra?: boolean; open?: boolean }) {
  const def = EFFECTS[type];
  const ctl = useEffectControl(target, type, effect, list, def.name);
  const [open, setOpen] = useState(!!start);
  const p: Params = effect?.params ?? {}, off = !!effect && !effect.enabled;
  const v = effect ? def.amount.get(p) : 0, id = `${target}.${type}`;
  const text = (x: number) => (off && x === v ? t("off") : def.amount.text ? def.amount.text(x) : `${Math.round(x * 100)}%`);
  const tracks = useStore((s) => s.project?.tracks);
  return (
    <div className={cx("fxrow", !effect && "none", off && "off", open && "open")} data-flow={flow}>
      <div className="lab">
        <button type="button" className="fold" aria-expanded={open} onClick={() => setOpen(!open)}><b>{def.name}</b><Icon icon={ChevronDown} size={14} /><small>{def.tech !== def.name ? def.tech : ""}</small></button>
        {effect && open && <>
          <IconButton small quiet icon={Power} label={t(effect.enabled ? "Turn off" : "Turn on")} pressed={undefined} onClick={ctl.toggle} />
          <IconButton small quiet icon={Trash2} label={t("Remove {name}", { name: def.name })} onClick={() => ctl.remove(t("{name}: removed", { name: def.name }))} /></>}
        <Value id={id} v={v} text={text} />
      </div>
      <Slider id={id} label={def.amount.label ? `${def.name}: ${def.amount.label}` : def.name} value={v} min={0} max={1} reset={type === "width" ? 0.5 : undefined} centered={type === "width"} color="var(--c)" text={text}
        onLive={(x) => (x < 0.004 && !effect ? ctl.drop() : ctl.live(def.amount.set(x)))}
        onCommit={(x) => { if (x < 0.004 && effect && !extra) { ctl.remove(t("{name}: removed", { name: def.name })); return; } if (x >= 0.004 || effect) ctl.save(def.amount.set(x)); }} />
      <Unfold open={open}>
        <div className="more">
          <div className="presets">{def.presets.map(([name, v2]) => <button key={name} type="button" onClick={() => ctl.save({ ...def.defaults, ...p, ...v2 })}>{name}</button>)}</div>
          {type === "duck" && <label className="pick"><span>{t("When this plays")}</span><select className="field" value={String(p.source ?? "")} onChange={(e) => ctl.save({ source: e.target.value })}>{tracks?.filter((x) => x.id !== target).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
          {def.choice && <Seg role="group" aria-label={def.choice.label}>{def.choice.options.map(([k, n]) => <button key={k} type="button" aria-pressed={(p[def.choice?.key ?? ""] ?? def.defaults[def.choice?.key ?? ""]) === k} onClick={() => ctl.save({ ...(effect ? {} : def.defaults), [def.choice?.key ?? ""]: k })}>{n}</button>)}</Seg>}
          {def.params.map((q) => {
            const cur = Number(p[q.key] ?? def.defaults[q.key] ?? q.min), pid = `${id}.${q.key}`;
            const to = (x: number) => (q.log ? q.min * (q.max / q.min) ** x : q.min + (q.max - q.min) * x);
            const from = (x: number) => (q.log ? Math.log(Math.max(q.min, x) / q.min) / Math.log(q.max / q.min) : (x - q.min) / (q.max - q.min));
            return <div key={q.key} className="sub"><div className="lab"><span>{q.label}</span><Value id={pid} v={from(cur)} text={(x) => q.text(to(x))} /></div>
              <Slider id={pid} label={`${def.name}: ${q.label}`} value={Math.max(0, Math.min(1, from(cur)))} min={0} max={1} color="var(--c)" text={(x) => q.text(to(x))} onLive={(x) => ctl.live({ [q.key]: to(x) })} onCommit={(x) => ctl.save({ ...(effect ? {} : def.defaults), [q.key]: to(x) })} /></div>;
          })}
        </div>
      </Unfold>
    </div>
  );
}

export function Value({ id, v, text }: { id: string; v: number; text: (v: number) => string }) {
  const live = useDraft((s) => s[id]) as number | undefined;
  return <span className="val num">{text(live ?? v)}</span>;
}
