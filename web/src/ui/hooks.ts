import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { set, useStore } from "../state/store.ts";
const mq = matchMedia("(max-width: 760px)");
export const useNarrow = (): boolean => useSyncExternalStore((f) => { mq.addEventListener("change", f); return () => mq.removeEventListener("change", f); }, () => mq.matches);

/** Vero finché serve tenere in pagina qualcosa che si sta chiudendo. Se si riapre a metà, l'uscita è già dimenticata. */
export function useStay(open: boolean, ms: number): boolean {
  const [stay, setStay] = useState(open);
  if (open && !stay) setStay(true);
  useEffect(() => { if (open) return; const t = setTimeout(() => setStay(false), ms); return () => clearTimeout(t); }, [open, ms]);
  return open || stay;
}

/** L'ultimo valore pieno: ciò che si chiude mostra ancora quello che c'era. */
export function useLast<T>(value: T, full: boolean): T {
  const kept = useRef(value);
  if (full) kept.current = value;
  return kept.current;
}

/** Una finestra vera (`dialog`): si apre appena montata e resta in pagina il tempo dell'uscita. */
export function useModal(name: NonNullable<ReturnType<typeof useStore.getState>["dialog"]>) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  const onClose = () => { setTimeout(() => { if (!ref.current?.open) set((s) => (s.dialog === name ? { dialog: null, sheet: null } : {})); }, 180); };
  return { ref, onClose };
}
