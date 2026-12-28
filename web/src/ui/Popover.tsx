import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { useLast, useStay } from "./hooks.ts";

/** Riquadro ancorato a un pulsante: si chiude cliccando fuori o con Esc, e il fuoco torna al pulsante. */
export function Popover(p: { anchor: RefObject<HTMLElement | null>; open: boolean; onClose: () => void; label: string; width?: number; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  // Il contenuto resta finché il riquadro è sparito del tutto, o si vedrebbe svuotarsi.
  const stay = useStay(p.open, 160), inside = useLast(p.children, p.open);
  useLayoutEffect(() => {
    const el = ref.current, a = p.anchor.current;
    if (!el) return;
    if (!p.open) { if (el.matches(":popover-open")) el.hidePopover(); return; }
    if (!a) return;
    const place = () => {
      const r = a.getBoundingClientRect(), w = el.offsetWidth;
      const x = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2));
      const up = r.bottom + 8 + el.offsetHeight > innerHeight && r.top - 8 - el.offsetHeight > 0;       // in fondo alla pagina si apre verso l'alto
      el.style.left = `${x}px`; el.style.top = `${up ? r.top - 8 - el.offsetHeight : r.bottom + 8}px`;
      el.style.transformOrigin = `${r.left + r.width / 2 - x}px ${up ? "100%" : "0"}`;
    };
    el.showPopover();
    place();
    el.querySelector<HTMLElement>("[autofocus], input, button")?.focus({ preventScroll: true });
    addEventListener("resize", place);
    return () => removeEventListener("resize", place);
  }, [p.open, p.anchor]);
  return (
    <div ref={ref} popover="auto" className="menu pop" role="dialog" aria-label={p.label} style={{ width: p.width ?? 280, maxWidth: "calc(100vw - 16px)" }}
      onToggle={(e) => { if (e.newState === "closed") p.onClose(); }}>
      {stay && inside}
    </div>
  );
}
