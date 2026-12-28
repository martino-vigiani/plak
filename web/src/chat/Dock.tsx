import { ArrowUp, Check, ChevronDown, CircleAlert, CornerUpRight, Globe, GlobeOff, MousePointer2, Plus, RotateCcw, Square, UsersRound } from "lucide-react";
import { Fragment, memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { t } from "../i18n.ts";
import { tone } from "../model/color.ts";
import { cutTimes, renamed } from "../model/links.ts";
import { useAsk } from "../state/ask.ts";
import { cancel, edit, reset, send } from "../state/chat.ts";
import { ours, refocused, seen, useFinish } from "../state/finish.ts";
import { writing } from "../state/places.ts";
import { remember, set, trackById, useStore, switchHelpers, switchPointer, switchWeb, type ChatMessage, type Waiting } from "../state/store.ts";
import type { Project, Track } from "../types.ts";
import { useLast } from "../ui/hooks.ts";
import { cx, Icon, IconButton, openMenu } from "../ui/ui.tsx";
import { Jump, Where } from "./Jump.tsx";
import { Light } from "./Light.tsx";
import { AskCard } from "./AskCard.tsx";
import { divide, Steps, Stone, THINKS } from "./steps.tsx";
import { cut, Ghost, TagList, useTags } from "./tags.tsx";
import { attach, chooseImages, dropShots, isImage, look, Shots } from "./shots.tsx";

/** Gli id completi stanno in server/plak/agent/claude.py: cambiando modello si aggiornano insieme. */
const MODELS = [["opus", "Opus 5.6", t("Most attentive to the music")], ["sonnet", "Sonnet 5.6", t("Balanced")], ["haiku", "Haiku 5.5", t("Fastest")]] as const;
const EFFORTS: [string, string, string?][] = [["low", t("Low##effort")], ["medium", t("Medium##effort"), t("Recommended")], ["high", t("High##effort")], ["xhigh", t("Extra##effort")], ["max", t("Max##effort"), t("For a hard remix: it can take a while")]];

function ideas(p: Project | null, track: Track | null, range: boolean): string[] {
  if (!p) return [];
  if (!p.tracks.length) return [t("Make a lo-fi beat at 82 bpm"), t("Write a melancholy progression in A minor"), t("A funk drum part with bass")];
  if (range) return [t("Take the vocals out here"), t("Make this part fuller"), t("What’s happening here, musically?")];
  switch (track?.role) {
    case "vocals": return [t("Bring the vocals forward"), t("Add backing vocals in the chorus"), t("Tame the harsh S sounds")];
    case "drums": case "kick": case "snare": return [t("Make the drums drier"), t("Double the rhythm in the chorus"), t("What groove is this?")];
    case "bass": return [t("Make room for the kick"), t("Rewrite a simpler bass line"), t("More warmth, less attack")];
    case "guitar": return [t("Play it on an electric piano"), t("Spread it left and right"), t("Remove the background noise")];
    case "mix": return [t("Separate the instruments"), t("Compare the loudness with a record")];
    default: return track ? [t("Make {name} sound better", { name: track.name.slice(0, 24) }), t("Another, simpler version"), t("More space, less presence")] : [t("Remix it with another song"), t("What would you improve in this mix?"), t("Add an organ under the chorus"), p.tracks.some((x) => x.role === "vocals") ? t("Make the vocals warmer") : t("Livelier drums")];
  }
}

/** La luce che corre sul bordo ha il colore di ciò di cui si parla: la traccia scelta, o quelle che suonano. */
function glow(p: Project | null, t: Track | null, dark: boolean): string[] {
  const heard = p?.tracks.filter((x) => !x.mute && x.role !== "mix") ?? [];
  const colors = [...new Set((t ? [t] : heard).map((x) => tone(x.color, dark).css))].slice(0, 5);
  return colors.length ? colors : ["var(--ink)"];
}

export function Dock() {
  const chat = useStore((s) => s.chat), busy = useStore((s) => s.chatBusy), open = useStore((s) => s.chatOpen);
  const project = useStore((s) => s.project), trackId = useStore((s) => s.track), picked = useStore((s) => !!s.selection);
  const agent = useStore((s) => s.capabilities.agent !== false), online = useStore((s) => s.conn === "online");
  const model = useStore((s) => s.model || "opus"), effort = useStore((s) => s.effort), web = useStore((s) => s.web), helpers = useStore((s) => s.helpers), pointer = useStore((s) => s.pointer), dark = useStore((s) => s.dark), shots = useStore((s) => s.shots);
  const asked = useAsk((s) => !!s.ask);
  const [text, setText] = useState(writing.text), [focus, setFocus] = useState(false), [touched, setTouched] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null), root = useRef<HTMLDivElement>(null);
  const tags = useTags(box, text, setText), [top, setTop] = useState(0);
  writing.text = text; writing.tags = tags.tags;
  const track = trackById(project, trackId), off = !project || !online || !agent;

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "0";
    el.style.height = `${Math.min(140, el.scrollHeight)}px`;
  }, [text, focus, busy]);     // a fuoco compare il modello e la riga si stringe
  useEffect(() => {
    const el = box.current;
    const fill = (e: Event) => { const full = (e as CustomEvent<string>).detail; setText(full); requestAnimationFrame(() => el?.setSelectionRange(full.length, full.length)); };
    el?.addEventListener("riempi", fill);
    return () => el?.removeEventListener("riempi", fill);
  }, [busy && !open]);     // mentre Claude lavora a pannello chiuso la riga lascia il posto allo stato, poi torna

  // Un messaggio ripreso torna qui, davanti a ciò che si stava scrivendo.
  const give = tags.give;
  useEffect(() => {
    const back = (e: Event) => {
      const list = (e as CustomEvent<Waiting[]>).detail, said = list.map((w) => w.text).filter(Boolean).join("\n");
      give(list.flatMap((w) => w.tags));
      set({ chatOpen: true });
      setText((old) => [said, old].filter((x) => x.trim()).join("\n"));
      requestAnimationFrame(() => { box.current?.focus(); box.current?.setSelectionRange(said.length, said.length); });
      void Promise.all(list.flatMap((w) => w.images).map(async (n) => { const b = await (await fetch(`/api/agent/image/${encodeURIComponent(n)}`)).blob(); return new File([b], n, { type: b.type }); })).then((f) => { if (f.length) void attach(f); }, () => {});
    };
    addEventListener("riprendi", back);
    return () => removeEventListener("riprendi", back);
  });

  // Tolta dalla pagina mentre ci si scriveva, la riga non dice di aver perso il fuoco.
  useEffect(() => { if (busy && !open) setFocus(false); }, [busy, open]);

  // Le immagini vivono quanto il testo che si sta scrivendo. Incollate ovunque nello studio finiscono qui.
  useEffect(() => () => dropShots(), []);
  useEffect(() => {
    const paste = (e: ClipboardEvent) => {
      const at = e.target as HTMLElement, files = [...(e.clipboardData?.files ?? [])].filter(isImage);
      if (!files.length || off || document.querySelector("dialog[open]") || (at.matches?.("input, textarea") && at.id !== "chiedi") || e.clipboardData?.getData("text/plain")) return; // it
      e.preventDefault();
      void attach(files);
    };
    addEventListener("paste", paste);
    return () => removeEventListener("paste", paste);
  }, [off]);

  const submit = (words = text) => {
    if (!words.trim() && !shots.length) return;
    const named = tags.take();
    setText(""); set({ shots: [] });
    void send(words, shots, named);
  };
  const waiting = useStore((s) => s.waiting);
  const last = chat.at(-1), step = last?.role === "claude" ? last.parts.findLast((p) => p.kind === "step" && p.step.state === "run") : undefined;
  const status = busy ? (step?.kind === "step" ? (step.step.helper ? `${step.step.helper}: ${step.step.inside?.at(-1)?.label ?? step.step.label}` : step.step.label) : last?.parts.length ? t("Writing") : t("Thinking")) : "";
  const said = new Set(chat.filter((m) => m.role === "user").flatMap((m) => m.parts.map((p) => p.kind === "text" ? p.text : "")));
  // Se ha appena finito mentre ci si scriveva, le idee non spingono via la risposta che si sta leggendo: tornano la prossima volta che si tocca la riga.
  const calm = useRef(false);
  if (busy) calm.current = true;
  const shown = focus && !(calm.current && chat.length) && !text && !shots.length && !busy ? ideas(project, track, picked).filter((s) => !said.has(s)) : [];
  // Conversazione e idee restano montate: si aprono e si chiudono in altezza, e il gesto si può invertire a metà.
  const talk = open && (chat.length > 0 || asked), told = useLast(chat, chat.length > 0), hints = useLast(shown, shown.length > 0);
  // Finito e non ancora visto: a conversazione chiusa un rigo, aperta il bordo. Lo si dice a voce una volta, quando succede.
  const room = useStore((s) => s.room), news = useFinish((s) => (s.fresh && ours(s.fresh, project?.id, room) && !busy ? s.fresh : null)), line = !!news && !talk && chat.length > 0, note = useLast(news, line);
  const aloud = useMemo(() => (news ? `${news.ok ? t("Claude is done") : t("Claude stopped")}${talk ? "" : `. ${news.text}`}` : ""), [news]);
  const noted = () => { if (news && talk) seen(); };
  const light = useMemo(() => glow(project, track, dark), [project, track, dark]);

  return (
    <section ref={root} className={cx("dock", talk && "open", touched && "touched", busy && "working", news && talk && "news")} aria-label={t("Ask Claude")}
      onPointerMove={(e) => { if (e.movementX || e.movementY) noted(); }}
      onPointerDown={() => { noted(); if (!focus && !off) setTouched(true); }}
      onFocus={() => { if (!focus) calm.current = false; setFocus(true); if (!refocused()) noted(); }}
      // Un menu aperto da qui restituisce il fuoco: finché c'è, la riga resta com'è e il pulsante che l'ha aperto non sparisce.
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget) && !(e.relatedTarget as Element | null)?.matches('[role="menu"], [role="menu"] *')) { setFocus(false); setTouched(false); } }}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); noted(); if (open) set({ chatOpen: false }); else box.current?.blur(); } }}>
      <Light colors={light} on={busy} />
      {touched && focus && <Light colors={light} once />}
      <div className={cx("unfold", talk && "open")} inert={!talk}>{(told.length > 0 || asked) && <Conversation chat={told} busy={busy} status={status} waiting={waiting} />}</div>
      <div className={cx("unfold", shown.length > 0 && "open")} inert={!shown.length}><div><div className="ideas">{hints.map((s) => <button key={s} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => submit(s)}>{s}</button>)}</div></div></div>
      <p className="sr" role="status">{aloud}</p>
      <div className={cx("unfold", line && "open")} inert={!line}><div>{note && <button type="button" className="ended" onClick={(e) => { set({ chatOpen: true }); seen(); if (!e.detail) box.current?.focus(); }}>
        <Icon icon={note.ok ? Check : CircleAlert} size={16} /><b>{note.ok ? t("Done##claude") : t("Stopped##claude")}</b>{note.text && <span className="cut">{note.text}</span>}</button>}</div></div>
      {!(busy && !open) && <Shots />}
      <form className="ask" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {!(busy && !open) && <button type="button" className="plus" aria-label={t("Attach an image")} data-tip={t("Attach an image")} disabled={off} onMouseDown={(e) => { if (focus) e.preventDefault(); }} onClick={chooseImages}><Icon icon={Plus} size={18} /></button>}
        {busy && !open
          ? <button type="button" className="status cut" onClick={() => set({ chatOpen: true })}><span key={status}>{status}…</span></button>
          : <div className="write"><Ghost text={text} tags={tags.tags} top={top} /><textarea id="chiedi" // it
              ref={box} rows={1} value={text} disabled={off} aria-label={t("Ask Claude")} aria-expanded={tags.open} aria-controls={tags.open ? "tags" : undefined} aria-activedescendant={tags.open ? `tag-${tags.here}` : undefined}
            placeholder={!agent ? t("Claude isn’t available on this Mac") : track && focus && !busy ? t("Ask Claude about “{name}”", { name: track.name.length > 30 ? `${track.name.slice(0, 29)}…` : track.name }) : busy ? t("Add something while it works") : focus ? t("Ask Claude, @ to mention something") : t("Ask Claude")}
            onChange={(e) => { setText(e.target.value); tags.track(); }} onSelect={tags.track} onScroll={(e) => setTop(e.currentTarget.scrollTop)} onBlur={tags.onBlur} onFocus={() => { tags.onFocus(); if (chat.length || asked) set({ chatOpen: true }); }}
            onKeyDown={(e) => { if (tags.onKey(e)) return; const w = waiting.at(-1); if (e.key === "ArrowUp" && !text && w) { e.preventDefault(); void edit(w); } else if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }} />
            {tags.open && <TagList {...tags} />}</div>}
        {focus && !busy && <button type="button" className="model" aria-haspopup="menu" data-tip={t("Model and effort")} onClick={(e) => openMenu(e.currentTarget, t("Model and effort"), [
            { title: t("Model") }, ...MODELS.map(([k, label, hint]) => ({ label, hint, checked: model === k, run: () => { remember("model", k); set({ model: k }); box.current?.focus(); } })), "-",
            { title: t("Effort: higher thinks longer and uses more") }, ...EFFORTS.map(([k, label, hint]) => ({ label, hint, checked: effort === k, run: () => { remember("effort", k); set({ effort: k }); box.current?.focus(); } })), "-",
            { label: t("Search online"), hint: web ? t("When it needs to") : t("Off: Claude can’t leave Plak"), icon: Globe, checked: web, run: () => { switchWeb(!web); box.current?.focus(); } },
            { label: t("Helpers"), hint: helpers ? t("Claude calls them on its own") : t("Only when asked"), icon: UsersRound, checked: helpers, run: () => { switchHelpers(!helpers); box.current?.focus(); } },
            { label: t("Claude’s arrow"), hint: pointer ? t("It can show you things on this page") : t("Off: it explains in words"), icon: MousePointer2, checked: pointer, run: () => { switchPointer(!pointer); box.current?.focus(); } }])}>
          {!web && <Icon icon={GlobeOff} size={14} />}
          {MODELS.find((m) => m[0] === model)?.[1]}<span className="effort">{EFFORTS.find((x) => x[0] === effort)?.[1]}</span><Icon icon={ChevronDown} size={14} /></button>}
        {busy && <button key="stop" type="button" className={cx("go stop", open && (text.trim() || shots.length > 0) && "second")} aria-label={t("Stop the reply")} data-tip={t("Stop")} onClick={() => void cancel()}><Square size={12} fill="currentColor" strokeWidth={0} aria-hidden /></button>}
        {busy && !(open && (text.trim() || shots.length))
          ? null
          : text.trim() || shots.length ? <button key="go" type="submit" className="go" aria-label={busy ? t("Add: Claude reads it at the next step") : t("Send")} data-tip={busy ? t("Read at the next step") : t("Send")} data-keys={t("Enter##key")}><Icon icon={busy ? CornerUpRight : ArrowUp} size={18} /></button>
            : !focus && <kbd key="hint" className="hint">/</kbd>}
      </form>
    </section>
  );
}

function Conversation({ chat, busy, status, waiting }: { chat: ChatMessage[]; busy: boolean; status: string; waiting: Waiting[] }) {
  const list = useRef<HTMLDivElement>(null), stick = useRef(true), top = useRef(0), leave = useCallback(() => { stick.current = false; }, []);
  // Un messaggio mandato da qui si vede sempre, anche se si era risaliti a rileggere.
  const mine = chat.reduce((n, m) => n + Number(m.role === "user"), waiting.length), said = useRef(0);
  if (mine > said.current) stick.current = true;
  said.current = mine;
  const ids = [...chat, ...waiting].map((m) => m.id).join();
  useLayoutEffect(() => {
    const el = list.current;
    if (!el) return;
    // Testo, passi che si aprono, immagini che arrivano: la lista li segue fino in fondo, finché non si risale.
    const follow = () => { if (stick.current) { el.scrollTop = el.scrollHeight; top.current = el.scrollTop; } };
    follow();
    const seen = new ResizeObserver(follow);
    for (const c of el.children) seen.observe(c);
    return () => seen.disconnect();
  }, [ids, busy]);
  const moved = (el: HTMLElement) => {
    const at = el.scrollTop, left = el.scrollHeight - at - el.clientHeight;
    if (at < top.current && left > 1) stick.current = false; else if (at !== top.current && left < 40) stick.current = true;
    top.current = at;
  };
  return (
    <div className="talk">
      <div className="bar"><h2>{t("Conversation")}</h2>
        <IconButton small quiet icon={RotateCcw} label={t("New conversation")} onClick={() => void reset()} />
        <IconButton small quiet icon={ChevronDown} label={t("Collapse")} keys="Esc" onClick={() => set({ chatOpen: false })} /></div>
      <div className="list" ref={list} tabIndex={0} aria-label={t("Messages")} role="log" onScroll={(e) => moved(e.currentTarget)}
        onWheel={(e) => { if (e.deltaY < 0 && e.currentTarget.scrollTop > 0) stick.current = false; }}>
        {chat.map((m, i) => <Said key={m.id} m={m} live={busy && i === chat.length - 1} onToggle={leave} />)}
        {busy && chat.at(-1)?.role !== "claude" && <p className="did run"><i className="pulse" />{status}</p>}
        {waiting.map((w) => (
          <article key={w.id} className="user wait">
            <span className="sr">{t("Waiting:")} </span>
            {w.images.length > 0 && <div className="pics">{w.images.map((n) => <img key={n} src={`/api/agent/image/${encodeURIComponent(n)}`} alt={t("Attached image")} />)}</div>}
            {w.text && <div className="words"><p>{cut(w.text, w.tags).map((s, i) => (i % 2 ? <span key={i} className="tag">{s}</span> : s))}</p></div>}
            <div className="foot"><span>{t("Read at the next step")}</span><button type="button" onClick={() => void edit(w)}>{t("Edit##message")}</button></div>
          </article>
        ))}
      </div>
      <AskCard />
    </div>
  );
}

/** Un messaggio. Si ridisegna solo quello che cambia: mentre Claude scrive, gli altri restano fermi. */
const Said = memo(function Said({ m, live, onToggle }: { m: ChatMessage; live: boolean; onToggle: () => void }) {
  return (
    <article className={cx(m.role, live && "live")}>
      <span className="sr">{m.role === "user" ? t("Question") : "Claude"}: </span>
      {m.parts.some((p) => p.kind === "image") && <div className="pics">{m.parts.map((p, i) => p.kind === "image" && <button key={i} type="button" aria-label={t("Enlarge the image")} onClick={() => look(p.url)}><img src={p.url} alt={t("Attached image")} /></button>)}</div>}
      <Told m={m} live={live} onToggle={onToggle} />
      {m.cancelled && <p className="did">{t("Reply stopped")}</p>}
      {m.error && <p className="did error" role="alert"><Icon icon={CircleAlert} size={14} />{m.error}</p>}
    </article>
  );
});

/** Prima ciò che ha fatto, piegato in una riga; poi cosa è nato; poi la risposta. Finché lavora ciò che dice è grigio: diventa nero quando è la risposta. */
function Told({ m, live, onToggle }: { m: ChatMessage; live: boolean; onToggle: () => void }) {
  const { did, born, answer } = divide(m, live);
  // «Ci penso» sta già al posto del primo passo: quando arriva cambiano le parole, non le righe.
  const steps = live && !m.parts.length ? [THINKS] : did;
  return (
    <>
      {steps.length > 0 && <Steps steps={steps} live={live} took={m.took} say={inline} tell={(text) => <Where value={{ project: m.where }}><Prose text={text} /></Where>} onToggle={onToggle} />}
      {born.map((s) => <Stone key={s.id} step={s} />)}
      <Where value={m.role === "claude" ? { project: m.where } : null}>{answer.map((p, k) => <div key={`a${k}`} className={cx("words", live && m.role === "claude" && "going")}><Prose text={p.tags?.length ? cut(p.text, p.tags).map((s, n) => (n % 2 ? `\u2063${s}\u2063` : s)).join("") : live ? p.text.replace(/\[([^\]\n]*)(?:\]\([^)\n]*)?$/, "$1") : p.text} /></div>)}</Where>
    </>
  );
}

/** Il Markdown che Claude usa davvero: paragrafi, titoletti, elenchi, passi numerati, tabelle, grassetto, tasti, codice. */
function Prose({ text }: { text: string }) {
  const lines = text.trim().split("\n"), out: ReactNode[] = [];
  const kind = (l: string) => /^#{1,6}\s/.test(l) ? "h" : /^\s*[-*•]\s+/.test(l) ? "ul" : /^\s*\d+[.)]\s+/.test(l) ? "ol" : /^\s*\|/.test(l) ? "table" : /^\s*(?:[-*_]\s*){3,}$/.test(l) || !l.trim() ? "" : "p";
  for (let i = 0; i < lines.length;) {
    const what = kind(lines[i] as string), from = i++;
    if (!what) continue;
    const next = (k: number) => k < lines.length ? kind(lines[k] as string) : "";
    // Un rigo vuoto tra due voci non spezza l'elenco; i righi rientrati continuano la voce sopra.
    if (what !== "h") while (next(i) === what || ((what === "ul" || what === "ol") && ((!next(i) && next(i + 1) === what) || (/^\s{2,}\S/.test(lines[i] ?? "") && next(i) !== "table")))) i++;
    const own = lines.slice(from, i).filter((l) => l.trim());
    if (what === "h") out.push(<h3 key={from}>{inline((own[0] as string).replace(/^#+\s*/, "").replace(/\*\*/g, ""))}</h3>);
    else if (what === "p") out.push(<p key={from}>{own.map((l, k) => <Fragment key={k}>{k > 0 && <br />}{inline(l)}</Fragment>)}</p>);
    else if (what === "table") {
      const rows = own.filter((l) => !/^[\s|:-]+$/.test(l)).map((l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
      out.push(<div key={from} className="tab"><table><thead><tr>{rows[0]?.map((c, k) => <th key={k}>{inline(c)}</th>)}</tr></thead><tbody>{rows.slice(1).map((r, n) => <tr key={n}>{r.map((c, k) => <td key={k}>{inline(c)}</td>)}</tr>)}</tbody></table></div>);
    } else {
      const items: string[][] = [];
      for (const l of own) if (kind(l) === what && !(items.length && /^\s{2,}/.test(l))) items.push([l.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, "")]); else items.at(-1)?.push(l.replace(/^\s*(?:[-*•]\s+)?/, ""));
      const List = what;
      out.push(<List key={from} {...(what === "ol" && { start: Number.parseInt((own[0] as string).trim(), 10) || 1 })}>{items.map((l, k) => <li key={k}>{l.map((x, n) => <Fragment key={n}>{n > 0 && <br />}{inline(x)}</Fragment>)}</li>)}</List>);
    }
  }
  return <>{out}</>;
}
const isKey = (s: string): boolean => /^(?:[⌘⇧⌥⌃←→↑↓⌫?/+−-]+ ?[A-Z0-9←→↑↓]?|[A-Z]|Space|Enter|Spazio|Invio|Esc|Tab)$/.test(s); // it
const inline = (s: string): ReactNode[] => renamed(s).split(/(\u2063[^\u2063]+\u2063|\[[^\]\n]+\]\((?:https?:\/\/[^\s)]+|plak:[^)\n]+)\)|\*\*[^*]+\*\*|`[^`]+`)/).map((x, i) => {
  if (x.startsWith("\u2063") && x.length > 2) return <span key={i} className="tag">{x.slice(1, -1)}</span>;
  const link = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(x);      // solo pagine web; dove porta si legge passandoci sopra
  if (link) return <a key={i} href={link[2]} target="_blank" rel="noreferrer noopener" title={link[2]}>{link[1]}</a>;
  const jump = /^\[([^\]]+)\]\((plak:[^)]+)\)$/.exec(x);
  if (jump) return <Jump key={i} href={jump[2] as string}>{(jump[1] as string).replace(/\*\*/g, "")}</Jump>;
  if (x.startsWith("**") && x.length > 4) return <b key={i}>{inline(x.slice(2, -2))}</b>;
  if (x.startsWith("`") && x.length > 2) { const k = x.slice(1, -1); return isKey(k) ? <kbd key={i}>{k}</kbd> : <code key={i}>{k}</code>; }
  const bits = cutTimes(x);
  return bits.length > 1 ? <Fragment key={i}>{bits.map((t, n) => (n % 2 ? <Jump key={n} bare href={`plak:${t}`}>{t}</Jump> : t))}</Fragment> : x;
});
