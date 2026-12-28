import { AudioLines, BookOpen, Copy, Drum, Minus, Music4, Pencil, Piano, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { player } from "../audio/player.ts";
import { tone } from "../model/color.ts";
import { dbText, dbToPos, num, panText, posToDb } from "../model/format.ts";
import * as act from "../state/actions.ts";
import { set, useStore } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import type { Track } from "../types.ts";
import { Icon, IconButton, Slider } from "../ui/ui.tsx";
import { Effects, Value } from "./Effects.tsx";
import { loadInstruments } from "./Instruments.tsx";
import { Side } from "./SidePanel.tsx";

export function TrackPanel({ t }: { t: Track; narrow: boolean }) {
  const dark = useStore((s) => s.dark);
  const tn = tone(t.color, dark);
  const job = useStore((s) => Object.values(s.jobs).find((j) => (j.status === "running" || j.status === "queued") && j.params.trackId === t.id));
  const top = dbToPos(t.gainDb);
  return (
    <Side label={`Controlli di ${t.name}`} color={tn.css} title={<Name t={t} ink={tn.ink} />} >
      {job && <p className="busy" role="status"><i className="pulse" />{job.message}, {Math.round(job.progress * 100)}%</p>}
      {t.kind === "midi" && <Instrument t={t} part="chi" />}
      <div className="ctl"><div className="lab"><b>Volume</b><Value id={`${t.id}.gain`} v={top} text={(v) => dbText(posToDb(v))} /></div>
        <Slider id={`${t.id}.gain`} label="Volume" value={top} min={0} max={1} reset={0.8} mark={0.8} color="var(--c)" text={(v) => dbText(posToDb(v))}
          onLive={(v) => player.engine?.setTrackParam(t.id, "gainDb", posToDb(v))} onCommit={(v) => void act.updateTrack(t, { gainDb: Math.round(posToDb(v) * 100) / 100 }, `Volume di ${t.name}`)} /></div>
      <div className="ctl"><div className="lab"><b>Posizione</b><Value id={`${t.id}.pan`} v={t.pan} text={panText} /></div>
        <Slider id={`${t.id}.pan`} label="Posizione, da sinistra a destra" value={t.pan} min={-1} max={1} step={0.01} reset={0} centered mark={0} color="var(--c)" text={panText}
          onLive={(v) => player.engine?.setTrackParam(t.id, "pan", v)} onCommit={(v) => void act.updateTrack(t, { pan: v }, `Posizione di ${t.name}`)} /></div>
      {t.kind === "midi" && <Instrument t={t} part="come" />}
      <Effects target={t.id} list={t.effects} />
      {t.clips.length > 0 && <Pitch t={t} />}
      <ul className="acts">
        {t.kind === "midi"
          ? <Act icon={Pencil} run={() => act.openNotes(t)}>Apri le note</Act>
          : <><Act icon={Piano} run={() => set({ panel: "instrument" })}>Suona con un altro strumento</Act>
            <Act icon={Music4} off={!!job} run={() => void act.run("transcribe", { trackId: t.id })}>Trasforma in note</Act></>}
        {act.hasSheet(t) && <Act icon={BookOpen} off={!!job} run={() => void act.openSheet(t)}>Vedi lo spartito</Act>}
        {t.role === "drums" && t.kind === "audio" && <Act icon={Drum} off={!!job} run={() => void act.run("separate.drums", { trackId: t.id })}>Dividi la batteria</Act>}
        {act.divisible(t) && <Act icon={AudioLines} off={!!job} run={() => void act.run("separate", { trackId: t.id })}>Dividi gli strumenti</Act>}
        {t.role === "mix" && <Act icon={AudioLines} off={!!job} run={() => void act.run("separate", { trackId: t.id })}>Separa gli strumenti</Act>}
        <Act icon={Copy} run={() => act.duplicateTrack(t)}>Duplica</Act>
        <Act icon={Trash2} run={() => act.removeTrack(t)}>Elimina</Act>
      </ul>
    </Side>
  );
}
function Act({ icon, run, children, off }: { icon: Parameters<typeof Icon>[0]["icon"]; run: () => void; children: string; off?: boolean }) {
  return <li><button type="button" disabled={off} onClick={run}><Icon icon={icon} size={16} />{children}</button></li>;
}

function Name({ t, ink }: { t: Track; ink: string }) {
  const [text, setText] = useState<string | null>(null);
  const save = () => { const v = text?.trim(); if (v && v !== t.name) void act.updateTrack(t, { name: v }, `Rinominata in ${v}`); setText(null); };
  return (
    <div className="tname">
      <textarea rows={1} value={text ?? t.name} aria-label="Nome della traccia" spellCheck={false} maxLength={120} style={{ color: ink }} onChange={(e) => setText(e.target.value.replace(/\n/g, ""))} onBlur={(e) => { e.currentTarget.scrollTop = 0; save(); }}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); } if (e.key === "Escape") { e.stopPropagation(); setText(null); const el = e.currentTarget; requestAnimationFrame(() => el.blur()); } }} />
      {t.origin && <small className="cut">{originText(t.origin)}</small>}
    </div>
  );
}
const originText = (o: string): string => ({ separazione: "Separata dal brano", claude: "Scritta da Claude", accompagnamento: "Accompagna il brano", importazione: "File originale", utente: "Aggiunta a mano" })[o] ?? sentence(o.replace(/, seme \d+/, ""));
const sentence = (o: string): string => o.charAt(0).toUpperCase() + o.slice(1);

/** `chi`: lo strumento scelto. `come`: i suoi controlli, dopo volume e posizione come in ogni traccia. */
function Instrument({ t, part }: { t: Track; part: "chi" | "come" }) {
  const list = useStore((s) => s.instruments);
  useEffect(() => { void loadInstruments(); }, []);
  const info = list?.find((i) => i.id === t.instrument);
  const params = Object.entries(info?.params ?? {}).filter(([, d]) => !d.options && typeof d.default === "number");
  const kinds = Object.entries(info?.params ?? {}).filter(([, d]) => d.options);
  const save = (k: string, label: string, x: number | string) => void act.updateTrack(t, { instrumentParams: { ...t.instrumentParams, [k]: x } }, `${label} di ${t.name}`);
  if (part === "chi") return <button type="button" className="instr" onClick={() => set({ panel: "instrument" })}><span className="cut"><small>Strumento</small><b>{info?.name ?? t.instrument ?? "Da scegliere"}</b></span><span className="btn line">Cambia</span></button>;
  return (
    <>
      {kinds.map(([k, d]) => <label className="pick" key={k}><span>{d.label ?? k}</span>
        <select className="field" value={String(t.instrumentParams[k] ?? d.default)} onChange={(e) => save(k, d.label ?? k, e.target.value)}>{d.options?.map((o) => <option key={o} value={o}>{o.charAt(0).toUpperCase() + o.slice(1)}</option>)}</select></label>)}
      {params.map(([k, d]) => {
        const v = Number(t.instrumentParams[k] ?? d.default), min = d.min ?? 0, max = d.max ?? 1, id = `${t.id}.i.${k}`;
        const text = (x: number) => (max - min <= 2 ? `${Math.round(((x - min) / (max - min)) * 100)}%` : num(x));
        return <div className="ctl" key={k}><div className="lab"><b>{d.label ?? k}</b><Value id={id} v={v} text={text} /></div>
          <Slider id={id} label={d.label ?? k} value={v} min={min} max={max} step={(max - min) / 200} reset={Number(d.default)} color="var(--c)" text={text} onLive={() => {}} onCommit={(x) => save(k, d.label ?? k, x)} /></div>;
      })}
    </>
  );
}

/** Più acuto o più grave, più lento o più veloce: vale per tutte le clip della traccia, o per quelle scelte. */
function Pitch({ t }: { t: Track }) {
  const picked = useStore((s) => s.clips);
  const some = t.clips.filter((c) => picked.includes(c.id));
  const clips = some.length ? some : t.clips, first = clips[0];
  if (!first) return null;
  const semi = first.transpose, speed = 1 / first.stretch, id = `${t.id}.speed`;
  const scope = some.length && some.length < t.clips.length ? (some.length === 1 ? "clip scelta" : `${some.length} clip scelte`) : "";
  const move = (d: number) => void commit(clips.map((c) => ({ op: "clip.update", trackId: t.id, clipId: c.id, patch: { transpose: Math.max(-24, Math.min(24, c.transpose + d)) } })), d > 0 ? `${t.name} più acuta` : `${t.name} più grave`);
  const say = semi === 0 ? "com'è" : Math.abs(semi) % 12 === 0 ? `${semi > 0 ? "+" : "−"}${Math.abs(semi) / 12} ${Math.abs(semi) === 12 ? "ottava" : "ottave"}` : `${semi > 0 ? "+" : "−"}${num(Math.abs(semi))} ${Math.abs(semi) === 1 ? "semitono" : "semitoni"}`;
  const pct = (v: number) => (Math.abs(v) < 0.004 ? "com'è" : `${v > 0 ? "+" : "−"}${Math.round(Math.abs(2 ** v - 1) * 100)}%`);
  const at = Math.log2(speed);
  return (
    <div className="pitch">
      <div className="step"><span><b>Altezza</b><small className="num">{say}{scope && `, ${scope}`}</small></span>
        <IconButton small icon={Minus} label="Più grave" onClick={() => move(-1)} /><IconButton small icon={Plus} label="Più acuto" onClick={() => move(1)} /></div>
      {t.kind === "audio" && <div className="ctl"><div className="lab"><b>Velocità</b><Value id={id} v={at} text={pct} /></div>
        <Slider id={id} label="Velocità, da lento a veloce" value={at} min={-1} max={1} step={0.01} reset={0} centered mark={0} color="var(--c)" text={pct} onLive={() => {}}
          onCommit={(v) => {
            const stretch = Math.round(2 ** -v * 10000) / 10000, k = clips[0] as (typeof clips)[number];
            // Le clip restano in fila: gli inizi si allontanano quanto si allunga la musica.
            void commit(clips.map((c) => ({ op: "clip.update", trackId: t.id, clipId: c.id, patch: { stretch, start: k.start + (c.start - k.start) * (stretch / c.stretch) } })), `Velocità di ${t.name}`);
          }} /></div>}
    </div>
  );
}
