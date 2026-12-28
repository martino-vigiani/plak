/** Le famiglie di progetti: un brano e le varianti che ne discendono. */
import type { ProjectSummary } from "../types.ts";
import { get } from "./store.ts";

const parentOf = (id: string): string | null => {
  const { projects, project } = get();
  return (projects?.find((p) => p.id === id) ?? (project?.id === id ? project : null))?.parent?.id ?? null;
};
/** Il brano da cui discende, tra quelli che ci sono ancora. */
export function rootOf(id: string): string {
  const seen = new Set([id]);
  for (let up = parentOf(id); up && !seen.has(up) && get().projects?.some((p) => p.id === up); up = parentOf(id)) { seen.add(up); id = up; }
  return id;
}
export const related = (a: string, b: string): boolean => a !== b && rootOf(a) === rootOf(b);

export interface Families { roots: ProjectSummary[]; kids: Map<string, ProjectSummary[]> }
/** Le varianti sotto il loro brano. Una variante senza più madre sta da sola; un brano sale quando si lavora su una sua variante. */
export function families(projects: ProjectSummary[]): Families {
  const known = new Set(projects.map((p) => p.id)), kids = new Map<string, ProjectSummary[]>(), roots: ProjectSummary[] = [];
  for (const p of projects) if (p.parent && known.has(p.parent.id)) kids.set(p.parent.id, [...(kids.get(p.parent.id) ?? []), p]); else roots.push(p);
  for (const l of kids.values()) l.sort((a, b) => (a.parent?.time ?? 0) - (b.parent?.time ?? 0));
  const last = new Map(roots.map((r) => [r.id, Math.max(r.updated, ...below(r.id, kids).map((k) => k.updated))]));
  return { roots: roots.sort((a, b) => (last.get(b.id) as number) - (last.get(a.id) as number)), kids };
}
/** Tutte le varianti che discendono da `id`. */
export const below = (id: string, kids: Families["kids"]): ProjectSummary[] => (kids.get(id) ?? []).flatMap((k) => [k, ...below(k.id, kids)]);
