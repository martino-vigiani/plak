import { AudioLines, BookOpen, Copy, Drum, Minus, Music4, Pencil, Piano, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { player } from "../audio/player.ts";
import { plural, t } from "../i18n.ts";
import { tone } from "../model/color.ts";
import { dbText, dbToPos, num, panText, posToDb } from "../model/format.ts";
import * as act from "../state/actions.ts";
import { set, useStore } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import type { Track } from "../types.ts";
import { Icon, IconButton, Slider, yours } from "../ui/ui.tsx";
import { Effects, Value } from "./Effects.tsx";
import { loadInstruments } from "./Instruments.tsx";
import { Side } from "./SidePanel.tsx";

export function TrackPanel({ t: track }: { t: Track; narrow: boolean }) {
  const dark = useStore((s) => s.dark);
  const tn = tone(track.color, dark);
  const job = useStore((s) => Object.values(s.jobs).find((j) => (j.status === "running" || j.status === "queued") && j.params.trackId === track.id));
  const top = dbToPos(track.gainDb);
  return (
    <Side label={t("Controls for {name}", { name: track.name })} color={tn.css} title={<Name t={track} ink={tn.ink} />} >
      {job && <p className="busy" role="status"><i className="pulse" />{job.message}, {Math.round(job.progress * 100)}%</p>}
      {track.kind === "midi" && <Instrument t={track} part="chi" />}
      <div className="ctl"><div className="lab"><b>{t("Volume")}</b><Value id={`${track.id}.gain`} v={top} text={(v) => dbText(posToDb(v))} /></div>
        <Slider id={`${track.id}.gain`} label={t("Volume")} value={top} min={0} max={1} reset={0.8} mark={0.8} color="var(--c)" text={(v) => dbText(posToDb(v))}
          onLive={(v) => player.engine?.setTrackParam(track.id, "gainDb", posToDb(v))} onCommit={(v) => void act.updateTrack(track, { gainDb: Math.round(posToDb(v) * 100) / 100 }, t("{name} volume", { name: track.name }))} /></div>
      <div className="ctl"><div className="lab"><b>{t("Pan")}</b><Value id={`${track.id}.pan`} v={track.pan} text={panText} /></div>
        <Slider id={`${track.id}.pan`} label={t("Pan, left to right")} value={track.pan} min={-1} max={1} step={0.01} reset={0} centered mark={0} color="var(--c)" text={panText}
          onLive={(v) => player.engine?.setTrackParam(track.id, "pan", v)} onCommit={(v) => void act.updateTrack(track, { pan: v }, t("{name} pan", { name: track.name }))} /></div>
      {track.kind === "midi" && <Instrument t={track} part="come" />}
      <Effects target={track.id} list={track.effects} />
      {track.clips.length > 0 && <Pitch t={track} />}
      <ul className="acts">
        {track.kind === "midi"
          ? <Act icon={Pencil} run={() => act.openNotes(track)}>{t("Open notes")}</Act>
          : <><Act icon={Piano} run={() => set({ panel: "instrument" })}>{t("Play with another instrument")}</Act>
            <Act icon={Music4} off={!!job} run={() => void act.run("transcribe", { trackId: track.id })}>{t("Turn into notes")}</Act></>}
        {act.hasSheet(track) && <Act icon={BookOpen} off={!!job} run={() => void act.openSheet(track)}>{t("View sheet music")}</Act>}
        {track.role === "drums" && track.kind === "audio" && <Act icon={Drum} off={!!job} run={() => void act.run("separate.drums", { trackId: track.id })}>{t("Split the drums")}</Act>}
        {act.divisible(track) && <Act icon={AudioLines} off={!!job} run={() => void act.run("separate", { trackId: track.id })}>{t("Split the instruments")}</Act>}
        {track.role === "mix" && <Act icon={AudioLines} off={!!job} run={() => void act.run("separate", { trackId: track.id })}>{t("Separate the instruments")}</Act>}
        <Act icon={Copy} run={() => act.duplicateTrack(track)}>{t("Duplicate")}</Act>
        <Act icon={Trash2} run={() => act.removeTrack(track)}>{t("Delete")}</Act>
      </ul>
    </Side>
  );
}
function Act({ icon, run, children, off }: { icon: Parameters<typeof Icon>[0]["icon"]; run: () => void; children: string; off?: boolean }) {
  return <li><button type="button" disabled={off} data-yours={yours(icon)} onClick={run}><Icon icon={icon} size={16} />{children}</button></li>;
}

function Name({ t: track, ink }: { t: Track; ink: string }) {
  const [text, setText] = useState<string | null>(null);
  const save = () => { const v = text?.trim(); if (v && v !== track.name) void act.updateTrack(track, { name: v }, t("Renamed to {name}", { name: v })); setText(null); };
  return (
    <div className="tname">
      <textarea rows={1} value={text ?? track.name} aria-label={t("Track name")} spellCheck={false} maxLength={120} style={{ color: ink }} onChange={(e) => setText(e.target.value.replace(/\n/g, ""))} onBlur={(e) => { e.currentTarget.scrollTop = 0; save(); }}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); } if (e.key === "Escape") { e.stopPropagation(); setText(null); const el = e.currentTarget; requestAnimationFrame(() => el.blur()); } }} />
      {track.origin && <small className="cut">{originText(track.origin)}</small>}
    </div>
  );
}
const originText = (o: string): string => ({ separazione: t("Separated from the song"), claude: t("Written by Claude"), accompagnamento: t("Accompanies the song"), importazione: t("Original file"), utente: t("Added by hand"), salvato: t("Saved##origin") })[o] ?? sentence(o.replace(/, (seme|seed) \d+/, "")); // it
const sentence = (o: string): string => o.charAt(0).toUpperCase() + o.slice(1);

/** `chi`: lo strumento scelto. `come`: i suoi controlli, dopo volume e posizione come in ogni traccia. */
function Instrument({ t: track, part }: { t: Track; part: "chi" | "come" }) {
  const list = useStore((s) => s.instruments);
  useEffect(() => { void loadInstruments(); }, []);
  const info = list?.find((i) => i.id === track.instrument);
  const params = Object.entries(info?.params ?? {}).filter(([, d]) => !d.options && typeof d.default === "number");
  const kinds = Object.entries(info?.params ?? {}).filter(([, d]) => d.options);
  const save = (k: string, label: string, x: number | string) => void act.updateTrack(track, { instrumentParams: { ...track.instrumentParams, [k]: x } }, t("{param} for {name}", { param: label, name: track.name }));
  if (part === "chi") return <button type="button" className="instr" onClick={() => set({ panel: "instrument" })}><span className="cut"><small>{t("Instrument")}</small><b>{info?.name ?? track.instrument ?? t("Not chosen yet")}</b></span><span className="btn line">{t("Change")}</span></button>;
  return (
    <>
      {kinds.map(([k, d]) => <label className="pick" key={k}><span>{d.label ?? k}</span>
        <select className="field" value={String(track.instrumentParams[k] ?? d.default)} onChange={(e) => save(k, d.label ?? k, e.target.value)}>{d.options?.map((o) => <option key={o} value={o}>{sentence(d.optionLabels?.[o] ?? o)}</option>)}</select></label>)}
      {params.map(([k, d]) => {
        const v = Number(track.instrumentParams[k] ?? d.default), min = d.min ?? 0, max = d.max ?? 1, id = `${track.id}.i.${k}`;
        const text = (x: number) => (max - min <= 2 ? `${Math.round(((x - min) / (max - min)) * 100)}%` : num(x));
        return <div className="ctl" key={k}><div className="lab"><b>{d.label ?? k}</b><Value id={id} v={v} text={text} /></div>
          <Slider id={id} label={d.label ?? k} value={v} min={min} max={max} step={(max - min) / 200} reset={Number(d.default)} color="var(--c)" text={text} onLive={() => {}} onCommit={(x) => save(k, d.label ?? k, x)} /></div>;
      })}
    </>
  );
}

/** Più acuto o più grave, più lento o più veloce: vale per tutte le clip della traccia, o per quelle scelte. */
function Pitch({ t: track }: { t: Track }) {
  const picked = useStore((s) => s.clips);
  const some = track.clips.filter((c) => picked.includes(c.id));
  const clips = some.length ? some : track.clips, first = clips[0];
  if (!first) return null;
  const semi = first.transpose, speed = 1 / first.stretch, id = `${track.id}.speed`;
  const scope = some.length && some.length < track.clips.length ? plural(some.length, "selected clip", "{n} selected clips") : "";
  const move = (d: number) => void commit(clips.map((c) => ({ op: "clip.update", trackId: track.id, clipId: c.id, patch: { transpose: Math.max(-24, Math.min(24, c.transpose + d)) } })), t(d > 0 ? "{name} higher" : "{name} lower", { name: track.name }));
  const sign = semi > 0 ? "+" : "−";
  const say = semi === 0 ? t("unchanged") : Math.abs(semi) % 12 === 0 ? plural(Math.abs(semi) / 12, "{sign}{n} octave", "{sign}{n} octaves", { sign }) : plural(Math.abs(semi), "{sign}{n} semitone", "{sign}{n} semitones", { sign, n: num(Math.abs(semi)) });
  const pct = (v: number) => (Math.abs(v) < 0.004 ? t("unchanged") : `${v > 0 ? "+" : "−"}${Math.round(Math.abs(2 ** v - 1) * 100)}%`);
  const at = Math.log2(speed);
  return (
    <div className="pitch">
      <div className="step"><span><b>{t("Pitch")}</b><small className="num">{say}{scope && `, ${scope}`}</small></span>
        <IconButton small icon={Minus} label={t("Lower")} onClick={() => move(-1)} /><IconButton small icon={Plus} label={t("Higher")} onClick={() => move(1)} /></div>
      {track.kind === "audio" && <div className="ctl"><div className="lab"><b>{t("Speed")}</b><Value id={id} v={at} text={pct} /></div>
        <Slider id={id} label={t("Speed, slow to fast")} value={at} min={-1} max={1} step={0.01} reset={0} centered mark={0} color="var(--c)" text={pct} onLive={() => {}}
          onCommit={(v) => {
            const stretch = Math.round(2 ** -v * 10000) / 10000, k = clips[0] as (typeof clips)[number];
            // Le clip restano in fila: gli inizi si allontanano quanto si allunga la musica.
            void commit(clips.map((c) => ({ op: "clip.update", trackId: track.id, clipId: c.id, patch: { stretch, start: k.start + (c.start - k.start) * (stretch / c.stretch) } })), t("{name} speed", { name: track.name }));
          }} /></div>}
    </div>
  );
}
