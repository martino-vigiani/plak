/** L'albero delle strade, messo in righe e colonne come il grafico di git: il tempo scende. */
import type { HistoryEntry, Road } from "../state/api.ts";

export interface Row {
  key: string; road: Road; col: number;
  /** assente sulla riga da cui la strada comincia */
  step?: HistoryEntry;
  /** quante modifiche sono applicate arrivati qui */
  at: number;
  /** il punto in cui si trova adesso la sua strada */
  tip: boolean;
}
export interface Line { road: string; col: number; from: number; to: number; /** da dove si stacca */ off?: { row: number; col: number } }

/** `open` dice di quali strade mostrare le modifiche; delle altre resta il nome. */
export function layTree(roads: Road[], current: string, open: (id: string) => boolean): { rows: Row[]; lines: Line[]; cols: number } {
  const known = new Map(roads.map((r) => [r.id, r]));
  const items = roads.flatMap((road, order) => {
    const t0 = road.parent && known.has(road.parent.id) ? road.parent.time : Number.NEGATIVE_INFINITY, done = road.steps.filter((s) => !s.undone);
    const shown = open(road.id), list: { row: Row; time: number; order: number }[] = [{ row: { key: road.id, road, col: 0, at: 0, tip: !done.length || !shown }, time: t0, order }];
    // Una modifica spostata qui è più vecchia della strada stessa: sta comunque sotto il suo inizio.
    if (shown) done.forEach((step, i) => list.push({ row: { key: `${road.id}.${step.revision}`, road, col: 0, step, at: i + 1, tip: i === done.length - 1 }, time: Math.max(t0, step.time), order }));
    // Le annullate si vedono solo sulla strada in cui si è, in fondo: ci si può ancora tornare.
    if (road.id === current) road.steps.filter((s) => s.undone).forEach((step, i) => list.push({ row: { key: `${road.id}.${step.revision}`, road, col: 0, step, at: done.length + i + 1, tip: false }, time: Number.POSITIVE_INFINITY, order }));
    return list;
  });
  const rows = items.map((x, i) => ({ ...x, i })).sort((a, b) => (a.time === b.time ? a.order - b.order || a.i - b.i : a.time - b.time)).map((x) => x.row);

  const busy: [number, number][][] = [], lines: Line[] = [];
  for (const road of roads.toSorted((a, b) => rows.findIndex((r) => r.road === a) - rows.findIndex((r) => r.road === b))) {
    const own = rows.flatMap((r, i) => (r.road === road ? [i] : [])), from = own[0] as number, to = own.at(-1) as number;
    let off: Line["off"];
    if (road.parent && known.has(road.parent.id)) {
      const { id, revision } = road.parent;
      // Se quel punto non è più nello storico, ci si stacca dall'ultimo prima.
      const row = rows.findLastIndex((r, i) => i < from && r.road.id === id && !r.step?.undone && (r.step?.revision ?? 0) <= revision);
      off = { row, col: rows[row]?.col ?? 0 };
    }
    const first = off ? off.row : from;
    let col = off ? off.col + 1 : 0;
    while (busy[col]?.some(([a, b]) => first <= b && to >= a)) col++;
    (busy[col] ??= []).push([first, to]);
    for (const i of own) (rows[i] as Row).col = col;
    lines.push({ road: road.id, col, from, to, off });
  }
  return { rows, lines, cols: busy.length };
}
