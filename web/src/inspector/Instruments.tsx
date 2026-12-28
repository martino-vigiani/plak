import { CopyPlus, FileAudio, MessageCircle, Piano, Play, Search, Square } from "lucide-react";
import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import { mark, plural, t } from "../i18n.ts";
import { roleColor } from "../model/color.ts";
import { newClip, newTrack } from "../model/ops.ts";
import { chooseFile } from "../home/files.ts";
import * as act from "../state/actions.ts";
import { api, previewUrl } from "../state/api.ts";
import { get, oops, set, useStore } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import { view } from "../timeline/view.ts";
import type { InstrumentInfo, Project, Role, Track } from "../types.ts";
import { focusChat } from "../ui/focus.ts";
import { cx, Icon, openMenu, Slider, Seg } from "../ui/ui.tsx";
import { Value } from "./Effects.tsx";
import { Side } from "./SidePanel.tsx";

let asking: Promise<void> | null = null;
export function loadInstruments(): Promise<void> {
  if (get().instruments) return Promise.resolve();
  asking ??= api.instruments().then((l) => set({ instruments: l })).catch((e) => { asking = null; oops(e); });
  return asking;
}
const ROLE: Record<string, Role> = { Batterie: "drums", Percussioni: "drums", Bassi: "bass", Archi: "strings", Fiati: "winds", Ottoni: "brass", Tastiere: "keys", Organi: "keys", Chitarre: "guitar", Synth: "synth", Voci: "pad" }; // it
/** `family` is the stored id; `familyName` is the word to show, in the user's language. */
const familyName = (i: InstrumentInfo): string => i.familyName ?? i.family;
const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

/** Elenco con ricerca, famiglie e ascolto al volo. Le frecce scorrono, Spazio fa sentire. */
function Picker({ value, onPick, current }: { value: string | null; onPick: (i: InstrumentInfo) => void; current?: string | null }) {
  const list = useStore((s) => s.instruments);
  const [q, setQ] = useState(""), [family, setFamily] = useState(""), [heard, setHeard] = useState<string | null>(null);
  const text = useDeferredValue(q), box = useRef<HTMLDivElement>(null), stop = useRef(0);
  useEffect(() => { void loadInstruments(); return () => { clearTimeout(stop.current); player.stopAudition(); }; }, []);
  const families = useMemo(() => [...new Map(list?.map((i) => [i.family, familyName(i)]))], [list]);
  const found = useMemo(() => {
    const words = plain(text).split(/\s+/).filter(Boolean);
    return (list ?? []).filter((i) => (!family || i.family === family) && words.every((w) => plain(`${i.name} ${i.family} ${i.tags.join(" ")}`).includes(w)));
  }, [list, text, family]);
  // Col tasto Tab si entra nell'elenco da quello scelto, o dal primo se la ricerca lo nasconde.
  const enter = Math.max(0, found.findIndex((i) => i.id === value));
  const hear = (i: InstrumentInfo) => {
    clearTimeout(stop.current);
    if (heard === i.id) { player.stopAudition(); setHeard(null); return; }
    setHeard(i.id);
    const pitch = Math.max(i.low, Math.min(i.high, i.family === "Bassi" ? 40 : 60)); // it
    void player.audition(previewUrl(i.id, pitch, true)).catch((e) => { setHeard(null); oops(e); });
    stop.current = window.setTimeout(() => setHeard((h) => (h === i.id ? null : h)), 5200);
  };
  const keys = (e: React.KeyboardEvent, k: number, i: InstrumentInfo) => {
    const rows = [...(box.current?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];
    if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); rows[Math.min(rows.length - 1, k + 1)]?.focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); if (k) rows[k - 1]?.focus(); else box.current?.parentElement?.querySelector("input")?.focus(); }
    if (e.key === " ") { e.preventDefault(); e.stopPropagation(); hear(i); }
    if (e.key === "Enter") { e.preventDefault(); onPick(i); }
  };
  return (
    <div className="picker">
      <label className="search"><Icon icon={Search} size={16} /><input type="search" placeholder={t("Search: organ, warm, orchestra")} aria-label={t("Search instruments")} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); box.current?.querySelector<HTMLElement>("[role=option]")?.focus(); } if (e.key === "Escape" && !q) e.currentTarget.blur(); }} /></label>
      <div className="chips" role="group" aria-label={t("Families")}>{families.map(([f, label]) => <button key={f} type="button" aria-pressed={family === f} onClick={() => setFamily(family === f ? "" : f)}>{label}</button>)}</div>
      <div className="ilist" ref={box} role="listbox" aria-label={t("Instruments")}>
        {list === null && Array.from({ length: 8 }, (_, i) => <i key={i} className="ghost" />)}
        {found.map((i, k) => (
          <div key={i.id} role="option" aria-selected={value === i.id} tabIndex={k === enter ? 0 : -1} className="irow" onClick={() => onPick(i)} onKeyDown={(e) => keys(e, k, i)}>
            <button type="button" tabIndex={-1} className={cx("ico s", heard === i.id && "heard")} aria-label={t(heard === i.id ? "Stop {name}" : "Play {name}", { name: i.name })} onClick={(e) => { e.stopPropagation(); hear(i); }}>{heard === i.id ? <Square size={11} fill="currentColor" strokeWidth={0} /> : <Play size={13} fill="currentColor" strokeWidth={0} />}</button>
            <span className="cut"><b>{i.name}</b>{!family && <small>{familyName(i)}</small>}</span>{current === i.id && <small>{t("in use")}</small>}
          </div>
        ))}
        {list && !found.length && <p className="none">{t("No instrument matches “{q}”.", { q })} <button type="button" onClick={() => focusChat(t("Add {what}", { what: q }))}>{t("Ask Claude")}</button></p>}
      </div>
    </div>
  );
}

const STYLES: [string, string][] = [["", mark("Auto")], ["pad", mark("Sustained")], ["arpeggio", mark("Arpeggio")], ["ritmico", mark("Rhythmic")]];

export function AddPanel({ project }: { project: Project }) {
  const canFollow = project.chords.length > 0;
  const [mode, setMode] = useState<"follow" | "blank">(canFollow ? "follow" : "blank");
  const [pick, setPick] = useState<InstrumentInfo | null>(null), [style, setStyle] = useState(""), [density, setDensity] = useState(0.5), [octave, setOctave] = useState(0), [part, setPart] = useState(false);
  const sel = useStore((s) => s.selection ?? s.loop);
  const add = async () => {
    if (!pick) return;
    if (mode === "follow") {
      if (await act.run("accompany", { instrument: pick.id, style, density, octave, ...(part && sel ? { start: sel.start, end: sel.end } : {}) })) set({ panel: null });
      return;
    }
    const g = view.grid, role = ROLE[pick.family] ?? "other";
    const clip = newClip({ start: 0, duration: g.beat(g.origin + g.perBar * 8), notes: [] });
    const track = newTrack({ name: pick.name, kind: "midi", role, color: roleColor(role, project.tracks.map((x) => x.color)), instrument: pick.id, clips: [clip], origin: "utente" });
    await commit([{ op: "track.add", track }], t("Added {name}", { name: pick.name }));
    const made = get().project?.tracks.find((x) => x.id === track.id);
    if (made) act.openNotes(made, made.clips[0]);
  };
  return (
    <Side label={t("Add a track")} title={<h2>{t("Add")}</h2>} foot={pick && (
      <div className="addfoot">
        <b className="cut">{pick.name}</b>
        {mode === "follow" && <>
          <Seg role="group" aria-label={t("How it plays")}>{STYLES.map(([k, n]) => <button key={k} type="button" aria-pressed={style === k} onClick={() => setStyle(k)}>{t(n)}</button>)}</Seg>
          <div className="ctl"><div className="lab"><span>{t("How many notes")}</span><Value id="add.density" v={density} text={(v) => t(v < 0.34 ? "few" : v < 0.67 ? "just enough" : "many")} /></div>
            <Slider id="add.density" label={t("How many notes")} value={density} min={0} max={1} reset={0.5} text={(v) => `${Math.round(v * 100)}%`} onLive={() => {}} onCommit={setDensity} /></div>
          <Seg role="group" aria-label={t("Pitch")}>{([[-1, t("Lower")], [0, t("Natural")], [1, t("Higher")]] as const).map(([k, n]) => <button key={k} type="button" aria-pressed={octave === k} onClick={() => setOctave(k)}>{n}</button>)}</Seg>
          {sel && <label className="switch"><span>{t("Only in the selected part")}</span><input type="checkbox" role="switch" checked={part} onChange={(e) => setPart(e.target.checked)} /></label>}
        </>}
        <button type="button" className="btn main wide" onClick={() => void add()}>{t(mode === "follow" ? "Add and play" : "Create and write the notes")}</button>
      </div>
    )}>
      <div className="quick">
        <button type="button" data-yours="" onClick={() => chooseFile()}><Icon icon={FileAudio} size={16} />{t("An audio file")}</button>
        <button type="button" onClick={() => focusChat(t("Add "))}><Icon icon={MessageCircle} size={16} />{t("Describe an idea")}</button>
      </div>
      <FromSaved />
      <Seg>
        <label><input type="radio" name="add" checked={mode === "follow"} disabled={!canFollow} onChange={() => setMode("follow")} />{t("Follows the song")}</label>
        <label><input type="radio" name="add" checked={mode === "blank"} onChange={() => setMode("blank")} />{t("Empty, to write")}</label>
      </Seg>
      <Picker value={pick?.id ?? null} onPick={setPick} />
    </Side>
  );
}

/** Le tracce col segnalibro, da riprendere qui. */
function FromSaved() {
  const saved = useStore((s) => s.saved);
  if (!saved?.length) return null;
  return (
    <section className="fromsaved" aria-labelledby="fs-t">
      <h3 id="fs-t">{t("Saved")}</h3>
      <ul>{saved.map((s) => s.pieces ? (
        <li key={s.id}><button type="button" aria-haspopup="menu" onClick={(e) => openMenu(e.currentTarget, s.name, [
          { label: t("Remake it in this song"), hint: t("Claude rebuilds it on this song’s chords"), icon: MessageCircle, run: () => focusChat(t("Remake “{name}” from my saved items here", { name: s.name })) },
          { label: t("All the tracks, from the playhead"), hint: t("As they are, matched to tempo and key"), icon: CopyPlus, run: () => void act.useSaved(s, "copy", { at: player.position }) },
          ...s.pieces!.map((p) => ({ label: p.name, hint: t("Only this one, for the whole song"), icon: CopyPlus, run: () => void act.useSaved(s, "copy", { fromTrack: p.trackId }) })),
        ])}><i style={{ background: s.color }} /><span className="cut"><b>{s.name}</b><small>{plural(s.pieces.length, "{n} track, from {name}", "{n} tracks, from {name}", { name: s.projectName })}</small></span></button></li>
      ) : (
        <li key={s.id}><button type="button" aria-haspopup="menu" onClick={(e) => openMenu(e.currentTarget, s.name, [
          ...(s.kind === "midi" ? [{ label: t("Just the sound"), hint: t("Same instrument and effects, notes to write"), icon: Piano, run: () => void act.useSaved(s, "sound") }] : []),
          { label: t("The whole part"), hint: t("Matched to tempo and key"), icon: CopyPlus, run: () => void act.useSaved(s, "copy") },
          { label: t("A new part in this style"), hint: t("Claude writes it"), icon: MessageCircle, run: () => focusChat(t("Write a new part in the style of “{name}” from my saved items", { name: s.name })) },
        ])}><i style={{ background: s.color }} /><span className="cut"><b>{s.name}</b><small>{s.projectName}</small></span></button></li>
      ))}</ul>
    </section>
  );
}

export function InstrumentPanel({ t: track }: { t: Track }) {
  const [pick, setPick] = useState<InstrumentInfo | null>(null), [keep, setKeep] = useState(false), [octave, setOctave] = useState(0), [simple, setSimple] = useState(0.2);
  const midi = track.kind === "midi";
  const go = async () => {
    if (!pick) return;
    // Una traccia che porta il nome del suo strumento lo cambia con lui.
    const named = track.name === get().instruments?.find((i) => i.id === track.instrument)?.name ? { name: pick.name } : {};
    if (midi) { await act.updateTrack(track, { instrument: pick.id, instrumentParams: {}, ...named }, `${track.name}: ${pick.name}`); set({ panel: "track" }); return; }
    if (await act.run("convert", { trackId: track.id, instrument: pick.id, muteOriginal: !keep, octave, simplify: simple })) set({ panel: "track" });
  };
  return (
    <Side label={t("Choose an instrument")} onClose={() => set({ panel: "track" })} title={<h2>{midi ? t("Change instrument") : track.name.length > 24 ? t("The track played by") : t("{name} played by", { name: track.name })}</h2>}
      foot={pick && <div className="addfoot"><b className="cut">{pick.name}</b>
        {!midi && <>
          <Seg role="group" aria-label={t("Pitch")}>{([[-1, t("Lower")], [0, t("As is")], [1, t("Higher")]] as const).map(([k, n]) => <button key={k} type="button" aria-pressed={octave === k} onClick={() => setOctave(k)}>{n}</button>)}</Seg>
          <div className="ctl"><div className="lab"><span>{t("Detail")}</span><Value id="conv.simple" v={1 - simple} text={(v) => t(v > 0.7 ? "every note" : v > 0.35 ? "the essentials" : "melody only")} /></div>
            <Slider id="conv.simple" label={t("Note detail")} value={1 - simple} min={0} max={1} reset={0.8} text={(v) => `${Math.round(v * 100)}%`} onLive={() => {}} onCommit={(v) => setSimple(1 - v)} /></div>
          <label className="switch"><span>{t("Keep the original too")}</span><input type="checkbox" role="switch" checked={keep} onChange={(e) => setKeep(e.target.checked)} /></label></>}
        <button type="button" className="btn main wide" disabled={midi && pick.id === track.instrument} onClick={() => void go()}>{t(midi ? "Use this one" : "Play it")}</button></div>}>
      <Picker value={pick?.id ?? null} onPick={setPick} current={track.instrument} />
    </Side>
  );
}
