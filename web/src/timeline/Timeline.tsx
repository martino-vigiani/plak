import { AudioLines, Bookmark, BookOpen, BookmarkCheck, Copy, CopyPlus, Drum, Headphones, Magnet, Maximize2, MessageCircle, MoreHorizontal, Music4, MoveDown, MoveUp, Pencil, Piano, Plus, Repeat, Scissors, ScanLine, Trash2, VolumeX, Volume1, Volume2, ZoomIn, ZoomOut } from "lucide-react";
import { memo, Suspense, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { onPeaks } from "../audio/peaksCache.ts";
import { t } from "../i18n.ts";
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
  const solo = project.tracks.some((x) => x.solo), quiet = (x: Track) => (only ? !only.includes(x.id) : x.mute || (solo && !x.solo));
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
          {project.tracks.map((x, i) => (
            <Row key={x.id} t={x} projectId={project.id} selected={track === x.id} quiet={quiet(x)} dark={dark} narrow={narrow} first={i === 0} last={i === count - 1}
              height={roll?.trackId === x.id ? rollH : rowH} rollClip={roll?.trackId === x.id ? roll.clipId : null} />
          ))}
          <Incoming />
          {count > 0 ? <button type="button" className="add-row" data-flow="add" onClick={() => set({ panel: "add", track: null })}><Icon icon={Plus} size={16} />{t("Add a track")}</button> : <Empty />}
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
  const span = `${t("From {start} to {end}:", { start: clock(sel.start), end: clock(sel.end) })} `;
  return (
    <div className="rangebar" ref={ref} role="toolbar" aria-label={t("Selected range")}><div>
      <IconButton small quiet icon={Volume1} label={t("Quieter")} onClick={() => act.rangeVolume(sel, -3)} />
      <IconButton small quiet icon={Volume2} label={t("Louder")} onClick={() => act.rangeVolume(sel, 3)} />
      <IconButton small quiet icon={VolumeX} label={t("Silence")} onClick={() => act.rangeVolume(sel, -Infinity)} />
      <IconButton small quiet icon={Scissors} label={t("Split at the edges")} keys="T" onClick={() => act.splitAt(0)} />
      <IconButton small quiet icon={Repeat} label={t("Loop##verb")} keys="L" onClick={act.loopSelection} />
      <IconButton small quiet icon={MessageCircle} label={t("Ask Claude")} onClick={() => focusChat(span)} />
    </div></div>
  );
}

function rulerMenu(x: number, y: number, time: number): void {
  const p = get().project, { loop, looping } = get();
  const s = p?.sections.find((q) => time >= q.start && time < q.end);
  openMenu({ x, y }, t("Place in the song"), [
    ...hereMenu(time),
    ...(s ? [{ label: t("Loop “{name}”", { name: s.label }), icon: Repeat, run: () => { player.setLoop({ start: s.start, end: s.end }); void player.play(s.start); } }] : []),
    { label: t("Split everything here"), icon: Scissors, run: () => act.splitAt(time, p?.tracks.flatMap((track) => track.clips.map((clip) => ({ track, clip }))) ?? []) },
    ...(loop ? ["-" as const, { label: looping ? t("Stop looping") : t("Resume the loop"), keys: "L", run: () => player.setLoop(loop, !looping) }, { label: t("Remove the loop"), run: () => player.setLoop(null) }] : []),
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
    el.setAttribute("aria-valuetext", `${clock(pos)}, ${barBeat(view.grid, pos).bar < 1 ? t("pickup") : t("bar {n}", { n: barBeat(view.grid, pos).bar })}`);
  }), []);
  return (
    <input ref={ref} className="pos" type="range" min={0} max={project?.duration ?? 0} step={0.01} defaultValue={0} aria-label={t("Position in the song")}
      onChange={(e) => { player.seek(Number(e.target.value)); view.reveal(Number(e.target.value)); view.wake(); }} />
  );
}

function Tools() {
  const follow = useStore((s) => s.follow), snap = useStore((s) => s.snap);
  const [held, setHeld] = useState(view.held);
  useEffect(() => { const f = () => setHeld(view.held); view.heldCbs.add(f); return () => { view.heldCbs.delete(f); }; }, []);
  return (
    <div className="tools" role="toolbar" aria-label={t("View")}>
      <IconButton small quiet icon={ZoomOut} label={t("Zoom out")} keys="−" onClick={() => view.zoomStep(1 / 1.6)} />
      <IconButton small quiet icon={ZoomIn} label={t("Zoom in")} keys="+" onClick={() => view.zoomStep(1.6)} />
      <IconButton small quiet icon={Maximize2} size={15} label={t("Fit all")} keys="F" onClick={() => view.fit()} />
      <span className="gap" />
      <IconButton small icon={Magnet} label={snap ? t("Snap to bars") : t("Free movement")} pressed={snap} onClick={() => { set({ snap: !snap }); remember("snap", snap ? "0" : "1"); }} />
      <IconButton small icon={ScanLine} label={held ? t("Back to the playhead") : t("Follow the playhead")} pressed={follow && !held} onClick={() => { toggleFollow(); remember("follow", get().follow ? "1" : "0"); }} />
    </div>
  );
}

const Row = memo(function Row(p: { t: Track; projectId: string; selected: boolean; quiet: boolean; dark: boolean; narrow: boolean; height: number; rollClip: string | null; first: boolean; last: boolean }) {
  const { t: track, quiet, narrow } = p;
  const canvas = useRef<HTMLCanvasElement>(null), names = useRef<HTMLCanvasElement>(null);
  const row = useRef<HTMLDivElement>(null);
  const laneH = narrow ? p.height - 46 : p.height;
  const lane = useRef({ track, projectId: p.projectId, quiet, height: laneH });
  lane.current = { track, projectId: p.projectId, quiet, height: laneH };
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
    view.lanes.set(track.id, paint);
    redraw.current = () => view.redraw(paint);
    return () => { un(); offPeaks(); io.disconnect(); view.lanes.delete(track.id); };
  }, [open]);
  useEffect(() => redraw.current());

  const tn = tone(track.color, p.dark);
  const touched = useStore((s) => s.touched[track.id]);
  useEffect(() => {
    if (!touched) return;
    row.current?.querySelector(".track-head")?.animate([{ backgroundColor: `color-mix(in srgb, ${tn.css} 24%, transparent)` }, { backgroundColor: "transparent" }], { duration: 1600, easing: "ease-out" });
    redraw.current();
  }, [touched]);
  return (
    <div ref={row} className={cx("row", p.selected && "on", quiet && "quiet", open && "open")} data-track={track.id} data-flow={track.id} style={{ height: p.height, "--c": tn.css, "--ci": tn.ink } as CSSProperties}>
      <div className="track-head" onPointerDown={(e) => pressHead(e.nativeEvent, e.currentTarget, track)} onClick={() => act.selectTrack(track.id)} onContextMenu={(e) => { e.preventDefault(); act.selectTrack(track.id); openMenu({ x: e.clientX, y: e.clientY }, track.name, trackMenu(track)); }}>
        <div className="line">
          <button type="button" className="name cut" aria-pressed={p.selected} title={track.name.length > 22 ? track.name : undefined} onClick={(e) => { e.stopPropagation(); act.selectTrack(track.id); }}>{track.name}</button>
          <TrackJob id={track.id} />
          <Keep t={track} />
          <IconButton small quiet icon={MoreHorizontal} label={t("Actions for {name}", { name: track.name })} menu className="more" onClick={(e) => { e.stopPropagation(); openMenu(e.currentTarget, track.name, trackMenu(track)); }} />
        </div>
        <div className="line" onClick={(e) => e.stopPropagation()}>
          <IconButton small quiet={!track.mute} icon={Volume2} other={VolumeX} label={track.mute ? t("Unmute") : t("Mute")} keys="M" pressed={track.mute} onClick={() => act.toggleMute(track)} />
          <IconButton small quiet={!track.solo} icon={Headphones} label={track.solo ? t("Hear all##solo") : t("Solo this one")} keys="S" pressed={track.solo} onClick={() => act.toggleSolo(track)} />
          <VolumeSlider t={track} />
        </div>
      </div>
      {open
        ? <Guard onClose={act.closeNotes}><Suspense fallback={<div className="lane" />}><Roll track={track} clipId={p.rollClip as string} height={laneH} dark={p.dark} narrow={narrow} /></Suspense></Guard>
        : <><div className="lane"
            onPointerDown={(e) => pressLane(e.nativeEvent, e.currentTarget, track)}
            onPointerMove={(e) => { if (hoverLane(e.nativeEvent, e.currentTarget, track)) redraw.current(); }} onPointerLeave={() => { if (leaveLane()) redraw.current(); }}
            onDoubleClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect(), h = hitTest(track, e.clientX - r.left, e.clientY - r.top);
              if (track.kind === "midi") act.openNotes(track, h?.clip ?? track.clips[0], view.time(e.clientX - r.left));
            }}
            onContextMenu={(e) => { e.preventDefault(); laneMenu(e, track); }}>
            <canvas ref={canvas} style={{ height: laneH }} aria-hidden />
            <canvas ref={names} className="names" hidden aria-hidden />
          </div>
          <ClipList t={track} active={p.selected} /></>}
    </div>
  );
});

/** Il segnalibro: pieno se la traccia è tra i salvati, altrimenti compare al passaggio. */
function Keep({ t: track }: { t: Track }) {
  const on = useStore((s) => !!act.savedOf(s.saved, s.projectId, track));
  return <IconButton small quiet icon={Bookmark} other={BookmarkCheck} label={on ? t("Remove from saved") : t("Save this track")} pressed={on} className={cx("keep", on && "kept")} onClick={(e) => { e.stopPropagation(); void act.toggleSaved(track); }} />;
}

export function VolumeSlider({ t: track }: { t: Track }) {
  const level = useRef<HTMLElement>(null);
  useEffect(() => {
    let shown = 0;
    return view.tick(() => {
      const el = level.current, e = player.engine;
      if (!el || !e) return;
      const m = e.trackMeter(track.id);
      const peak = Math.max(m.peakL, m.peakR, m.rms);
      // Scala in dB, −48…0: sale subito, scende con calma.
      const v = peak > 0.004 ? Math.min(1, 1 + (20 * Math.log10(peak)) / 48) : 0;
      const next = v > shown ? v : Math.max(v, shown - 0.022);
      if (Math.abs(next - shown) < 0.002 && next !== 0) return;
      if (next === 0 && shown === 0) return;
      shown = next;
      el.style.transform = `scaleX(${(shown * Number(el.dataset.top ?? 1)).toFixed(4)})`;
    });
  }, [track.id]);
  const top = dbToPos(track.gainDb);
  useEffect(() => { if (level.current) level.current.dataset.top = String(top); }, [top]);
  return (
    <Slider id={`${track.id}.gain`} label={t("{name} volume", { name: track.name })} value={top} min={0} max={1} reset={0.8} color="var(--c)" levelRef={level}
      text={(v) => dbText(posToDb(v))}
      onLive={(v) => { player.engine?.setTrackParam(track.id, "gainDb", posToDb(v)); if (level.current) level.current.dataset.top = String(v); }}
      onCommit={(v) => void act.updateTrack(track, { gainDb: Math.round(posToDb(v) * 100) / 100 }, t("{name} volume", { name: track.name }))} />
  );
}

/** Le clip per chi non usa il puntatore: si scelgono da qui, poi valgono le scorciatoie. */
function ClipList({ t: track, active }: { t: Track; active: boolean }) {
  const clips = useStore((s) => s.clips);
  if (!active) return null;
  return (
    <ul className="sr" aria-label={t("Clips of {name}", { name: track.name })}>
      {track.clips.map((c, i) => (
        <li key={c.id}><button type="button" aria-pressed={clips.includes(c.id)} onFocus={() => set({ clips: [c.id], selection: null })} onDoubleClick={() => act.openNotes(track, c)}
          onClick={() => (track.kind === "midi" ? act.openNotes(track, c) : player.seek(c.start))}>{c.name || t("Clip {n}", { n: i + 1 })}, {t("from {start} to {end}", { start: clock(c.start), end: clock(c.start + c.duration) })}</button></li>
      ))}
    </ul>
  );
}

export function trackMenu(track: Track): MenuEntry[] {
  const p = get().project, i = p?.tracks.findIndex((x) => x.id === track.id) ?? 0;
  const drums = track.role === "drums" && track.kind === "audio", mixed = act.divisible(track);
  return [
    ...(track.kind === "midi" ? [{ label: t("Open the notes"), icon: Pencil, run: () => act.openNotes(track) }] : []),
    { label: track.kind === "midi" ? t("Change instrument") : t("Play with another instrument"), icon: Piano, run: () => set({ track: track.id, panel: "instrument" }) },
    ...(track.kind === "audio" ? [{ label: t("Turn into notes"), icon: Music4, run: () => void act.run("transcribe", { trackId: track.id }) }] : []),
    ...(act.hasSheet(track) ? [{ label: t("View sheet music"), hint: track.kind === "midi" ? undefined : t("Gets the notes first"), icon: BookOpen, run: () => void act.openSheet(track) }] : []),
    ...(drums ? [{ label: t("Split the drums"), hint: t("Kick, snare, toms, hi-hat, cymbals"), icon: Drum, run: () => void act.run("separate.drums", { trackId: track.id }) }] : []),
    ...(mixed ? [{ label: t("Split the instruments"), hint: t("Synths, strings, winds and whatever’s in there"), icon: AudioLines, run: () => void act.run("separate", { trackId: track.id }) }] : []),
    ...(track.role === "mix" ? [{ label: t("Separate the instruments"), icon: AudioLines, run: () => void act.run("separate", { trackId: track.id }) }] : []),
    { label: t("Ask Claude"), icon: MessageCircle, keys: "/", run: () => { set({ track: track.id, panel: "track" }); focusChat(); } },
    "-",
    { label: act.savedOf(get().saved, get().projectId, track) ? t("Remove from saved") : t("Add to saved"), icon: Bookmark, run: () => void act.toggleSaved(track) },
    { label: t("Duplicate"), icon: Copy, run: () => act.duplicateTrack(track) },
    { label: t("Move up"), icon: MoveUp, keys: "⌥↑", disabled: i === 0, run: () => act.moveTrack(track, -1) },
    { label: t("Move down"), icon: MoveDown, keys: "⌥↓", disabled: i === (p?.tracks.length ?? 0) - 1, run: () => act.moveTrack(track, 1) },
    { label: t("Delete"), icon: Trash2, run: () => act.removeTrack(track) },
  ];
}

function laneMenu(e: React.MouseEvent<HTMLElement>, track: Track): void {
  const r = e.currentTarget.getBoundingClientRect(), at = view.time(e.clientX - r.left), h = hitTest(track, e.clientX - r.left, e.clientY - r.top);
  const point = lineAt(e.clientX - r.left), sel = get().selection;
  if (point) return markMenu({ x: e.clientX, y: e.clientY }, point.mark);
  if (sel && at >= sel.start && at <= sel.end && sel.tracks.includes(track.id)) {
    const range = { start: clock(sel.start), end: clock(sel.end) };
    openMenu({ x: e.clientX, y: e.clientY }, t("Range##selection"), [
      { title: t("Range from {start} to {end}", range) },
      ...hereMenu(at), "-",
      { label: t("Loop the range"), icon: Repeat, keys: "L", run: act.loopSelection },
      { label: t("Split at the edges"), icon: Scissors, keys: "T", run: () => act.splitAt(0) },
      { label: t("Quieter here"), icon: Volume1, run: () => act.rangeVolume(sel, -3) },
      { label: t("Louder here"), icon: Volume2, run: () => act.rangeVolume(sel, 3) },
      { label: t("Silence here"), icon: VolumeX, run: () => act.rangeVolume(sel, -Infinity) },
      { label: t("Zoom in here"), icon: ZoomIn, run: () => view.fit(sel) },
      { label: t("Ask Claude"), icon: MessageCircle, run: () => focusChat(`${t("From {start} to {end}:", range)} `) },
      "-",
      { label: t("Delete the range"), icon: Trash2, keys: "⌫", run: () => act.deleteRange(sel) },
    ]);
    return;
  }
  if (!h) { openMenu({ x: e.clientX, y: e.clientY }, track.name, [...hereMenu(at), "-", { title: track.name }, ...trackMenu(track)]); set({ track: track.id, panel: "track" }); return; }
  const c = h.clip;
  if (!get().clips.includes(c.id)) set({ clips: [c.id], track: track.id, selection: null, panel: "track" });
  openMenu({ x: e.clientX, y: e.clientY }, t("Clip"), [
    ...hereMenu(at), "-",
    ...(track.kind === "midi" ? [{ label: t("Open the notes"), icon: Pencil, run: () => act.openNotes(track, c) }] : []),
    { label: t("Split here"), icon: Scissors, keys: "T", run: () => act.splitAt(at, [{ track, clip: c }]) },
    { label: t("Duplicate"), icon: CopyPlus, keys: "⌘D", run: act.duplicatePicked },
    { label: t("Loop this clip"), icon: Repeat, keys: "L", run: act.loopSelection },
    { label: t("Quieter"), hint: c.gainDb ? dbText(c.gainDb) : undefined, icon: Volume1, run: () => act.clipVolume(-3) },
    { label: t("Louder"), icon: Volume2, run: () => act.clipVolume(3) },
    ...(c.gainDb ? [{ label: t("Original volume"), run: () => void commit([{ op: "clip.update", trackId: track.id, clipId: c.id, patch: { gainDb: 0 } }], t("Original volume")) }] : []),
    { label: c.muted ? t("Unmute the clip") : t("Mute the clip"), icon: c.muted ? Volume2 : VolumeX, run: () => void commit([{ op: "clip.update", trackId: track.id, clipId: c.id, patch: { muted: !c.muted } }], c.muted ? t("Clip unmuted") : t("Clip muted")) },
    ...(c.fadeIn || c.fadeOut ? [{ label: t("Remove the fades"), run: () => void commit([{ op: "clip.update", trackId: track.id, clipId: c.id, patch: { fadeIn: 0, fadeOut: 0 } }], t("Fades removed")) }] : []),
    "-",
    { label: t("Delete"), icon: Trash2, keys: "⌫", run: act.deletePicked },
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
      <div className="who"><b className="cut">{j.message || t("Queued")}</b><span className="num dim">{Math.round(j.progress * 100)}%</span>
        <button type="button" className="btn" onClick={() => void api.cancelJob(j.id).then(() => toast(t("Stopped##job")), oops)}>{t("Stop##job")}</button></div>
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
      <h2>{t("Silence so far")}</h2>
      <p>{t("Start with an instrument, an audio file dragged here, or a sentence to Claude: even two YouTube links to mix.")}</p>
      <div className="acts">
        <button type="button" className="btn main" onClick={() => set({ panel: "add" })}><Icon icon={Plus} size={16} />{t("Add a track")}</button>
        <button type="button" className="btn line" onClick={() => focusChat(t("Make a beat "))}><Icon icon={MessageCircle} size={16} />{t("Describe an idea##empty")}</button>
      </div>
    </div>
  );
}
