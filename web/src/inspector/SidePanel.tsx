import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { t } from "../i18n.ts";
import { set, trackById, useStore } from "../state/store.ts";
import { useLast } from "../ui/hooks.ts";
import { IconButton } from "../ui/ui.tsx";
import { AddPanel, InstrumentPanel } from "./Instruments.tsx";
import { HistoryPanel } from "./History.tsx";
import { MasterPanel } from "./Master.tsx";
import { TrackPanel } from "./TrackPanel.tsx";
import "../styles/panel.css";

/** Una cosa per volta: a destra c'è solo ciò che riguarda la selezione. Su telefono è un foglio dal basso. */
export default function SidePanel({ narrow }: { narrow: boolean }) {
  const now = useStore((s) => s.panel), project = useStore((s) => s.project), picked = useStore((s) => s.track);
  // Mentre esce il pannello mostra ancora ciò che mostrava.
  const [panel, id] = useLast([now, picked] as const, now !== null);
  const track = trackById(project, id);
  if (!project) return null;
  if (panel === "track") return track ? <TrackPanel key={track.id} t={track} narrow={narrow} /> : null;
  if (panel === "instrument" && track) return <InstrumentPanel key={track.id} t={track} />;
  if (panel === "master") return <MasterPanel project={project} />;
  if (panel === "add") return <AddPanel project={project} />;
  if (panel === "history") return <HistoryPanel project={project} />;
  return null;
}

export function Side({ title, label, children, color, foot, onClose }: { title: ReactNode; label: string; children: ReactNode; color?: string; foot?: ReactNode; onClose?: () => void }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => { if (ref.current) ref.current.scrollTop = 0; }, []);
  return (
    <aside className="side" ref={ref} aria-label={label} style={color ? ({ "--c": color } as React.CSSProperties) : undefined}>
      <div className="shead">{title}<IconButton small quiet icon={X} label={t("Close")} keys="Esc" onClick={onClose ?? (() => set({ panel: null, track: null }))} /></div>
      <div className="sbody">{children}</div>
      {foot && <div className="sfoot">{foot}</div>}
    </aside>
  );
}
