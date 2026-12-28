import { Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Dock } from "../chat/Dock.tsx";
import { useDrop } from "../home/files.ts";
import { t } from "../i18n.ts";
import { openProject } from "../state/sync.ts";
import { set, useStore } from "../state/store.ts";
import { Roll, Timeline } from "../timeline/Timeline.tsx";
import { Guard, piece } from "../ui/lazy.tsx";
import { cx } from "../ui/ui.tsx";
import { useLast, useNarrow, useStay } from "../ui/hooks.ts";
import { DRAWER, EASE, still } from "../ui/motion.ts";
import { Quota } from "./Quota.tsx";
import { TopBar } from "./TopBar.tsx";
import "../styles/studio.css";

const SidePanel = piece(() => import("../inspector/SidePanel.tsx"));
const stay = () => {};

export default function Studio() {
  const narrow = useNarrow();
  const project = useStore((s) => s.project);
  const error = useStore((s) => s.projectError);
  const over = useDrop(stay);
  // Il pannello si scarica appena la pagina è ferma, così al primo clic c'è già.
  useEffect(() => { const timer = setTimeout(() => { SidePanel.preload(); Roll.preload(); }, 300); return () => clearTimeout(timer); }, []);

  if (error) {
    return (
      <main className="lost">
        <h1>{t("Project not found")}</h1>
        <p className="dim">{t("{error}. It may have been deleted from another window.", { error })}</p>
        <button type="button" className="btn main" onClick={() => void openProject(null)}>{t("Back to projects")}</button>
      </main>
    );
  }
  return (
    <div className="studio">
      <TopBar narrow={narrow} />
      <main className="stage">
        {project ? <Timeline narrow={narrow} /> : <Skeleton />}
        <Aura />
        <Dock />
        <Quota />
        {over && project && <div className="dropping">{t(over === "image" ? "Drop the image: Claude will see it" : "Drop the file to add it as a new track")}</div>}
      </main>
      <Wing narrow={narrow} />
    </div>
  );
}

/**
 * Il posto del pannello a destra (su telefono, foglio dal basso). La timeline prende subito la larghezza nuova, una volta sola:
 * poi si muovono solo `transform`, il pannello che scorre e la riga di Claude che lo segue.
 */
function Wing({ narrow }: { narrow: boolean }) {
  const panel = useStore((s) => (s.project ? s.panel : null)), open = panel !== null, stay = useStay(open, 300), shown = useLast(panel, open);
  const ref = useRef<HTMLDivElement>(null);
  // A pannello già aperto cambia solo il contenuto: dentro a uno strumento da destra, indietro da sinistra, altrimenti in dissolvenza.
  const track = useStore((s) => s.track), what = panel && (panel === "track" || panel === "instrument" ? `${panel}:${track}` : panel), was = useRef(what), way = useRef<string | undefined>(undefined);
  if (what !== was.current) {
    way.current = !was.current || !what ? undefined : was.current.startsWith("track") && panel === "instrument" ? "in" : was.current.startsWith("instrument") && panel === "track" ? "out" : "side";
    was.current = what;
  }
  useLayoutEffect(() => {
    // La riga di Claude e gli avvisi stanno al centro dello spazio rimasto: scorrono insieme al pannello.
    const el = ref.current, along = [...document.querySelectorAll<HTMLElement>(".dock, .toasts, .offline")];
    if (!el || el.hasAttribute("data-open") === open) return;
    const mid = (e: HTMLElement) => { const r = e.getBoundingClientRect(); return r.x + r.width / 2; };
    const from = along.map(mid);            // dove si vedono adesso, anche a metà di un altro movimento
    for (const e of along) for (const a of e.getAnimations()) if (a.id === "wing") a.cancel();
    el.toggleAttribute("data-open", open);
    (el.firstElementChild as HTMLElement).inert = !open;
    if (still.matches) return;
    along.forEach((e, i) => {
      const by = (from[i] as number) - mid(e);
      if (by) e.animate([{ translate: `${by}px` }, { translate: "0px" }], { id: "wing", duration: open ? 320 : 240, easing: open ? DRAWER : EASE });
    });
  });
  return (
    <div className="wing" ref={ref} data-way={way.current}><div className="leaf">
      {stay && <Guard key={shown} onClose={() => set({ panel: null })}><Suspense fallback={<aside className="side" />}><SidePanel narrow={narrow} /></Suspense></Guard>}
    </div></div>
  );
}

/** Acceso finché Claude lavora: dalla chat qui sotto, o da fuori (Claude Code) per qualche secondo a ogni modifica. */
function Aura() {
  const busy = useStore((s) => s.chatBusy), at = useStore((s) => s.aiAt);
  const [near, setNear] = useState(false);
  useEffect(() => { if (!at) return; setNear(true); const timer = setTimeout(() => setNear(false), 3500); return () => clearTimeout(timer); }, [at]);
  return <div className={cx("aura", (busy || near) && "on")} aria-hidden />;
}

function Skeleton() {
  return (
    <div className="skeleton" aria-busy="true" aria-label={t("Opening the project")}>
      {Array.from({ length: 6 }, (_, i) => <div key={i} style={{ animationDelay: `${i * 60}ms` }}><i /><b /></div>)}
    </div>
  );
}
