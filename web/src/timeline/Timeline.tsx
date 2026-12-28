import { AudioLines, Bookmark, BookOpen, BookmarkCheck, Copy, CopyPlus, Drum, Headphones, Magnet, Maximize2, MessageCircle, MoreHorizontal, Music4, MoveDown, MoveUp, Pencil, Piano, Plus, Repeat, Scissors, ScanLine, Trash2, VolumeX, Volume1, Volume2, ZoomIn, ZoomOut } from "lucide-react";
import { memo, Suspense, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { onPeaks } from "../audio/peaksCache.ts";
import { player } from "../audio/player.ts";
import { tone } from "../model/color.ts";
import { clock, dbText, dbToPos, posToDb } from "../model/format.ts";
import { barBeat } from "../model/grid.ts";
import * as act from "../state/actions.ts";
import { api } from "../state/api.ts";
import { useExcerpt } from "../state/excerpt.ts";
import { editMark, useMarks } from "../state/marks.ts";
import { get, oops, remember, set, toast, useStore } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import { playableAsset, type Job, type Track } from "../types.ts";
import { focusChat } from "../ui/focus.ts";
import { Guard, piece } from "../ui/lazy.tsx";
import { useFlow, useFresh } from "../ui/motion.ts";
import { cx, Icon, IconButton, openMenu, Slider, type MenuEntry } from "../ui/ui.tsx";
import { Working } from "./Working.tsx";
import { hereMenu, MarkField, MarkLines, MarkList, markMenu } from "./MarkField.tsx";
import { hoverMark, lineAt, markAt } from "./marks.ts";
import { hitTest, hoverLane, leaveLane, pressLane, pressRuler, rulerCursor, wheel } from "./interact.ts";
import { paintLane, paintRuler, RULER, layoutRuler, readColors } from "./paint.ts";
import { pressHead } from "./reorder.ts";
import { forgetTiles } from "./tiles.ts";
import { toggleFollow, view } from "./view.ts";

export const Roll = piece(() => import("../roll/Roll.tsx"));

export function Timeline({ narrow }: { narrow: boolean }) {
  const project = useStore((s) => s.project);
  const track = useStore((s) => s.track);
  const roll = useStore((s) => s.roll);
  const dark = useStore((s) => s.dark);
  const chatOpen = useStore((s) => s.chatOpen);
  const marking = useMarks((s) => s.live !== null), only = useExcerpt((s) => (s.now?.on ? s.now.only : null));
  const scroller = useRef<HTMLDivElement>(null);
  const ruler = useRef<HTMLCanvasElement>(null);
  const head = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState(600);

  useLayoutEffect(() => { readColors(); forgetTiles(); view.touch(); }, [dark]);

  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const measure = () => { setTall(el.clientHeight); view.resize(el.clientWidth - (narrow ? 0 : head.current?.offsetWidth ?? 0)); };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    // La rotella va ascoltata non passiva: lo zoom non deve ingrandire la pagina.
    const onWheel = (e: WheelEvent) => wheel(e, el.getBoundingClientRect().left + (narrow ? 0 : head.current?.offsetWidth ?? 0));
    el.addEventListener("wheel", onWheel, { passive: false });
    const box = el.parentElement;
    box?.querySelector(".ruler")?.addEventListener("wheel", onWheel as EventListener, { passive: false });
    return () => { ro.disconnect(); el.removeEventListener("wheel", onWheel); box?.querySelector(".ruler")?.removeEventListener("wheel", onWheel as EventListener); };
  }, [narrow]);

  // Righello e cursore: seguono l'orologio dell'audio senza passare da React.
  const cursor = useRef<HTMLDivElement>(null);
  const flag = useRef<HTMLElement>(null);
  useEffect(() => {
    let section = -1, chord = -1;
    const un = [
      view.paint(view.inkRuler = () => ruler.current !== null && paintRuler(ruler.current, player.position)),
      view.tick((pos) => {
        const p = get().project;
        if (!p) return;
        const a = p.sections.findIndex((s) => pos >= s.start && pos < s.end), b = p.chords.findIndex((s) => pos >= s.start && pos < s.end);
        if (a !== section || b !== chord) { section = a; chord = b; if (ruler.current) paintRuler(ruler.current, pos); }
        const x = Math.round(view.x(pos) * view.dpr) / view.dpr, off = x < -1 || x > view.width + 1;
        if (cursor.current) { cursor.current.style.transform = `translate3d(${x}px,0,0)`; cursor.current.style.visibility = off ? "hidden" : "visible"; }
        if (flag.current) { flag.current.style.transform = `translate3d(${x}px,0,0)`; flag.current.style.visibility = off ? "hidden" : "visible"; }
      }),
    ];
    return () => { for (const f of un) f(); };
  }, []);

  const rollTrack = roll?.trackId;
  useEffect(() => {
    const el = scroller.current;
    if (!el || !rollTrack) return;
    el.querySelector<HTMLElement>(`[data-track="${CSS.escape(rollTrack)}"]`)?.scrollIntoView({ block: "start" });
  }, [rollTrack]);

  const rows = useRef<HTMLDivElement>(null), fresh = useFresh();
  const coming = useStore((s) => Object.values(s.jobs).filter((j) => active(j) && j.projectId === s.projectId && j.type !== "export").map((j) => j.id).join());
  useFlow(rows, `${project?.tracks.map((t) => t.id).join()}|${coming}`);

  if (!project) return null;
  const count = project.tracks.length, rulerH = layoutRuler(project, marking);
  const rowH = narrow ? 104 : Math.max(72, Math.min(tall > 1000 ? 148 : 124, Math.floor((tall - 164) / Math.max(1, count))));
  const solo = project.tracks.some((t) => t.solo), quiet = (t: Track) => (only ? !only.includes(t.id) : t.mute || (solo && !t.solo));
  const rollH = Math.max(300, Math.min(620, tall - 88));

  return (
    <div className={cx("timeline", narrow && "narrow", RULER.marks > 0 && "marked")} style={{ "--row": `${rowH}px`, "--ruler": `${rulerH}px` } as CSSProperties}>
      <div className="corner" ref={head}>{!narrow && <Tools />}</div>
      <div className="ruler">
        <canvas ref={ruler} style={{ width: "100%", height: rulerH }} aria-hidden
          onPointerDown={(e) => pressRuler(e.nativeEvent, e.currentTarget, RULER.sections)}
          onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; e.currentTarget.style.cursor = rulerCursor(x, y, RULER.sections); if (!e.buttons) hoverMark(markAt(x, y)?.mark.id ?? null); }}
          onPointerLeave={(e) => { if (!e.buttons) hoverMark(null); }}
          onDoubleClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect(), t = view.time(e.clientX - r.left), m = markAt(e.clientX - r.left, e.clientY - r.top);
            if (m) return editMark(m.mark.id);
            const s = e.clientY - r.top < RULER.sections ? project.sections.find((q) => t >= q.start && t < q.end) : null;
            if (s) player.setLoop({ start: s.start, end: s.end });
          }}
          onContextMenu={(e) => {
            e.preventDefault();
            const r = e.currentTarget.getBoundingClientRect(), m = markAt(e.clientX - r.left, e.clientY - r.top);
            if (m) markMenu({ x: e.clientX, y: e.clientY }, m.mark); else rulerMenu(e.clientX, e.clientY, view.time(e.clientX - r.left));
          }} />
        <PositionSlider />
        <MarkList />
        <MarkField />
        <i className="flag" ref={flag} />
      </div>
      <div className="scroller" ref={scroller} style={{ paddingBottom: chatOpen ? "46vh" : 104 }}>
        <div className={cx("rows", fresh && "enter")} ref={rows}>
          <div className="cursor-box behind"><MarkLines /></div>
          <div className="cursor-box"><div className="cursor" ref={cursor} /></div>
          <RangeBar />
          {project.tracks.map((t, i) => (
            <Row key={t.id} t={t} projectId={project.id} selected={track === t.id} quiet={quiet(t)} dark={dark} narrow={narrow} first={i === 0} last={i === count - 1}
              height={roll?.trackId === t.id ? rollH : rowH} rollClip={roll?.trackId === t.id ? roll.clipId : null} />
          ))}
          <Incoming />
          {count > 0 ? <button type="button" className="add-row" data-flow="add" onClick={() => set({ panel: "add", track: null })}><Icon icon={Plus} size={16} />Aggiungi una traccia</button> : <Empty />}
        </div>
      </div>
    </div>
  );
}

/** Sopra un intervallo scelto, le cose che si fanno più spesso. Aspetta che il dito si stacchi: mentre si trascina non c'è. */
function RangeBar() {
  const sel = useStore((s) => s.selection), roll = useStore((s) => s.roll);
  const [held, setHeld] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const down = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setHeld(true); }, up = () => setHeld(false);
    addEventListener("pointerdown", down, true); addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
    return () => { removeEventListener("pointerdown", down, true); removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true); };
  }, []);
  const shown = !!sel && !held && !roll;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !sel || !shown) return;
    const place = () => {
      const row = sel.tracks.map((id) => document.querySelector<HTMLElement>(`[data-track="${CSS.escape(id)}"]`)).filter((r) => r !== null).sort((a, b) => a.offsetTop - b.offsetTop)[0];
      const box = el.offsetParent as HTMLElement | null, lane = box ? box.clientWidth - view.width : 0, half = el.offsetWidth / 2;
      const a = view.x(sel.start), z = view.x(sel.end), mid = Math.max(half + 6, Math.min(view.width - half - 6, (Math.max(0, a) + Math.min(view.width, z)) / 2));
      el.style.visibility = z < 0 || a > view.width || !row ? "hidden" : "visible";
      if (row) el.style.transform = `translate3d(${Math.round(lane + mid - half)}px, ${Math.round(row.offsetTop + 8)}px, 0)`;
    };
    place();
    const off = view.paint(() => { place(); return false; });
    return () => { off(); };
  }, [sel, shown]);
  if (!sel || !shown) return null;
  const span = `Da ${clock(sel.start)} a ${clock(sel.end)}: `;
  return (
    <div className="rangebar" ref={ref} role="toolbar" aria-label="Intervallo scelto"><div>
      <IconButton small quiet icon={Volume1} label="Più piano" onClick={() => act.rangeVolume(sel, -3)} />
      <IconButton small quiet icon={Volume2} label="Più forte" onClick={() => act.rangeVolume(sel, 3)} />
      <IconButton small quiet icon={VolumeX} label="Silenzia" onClick={() => act.rangeVolume(sel, -Infinity)} />
      <IconButton small quiet icon={Scissors} label="Taglia ai bordi" keys="T" onClick={() => act.splitAt(0)} />
      <IconButton small quiet icon={Repeat} label="Ripeti" keys="L" onClick={act.loopSelection} />
      <IconButton small quiet icon={MessageCircle} label="Chiedi a Claude" onClick={() => focusChat(span)} />
    </div></div>
  );
}

function rulerMenu(x: number, y: number, t: number): void {
  const p = get().project, { loop, looping } = get();
  const s = p?.sections.find((q) => t >= q.start && t < q.end);
  openMenu({ x, y }, "Punto del brano", [
    ...hereMenu(t),
    ...(s ? [{ label: `Ripeti «${s.label}»`, icon: Repeat, run: () => { player.setLoop({ start: s.start, end: s.end }); void player.play(s.start); } }] : []),
    { label: "Taglia tutto qui", icon: Scissors, run: () => act.splitAt(t, p?.tracks.flatMap((track) => track.clips.map((clip) => ({ track, clip }))) ?? []) },
    ...(loop ? ["-" as const, { label: looping ? "Smetti di ripetere" : "Riprendi il loop", keys: "L", run: () => player.setLoop(loop, !looping) }, { label: "Togli il loop", run: () => player.setLoop(null) }] : []),
  ]);
}

/** Il righello è disegnato: chi usa la tastiera o un lettore di schermo trova qui la posizione. */
function PositionSlider() {
  const ref = useRef<HTMLInputElement>(null);
  const project = useStore((s) => s.project);
  useEffect(() => view.tick((pos, now) => {
    const el = ref.current;
    if (!el || (player.playing && now % 500 > 20)) return;
    el.value = String(pos);
    el.setAttribute("aria-valuetext", `${clock(pos)}, ${barBeat(view.grid, pos).bar < 1 ? "in levare" : `battuta ${barBeat(view.grid, pos).bar}`}`);
  }), []);
  return (
    <input ref={ref} className="pos" type="range" min={0} max={project?.duration ?? 0} step={0.01} defaultValue={0} aria-label="Posizione nel brano"
      onChange={(e) => { player.seek(Number(e.target.value)); view.reveal(Number(e.target.value)); view.wake(); }} />
  );
}

function Tools() {
  const follow = useStore((s) => s.follow), snap = useStore((s) => s.snap);
  const [held, setHeld] = useState(view.held);
  useEffect(() => { const f = () => setHeld(view.held); view.heldCbs.add(f); return () => { view.heldCbs.delete(f); }; }, []);
  return (
    <div className="tools" role="toolbar" aria-label="Vista">
      <IconButton small quiet icon={ZoomOut} label="Rimpicciolisci" keys="−" onClick={() => view.zoomStep(1 / 1.6)} />
      <IconButton small quiet icon={ZoomIn} label="Ingrandisci" keys="+" onClick={() => view.zoomStep(1.6)} />
      <IconButton small quiet icon={Maximize2} size={15} label="Tutto in vista" keys="F" onClick={() => view.fit()} />
      <span className="gap" />
      <IconButton small icon={Magnet} label={snap ? "Aggancia alle battute" : "Movimento libero"} pressed={snap} onClick={() => { set({ snap: !snap }); remember("snap", snap ? "0" : "1"); }} />
      <IconButton small icon={ScanLine} label={held ? "Torna al cursore" : "Segui il cursore"} pressed={follow && !held} onClick={() => { toggleFollow(); remember("follow", get().follow ? "1" : "0"); }} />
    </div>
  );
}

const Row = memo(function Row(p: { t: Track; projectId: string; selected: boolean; quiet: boolean; dark: boolean; narrow: boolean; height: number; rollClip: string | null; first: boolean; last: boolean }) {
  const { t, quiet, narrow } = p;
  const canvas = useRef<HTMLCanvasElement>(null), names = useRef<HTMLCanvasElement>(null);
  const row = useRef<HTMLDivElement>(null);
  const laneH = narrow ? p.height - 46 : p.height;
  const lane = useRef({ track: t, projectId: p.projectId, quiet, height: laneH });
  lane.current = { track: t, projectId: p.projectId, quiet, height: laneH };
  const open = p.rollClip !== null;
  const redraw = useRef(() => {});

  useEffect(() => {
    if (open) return;
    let visible = false;
    // Il margine conta solo misurato da chi scorre: così la traccia è già disegnata quando entra.
    const io = new IntersectionObserver(([e]) => { visible = !!e?.isIntersecting; if (visible) redraw.current(); }, { root: row.current?.closest(".scroller"), rootMargin: "160px" });
    if (row.current) io.observe(row.current);
    const offPeaks = onPeaks((asset) => { if (lane.current.track.clips.some((c) => playableAsset(c) === asset)) redraw.current(); });
    const paint = (slid = false) => visible && canvas.current !== null && names.current !== null && paintLane(canvas.current, names.current, lane.current, slid);
    const un = view.paint(paint);
    view.lanes.set(t.id, paint);
    redraw.current = () => view.redraw(paint);
    return () => { un(); offPeaks(); io.disconnect(); view.lanes.delete(t.id); };
  }, [open]);
  useEffect(() => redraw.current());

  const tn = tone(t.color, p.dark);
  const touched = useStore((s) => s.touched[t.id]);
  useEffect(() => {
    if (!touched) return;
    row.current?.querySelector(".track-head")?.animate([{ backgroundColor: `color-mix(in srgb, ${tn.css} 24%, transparent)` }, { backgroundColor: "transparent" }], { duration: 1600, easing: "ease-out" });
    redraw.current();
  }, [touched]);
  return (
    <div ref={row} className={cx("row", p.selected && "on", quiet && "quiet", open && "open")} data-track={t.id} data-flow={t.id} style={{ height: p.height, "--c": tn.css, "--ci": tn.ink } as CSSProperties}>
      <div className="track-head" onPointerDown={(e) => pressHead(e.nativeEvent, e.currentTarget, t)} onClick={() => act.selectTrack(t.id)} onContextMenu={(e) => { e.preventDefault(); act.selectTrack(t.id); openMenu({ x: e.clientX, y: e.clientY }, t.name, trackMenu(t)); }}>
        <div className="line">
          <button type="button" className="name cut" aria-pressed={p.selected} title={t.name.length > 22 ? t.name : undefined} onClick={(e) => { e.stopPropagation(); act.selectTrack(t.id); }}>{t.name}</button>
          <TrackJob id={t.id} />
          <Keep t={t} />
          <IconButton small quiet icon={MoreHorizontal} label={`Azioni per ${t.name}`} menu className="more" onClick={(e) => { e.stopPropagation(); openMenu(e.currentTarget, t.name, trackMenu(t)); }} />
        </div>
        <div className="line" onClick={(e) => e.stopPropagation()}>
          <IconButton small quiet={!t.mute} icon={Volume2} other={VolumeX} label={t.mute ? "Riattiva" : "Muto"} keys="M" pressed={t.mute} onClick={() => act.toggleMute(t)} />
          <IconButton small quiet={!t.solo} icon={Headphones} label={t.solo ? "Riascolta tutto" : "Solo questa"} keys="S" pressed={t.solo} onClick={() => act.toggleSolo(t)} />
          <VolumeSlider t={t} />
        </div>
      </div>
      {open
        ? <Guard onClose={act.closeNotes}><Suspense fallback={<div className="lane" />}><Roll track={t} clipId={p.rollClip as string} height={laneH} dark={p.dark} narrow={narrow} /></Suspense></Guard>
        : <><div className="lane"
            onPointerDown={(e) => pressLane(e.nativeEvent, e.currentTarget, t)}
            onPointerMove={(e) => { if (hoverLane(e.nativeEvent, e.currentTarget, t)) redraw.current(); }} onPointerLeave={() => { if (leaveLane()) redraw.current(); }}
            onDoubleClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect(), h = hitTest(t, e.clientX - r.left, e.clientY - r.top);
              if (t.kind === "midi") act.openNotes(t, h?.clip ?? t.clips[0], view.time(e.clientX - r.left));
            }}
            onContextMenu={(e) => { e.preventDefault(); laneMenu(e, t); }}>
            <canvas ref={canvas} style={{ height: laneH }} aria-hidden />
            <canvas ref={names} className="names" hidden aria-hidden />
          </div>
          <ClipList t={t} active={p.selected} /></>}
    </div>
  );
});

/** Il segnalibro: pieno se la traccia è tra i salvati, altrimenti compare al passaggio. */
function Keep({ t }: { t: Track }) {
  const on = useStore((s) => !!act.savedOf(s.saved, s.projectId, t));
  return <IconButton small quiet icon={Bookmark} other={BookmarkCheck} label={on ? "Togli dai salvati" : "Salva questa traccia"} pressed={on} className={cx("keep", on && "kept")} onClick={(e) => { e.stopPropagation(); void act.toggleSaved(t); }} />;
}

export function VolumeSlider({ t }: { t: Track }) {
  const level = useRef<HTMLElement>(null);
  useEffect(() => {
    let shown = 0;
    return view.tick(() => {
      const el = level.current, e = player.engine;
      if (!el || !e) return;
      const m = e.trackMeter(t.id);
      const peak = Math.max(m.peakL, m.peakR, m.rms);
      // Scala in dB, −48…0: sale subito, scende con calma.
      const v = peak > 0.004 ? Math.min(1, 1 + (20 * Math.log10(peak)) / 48) : 0;
      const next = v > shown ? v : Math.max(v, shown - 0.022);
      if (Math.abs(next - shown) < 0.002 && next !== 0) return;
      if (next === 0 && shown === 0) return;
      shown = next;
      el.style.transform = `scaleX(${(shown * Number(el.dataset.top ?? 1)).toFixed(4)})`;
    });
  }, [t.id]);
  const top = dbToPos(t.gainDb);
  useEffect(() => { if (level.current) level.current.dataset.top = String(top); }, [top]);
  return (
    <Slider id={`${t.id}.gain`} label={`Volume di ${t.name}`} value={top} min={0} max={1} reset={0.8} color="var(--c)" levelRef={level}
      text={(v) => dbText(posToDb(v))}
      onLive={(v) => { player.engine?.setTrackParam(t.id, "gainDb", posToDb(v)); if (level.current) level.current.dataset.top = String(v); }}
      onCommit={(v) => void act.updateTrack(t, { gainDb: Math.round(posToDb(v) * 100) / 100 }, `Volume di ${t.name}`)} />
  );
}

/** Le clip per chi non usa il puntatore: si scelgono da qui, poi valgono le scorciatoie. */
function ClipList({ t, active }: { t: Track; active: boolean }) {
  const clips = useStore((s) => s.clips);
  if (!active) return null;
  return (
    <ul className="sr" aria-label={`Clip di ${t.name}`}>
      {t.clips.map((c, i) => (
        <li key={c.id}><button type="button" aria-pressed={clips.includes(c.id)} onFocus={() => set({ clips: [c.id], selection: null })} onDoubleClick={() => act.openNotes(t, c)}
          onClick={() => (t.kind === "midi" ? act.openNotes(t, c) : player.seek(c.start))}>{c.name || `Clip ${i + 1}`}, da {clock(c.start)} a {clock(c.start + c.duration)}</button></li>
      ))}
    </ul>
  );
}

export function trackMenu(t: Track): MenuEntry[] {
  const p = get().project, i = p?.tracks.findIndex((x) => x.id === t.id) ?? 0;
  const drums = t.role === "drums" && t.kind === "audio", mixed = act.divisible(t);
  return [
    ...(t.kind === "midi" ? [{ label: "Apri le note", icon: Pencil, run: () => act.openNotes(t) }] : []),
    { label: t.kind === "midi" ? "Cambia strumento" : "Suona con un altro strumento", icon: Piano, run: () => set({ track: t.id, panel: "instrument" }) },
    ...(t.kind === "audio" ? [{ label: "Trasforma in note", icon: Music4, run: () => void act.run("transcribe", { trackId: t.id }) }] : []),
    ...(act.hasSheet(t) ? [{ label: "Vedi lo spartito", hint: t.kind === "midi" ? undefined : "Prima ne ricava le note", icon: BookOpen, run: () => void act.openSheet(t) }] : []),
    ...(drums ? [{ label: "Dividi la batteria", hint: "Cassa, rullante, tom, charleston, piatti", icon: Drum, run: () => void act.run("separate.drums", { trackId: t.id }) }] : []),
    ...(mixed ? [{ label: "Dividi gli strumenti", hint: "Synth, archi, fiati e ciò che c’è dentro", icon: AudioLines, run: () => void act.run("separate", { trackId: t.id }) }] : []),
    ...(t.role === "mix" ? [{ label: "Separa gli strumenti", icon: AudioLines, run: () => void act.run("separate", { trackId: t.id }) }] : []),
    { label: "Chiedi a Claude", icon: MessageCircle, keys: "/", run: () => { set({ track: t.id, panel: "track" }); focusChat(); } },
    "-",
    { label: act.savedOf(get().saved, get().projectId, t) ? "Togli dai salvati" : "Metti tra i salvati", icon: Bookmark, run: () => void act.toggleSaved(t) },
    { label: "Duplica", icon: Copy, run: () => act.duplicateTrack(t) },
    { label: "Sposta su", icon: MoveUp, keys: "⌥↑", disabled: i === 0, run: () => act.moveTrack(t, -1) },
    { label: "Sposta giù", icon: MoveDown, keys: "⌥↓", disabled: i === (p?.tracks.length ?? 0) - 1, run: () => act.moveTrack(t, 1) },
    { label: "Elimina", icon: Trash2, run: () => act.removeTrack(t) },
  ];
}

function laneMenu(e: React.MouseEvent<HTMLElement>, t: Track): void {
  const r = e.currentTarget.getBoundingClientRect(), at = view.time(e.clientX - r.left), h = hitTest(t, e.clientX - r.left, e.clientY - r.top);
  const point = lineAt(e.clientX - r.left), sel = get().selection;
  if (point) return markMenu({ x: e.clientX, y: e.clientY }, point.mark);
  if (sel && at >= sel.start && at <= sel.end && sel.tracks.includes(t.id)) {
    const span = `da ${clock(sel.start)} a ${clock(sel.end)}`;
    openMenu({ x: e.clientX, y: e.clientY }, "Intervallo", [
      { title: `Intervallo ${span}` },
      ...hereMenu(at), "-",
      { label: "Ripeti l'intervallo", icon: Repeat, keys: "L", run: act.loopSelection },
      { label: "Taglia ai bordi", icon: Scissors, keys: "T", run: () => act.splitAt(0) },
      { label: "Più piano qui", icon: Volume1, run: () => act.rangeVolume(sel, -3) },
      { label: "Più forte qui", icon: Volume2, run: () => act.rangeVolume(sel, 3) },
      { label: "Silenzia qui", icon: VolumeX, run: () => act.rangeVolume(sel, -Infinity) },
      { label: "Ingrandisci qui", icon: ZoomIn, run: () => view.fit(sel) },
      { label: "Chiedi a Claude", icon: MessageCircle, run: () => focusChat(`${span.replace("da", "Da")}: `) },
      "-",
      { label: "Elimina l'intervallo", icon: Trash2, keys: "⌫", run: () => act.deleteRange(sel) },
    ]);
    return;
  }
  if (!h) { openMenu({ x: e.clientX, y: e.clientY }, t.name, [...hereMenu(at), "-", { title: t.name }, ...trackMenu(t)]); set({ track: t.id, panel: "track" }); return; }
  const c = h.clip;
  if (!get().clips.includes(c.id)) set({ clips: [c.id], track: t.id, selection: null, panel: "track" });
  openMenu({ x: e.clientX, y: e.clientY }, "Clip", [
    ...hereMenu(at), "-",
    ...(t.kind === "midi" ? [{ label: "Apri le note", icon: Pencil, run: () => act.openNotes(t, c) }] : []),
    { label: "Taglia qui", icon: Scissors, keys: "T", run: () => act.splitAt(at, [{ track: t, clip: c }]) },
    { label: "Duplica", icon: CopyPlus, keys: "⌘D", run: act.duplicatePicked },
    { label: "Ripeti questa clip", icon: Repeat, keys: "L", run: act.loopSelection },
    { label: "Più piano", hint: c.gainDb ? dbText(c.gainDb) : undefined, icon: Volume1, run: () => act.clipVolume(-3) },
    { label: "Più forte", icon: Volume2, run: () => act.clipVolume(3) },
    ...(c.gainDb ? [{ label: "Volume di partenza", run: () => void commit([{ op: "clip.update", trackId: t.id, clipId: c.id, patch: { gainDb: 0 } }], "Volume di partenza") }] : []),
    { label: c.muted ? "Riattiva la clip" : "Silenzia la clip", icon: c.muted ? Volume2 : VolumeX, run: () => void commit([{ op: "clip.update", trackId: t.id, clipId: c.id, patch: { muted: !c.muted } }], c.muted ? "Clip riattivata" : "Clip silenziata") },
    ...(c.fadeIn || c.fadeOut ? [{ label: "Togli le dissolvenze", run: () => void commit([{ op: "clip.update", trackId: t.id, clipId: c.id, patch: { fadeIn: 0, fadeOut: 0 } }], "Dissolvenze tolte") }] : []),
    "-",
    { label: "Elimina", icon: Trash2, keys: "⌫", run: act.deletePicked },
  ]);
}

// --- lavori in corso ------------------------------------------------------------------
const active = (j: Job) => j.status === "running" || j.status === "queued";

function TrackJob({ id }: { id: string }) {
  const j = useStore((s) => Object.values(s.jobs).find((x) => active(x) && x.params.trackId === id));
  if (!j) return null;
  return <span className="track-job num" data-tip={j.message}>{Math.round(j.progress * 100)}%</span>;
}

/** Le tracce che stanno arrivando: la riga vuota si riempie, come l'attesa di un suono. */
function Incoming() {
  const projectId = useStore((s) => s.projectId);
  const jobs = useStore((s) => s.jobs);
  const list = Object.values(jobs).filter((j) => active(j) && j.projectId === projectId && j.type !== "export");
  return list.map((j) => (
    <div key={j.id} className="incoming" data-flow={j.id} role="progressbar" aria-valuenow={Math.round(j.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label={j.message}>
      <div className="who"><b className="cut">{j.message || "In coda"}</b><span className="num dim">{Math.round(j.progress * 100)}%</span>
        <button type="button" className="btn" onClick={() => void api.cancelJob(j.id).then(() => toast("Interrotto"), oops)}>Interrompi</button></div>
      <div className="wire"><i style={{ transform: `scaleX(${Math.max(0.004, j.progress)})` }} /></div>
    </div>
  ));
}

function Empty() {
  const here = useStore((s) => Object.values(s.jobs).some((j) => active(j) && j.projectId === s.projectId));
  const busy = useStore((s) => s.chatBusy || Object.values(s.jobs).some((j) => active(j) && j.chat && j.chat === s.projectId));
  if (here) return null;      // la riga in arrivo è già nella timeline
  if (busy) return <Working />;
  return (
    <div className="empty">
      <h2>Ancora silenzio</h2>
      <p>Si comincia da uno strumento, da un file audio trascinato qui, o da una frase a Claude: anche due link di YouTube da mescolare.</p>
      <div className="acts">
        <button type="button" className="btn main" onClick={() => set({ panel: "add" })}><Icon icon={Plus} size={16} />Aggiungi una traccia</button>
        <button type="button" className="btn line" onClick={() => focusChat("Crea una base ")}><Icon icon={MessageCircle} size={16} />Descrivi un'idea</button>
      </div>
    </div>
  );
}
