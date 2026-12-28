import { Download, Pause, Play, Printer, X } from "lucide-react";
import { memo, useEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
import { player } from "../audio/player.ts";
import { mark, t } from "../i18n.ts";
import { tone } from "../model/color.ts";
import { api, type Hands, type Sheet as Score } from "../state/api.ts";
import { trackById, useStore } from "../state/store.ts";
import { view } from "../timeline/view.ts";
import { useModal, useNarrow } from "../ui/hooks.ts";
import { Icon, IconButton, Seg } from "../ui/ui.tsx";
import "../styles/sheet.css";

const HANDS: [Hands, string][] = [["both", mark("Both hands")], ["right", mark("Right##hand")], ["left", mark("Left##hand")]];

/** Lo spartito a tutta pagina: segue la musica, e un clic su una nota ci porta il cursore. */
export default function Sheet() {
  const { ref, onClose } = useModal("sheet"), paper = useRef<HTMLDivElement>(null);
  const projectId = useStore((s) => s.projectId), track = useStore((s) => trackById(s.project, s.sheet)), bpm = useStore((s) => s.project?.bpm), dark = useStore((s) => s.dark), playing = useStore((s) => s.playing), narrow = useNarrow();
  const [hands, setHands] = useState<Hands>("both"), [score, setScore] = useState<Score | null>(null), [error, setError] = useState("");
  const id = track?.id, name = track?.name, clips = track?.clips, whole = score ? score.hands : track?.role === "piano" || track?.role === "keys";
  useEffect(() => {
    if (!projectId || !id) return;
    let live = true;
    api.sheet(projectId, id, hands, narrow).then((s) => { if (live) { setScore(s); setError(""); } }, (e: Error) => { if (live) { setScore(null); setError(e.message); } });
    return () => { live = false; };
  }, [projectId, id, name, clips, bpm, hands, narrow]);
  useFollow(paper, score);
  // Frecce e pagina giù scorrono la carta: il fuoco parte da lì, non dalla scelta della mano.
  useEffect(() => paper.current?.focus({ preventScroll: true }), []);

  const jump = (e: React.MouseEvent) => {
    // Nel disegno si toccano solo i segni: fra una nota e l'altra vale la battuta sotto il puntatore, e lì la nota più vicina.
    const mid = (el: Element) => { const r = el.getBoundingClientRect(); return r.x + r.width / 2; };
    const bar = [...(paper.current?.querySelectorAll("g.measure") ?? [])].find((m) => { const r = m.getBoundingClientRect(); return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top - 8 && e.clientY <= r.bottom + 8; });
    if (!bar) return;
    const near = [...bar.querySelectorAll("g.note")].sort((a, b) => Math.abs(mid(a) - e.clientX) - Math.abs(mid(b) - e.clientX))[0];
    const at = near ? score?.notes.find((n) => n[0] === near.id)?.[1] : score?.bars.find((b) => `b${b[0]}` === bar.id)?.[1];
    if (at !== undefined) { player.seek(at); view.reveal(at); view.wake(); }
  };
  return (
    <dialog ref={ref} className="sheet" aria-labelledby="sheet-t" style={{ "--c": track ? tone(track.color, dark).ink : undefined } as CSSProperties}
      onKeyDown={(e) => { if (e.key === " " && !(e.target as Element).closest("button, a")) { e.preventDefault(); player.toggle(); } }}
      onClose={onClose}>
      <header>
        <h1 id="sheet-t" className="cut">{name ?? t("Sheet music")}</h1>
        {whole && <Seg role="radiogroup" aria-label={t("Which hand")}>{HANDS.map(([k, n]) => <label key={k}><input type="radio" name="hand" checked={hands === k} onChange={() => setHands(k)} />{t(n)}</label>)}</Seg>}
        <span className="tools">
          <IconButton icon={playing ? Pause : Play} label={t(playing ? "Pause" : "Play")} keys={t("Space")} onClick={() => player.toggle()} />
          <IconButton icon={Printer} label={t("Print or save as PDF")} disabled={!score} onClick={() => score && print(score)} />
          {projectId && id && score && <a className="ico" href={api.sheetFile(projectId, id, hands)} download aria-label={t("Download as MusicXML")} data-tip={t("Download as MusicXML")}><Icon icon={Download} /></a>}
          <IconButton icon={X} label={t("Close")} onClick={() => ref.current?.close()} />
        </span>
      </header>
      <div className="paper" ref={paper} tabIndex={0} aria-label={t("Sheet music pages")} onClick={jump}>
        {error ? <p className="none" role="alert">{error}</p> : score ? <Pages pages={score.pages} /> : <p className="none dim" role="status">{t(track ? "Writing the sheet music" : "This track is gone")}</p>}
      </div>
    </dialog>
  );
}

const Pages = memo(({ pages }: { pages: string[] }) => <>{pages.map((svg, i) => <div key={i} className="page" role="img" aria-label={t("Page {page} of {total}", { page: i + 1, total: pages.length })} dangerouslySetInnerHTML={{ __html: svg }} />)}</>);

/** Colora le note che suonano, senza passare da React, e tiene in vista il rigo. */
function useFollow(paper: RefObject<HTMLDivElement | null>, score: Score | null): void {
  useEffect(() => {
    const box = paper.current;
    if (!box || !score) return;
    const notes = score.notes.map(([id, a, b]) => ({ el: box.querySelector(`#${id}`), a, b })).filter((n): n is { el: Element; a: number; b: number } => !!n.el).sort((x, y) => x.a - y.a);
    const longest = notes.reduce((m, n) => Math.max(m, n.b - n.a), 0);
    let lit = new Set<Element>(), row: Element | null = null, touched = 0;
    const hold = () => { touched = performance.now(); };
    box.addEventListener("wheel", hold, { passive: true });
    box.addEventListener("touchmove", hold, { passive: true });
    const stop = view.tick((pos, now) => {
      let lo = 0, hi = notes.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if ((notes[m]?.a ?? 0) <= pos) lo = m + 1; else hi = m; }
      const next = new Set<Element>();
      for (let i = lo - 1; i >= 0; i--) { const n = notes[i]; if (!n || n.a < pos - longest) break; if (n.b > pos) next.add(n.el); }
      for (const el of lit) if (!next.has(el)) el.classList.remove("now");
      for (const el of next) if (!lit.has(el)) el.classList.add("now");
      lit = next;
      const system = [...next][0]?.closest("g.system") ?? null;
      // Chi sta scorrendo a mano non viene riportato indietro.
      if (system && system !== row && now - touched > 4000) {
        const r = system.getBoundingClientRect(), b = box.getBoundingClientRect();
        if (r.top < b.top + 12 || r.bottom > b.bottom - 12) box.scrollBy({ top: r.top - b.top - b.height * 0.18, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches || !row ? "auto" : "smooth" });
        row = system;
      }
    });
    return () => { stop(); box.removeEventListener("wheel", hold); box.removeEventListener("touchmove", hold); };
  }, [paper, score]);
}

/** Si stampano solo le pagine, in un foglio a parte: il resto della dashboard non c'entra. */
function print(score: Score): void {
  const f = document.createElement("iframe");
  f.className = "sr";
  f.srcdoc = `<!doctype html><meta charset="utf-8"><title></title><style>@page{size:A4;margin:0}html,body{margin:0}svg{display:block;width:210mm;height:296mm;color:#000;break-after:page}svg:last-child{break-after:auto}</style>${score.pages.join("")}`;
  f.onload = () => {
    const w = f.contentWindow;
    if (!w) return;
    w.document.title = score.title;
    w.addEventListener("afterprint", () => f.remove());
    w.focus();
    w.print();
  };
  document.body.append(f);
}
