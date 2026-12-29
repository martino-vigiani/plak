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

export interface Families { roots: ProjectSummary[]; kids: Map<string, ProjectSummary[]>; /** the other remixes of the same songs, under the latest one */ tries: Map<string, ProjectSummary[]>; /** the songs under the remix made from them */ songs: Map<string, ProjectSummary[]> }
/** Le varianti sotto il loro brano. Una variante senza più madre sta da sola; un brano sale quando si lavora su una sua variante.
 * A remix keeps under it its other attempts and its songs. A song with variants of its own, or worked on after the remix, stays in the list. */
export function families(projects: ProjectSummary[]): Families {
  const known = new Set(projects.map((p) => p.id)), kids: Families["kids"] = new Map(), tries: Families["tries"] = new Map(), songs: Families["songs"] = new Map(), all: ProjectSummary[] = [];
  for (const p of projects) if (p.parent && known.has(p.parent.id)) kids.set(p.parent.id, [...(kids.get(p.parent.id) ?? []), p]); else all.push(p);
  for (const l of kids.values()) l.sort((a, b) => (a.parent?.time ?? 0) - (b.parent?.time ?? 0));
  const last = new Map(all.map((r) => [r.id, Math.max(r.updated, ...below(r.id, kids).map((k) => k.updated))])), when = (r: ProjectSummary) => last.get(r.id) as number;
  all.sort((a, b) => when(b) - when(a));
  const heads = new Map<string, ProjectSummary>(), under = new Set<string>();
  for (const r of all) {
    // `all` goes from the latest: the first with these songs is the head.
    const made = r.songs?.length ? r.songs.toSorted().join() : "", head = heads.get(made);
    if (made && head) { tries.set(head.id, [...(tries.get(head.id) ?? []), r]); under.add(r.id); } else if (made) heads.set(made, r);
  }
  for (const r of all) {
    if (under.has(r.id)) continue;
    const ids = new Set([r, ...below(r.id, kids)].flatMap((p) => p.songs ?? []));
    const own = all.filter((s) => ids.has(s.id) && s !== r && !under.has(s.id) && !kids.has(s.id) && !s.songs?.length && when(s) <= when(r));
    if (own.length) { songs.set(r.id, own); for (const s of own) under.add(s.id); }
  }
  return { roots: all.filter((r) => !under.has(r.id)), kids, tries, songs };
}
/** Tutte le varianti che discendono da `id`. */
export const below = (id: string, kids: Families["kids"]): ProjectSummary[] => (kids.get(id) ?? []).flatMap((k) => [k, ...below(k.id, kids)]);
