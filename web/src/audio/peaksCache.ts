import { parsePeaks, type Peaks } from "../model/peaks.ts";
import { api } from "../state/api.ts";

const ready = new Map<string, Peaks>();
const asked = new Map<string, number>();
const listeners = new Set<(asset: string) => void>();

/** I picchi se ci sono già; altrimenti li chiede e avvisa quando arrivano. */
export function peaksNow(asset: string): Peaks | null { return ready.get(asset) ?? null; }

export function wantPeaks(projectId: string, asset: string): Peaks | null {
  const hit = ready.get(asset);
  if (hit) return hit;
  const last = asked.get(asset);
  if (last === undefined || (last > 0 && performance.now() > last)) {
    asked.set(asset, 0);
    api.peaks(projectId, asset).then((b) => {
      ready.set(asset, parsePeaks(b));
      for (const f of listeners) f(asset);
    }).catch(() => {
      // Si riprova più tardi: l'asset può essere ancora in scrittura.
      asked.set(asset, performance.now() + 1500);
      setTimeout(() => { for (const f of listeners) f(asset); }, 1600);
    });
  }
  return null;
}
export const onPeaks = (f: (asset: string) => void): (() => void) => { listeners.add(f); return () => listeners.delete(f); };
