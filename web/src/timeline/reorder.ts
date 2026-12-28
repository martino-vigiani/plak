/** Riordina le tracce trascinandone l'intestazione: la riga segue il puntatore, le altre le fanno posto. */
import { flushSync } from "react-dom";
import { moveTrackTo } from "../state/actions.ts";
import type { Track } from "../types.ts";
import { drag, edgeScroll } from "./interact.ts";
import { settled } from "../ui/motion.ts";
import { reduced } from "./view.ts";

const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";

export function pressHead(e: PointerEvent, head: HTMLElement, t: Track): void {
  if (e.button !== 0 || e.ctrlKey || e.pointerType === "touch" || (e.target as Element).closest(".ico, .slide")) return;
  const row = head.closest<HTMLElement>(".row"), box = head.closest<HTMLElement>(".scroller");
  if (!row || !box) return;
  let rows: { el: HTMLElement; top: number; h: number }[] = [], from = 0, to = 0, scroll0 = 0, halt = () => {};
  const point = { x: e.clientX, y: e.clientY };

  const place = () => {
    const me = rows[from] as (typeof rows)[number], end = rows[rows.length - 1] as (typeof rows)[number], top0 = (rows[0] as (typeof rows)[number]).top;
    // Oltre la prima e l'ultima riga si va solo di poco: lì non c'è posto.
    const dy = Math.max(top0 - me.top - 8, Math.min(end.top + end.h - me.top - me.h + 8, point.y - e.clientY + box.scrollTop - scroll0));
    row.style.transform = `translateY(${dy}px)`;
    const top = me.top + dy, bottom = top + me.h;
    to = from;
    rows.forEach((r, i) => {
      const mid = r.top + r.h / 2;
      if (i < from && top < mid) to = Math.min(to, i);
      if (i > from && bottom > mid) to = i;
    });
    rows.forEach((r, i) => { if (i !== from) r.el.style.transform = i >= to && i < from ? `translateY(${me.h}px)` : i <= to && i > from ? `translateY(${-me.h}px)` : ""; });
  };
  const hush = (c: Event) => { c.stopPropagation(); c.preventDefault(); };
  const clear = () => {
    halt();
    setTimeout(() => head.removeEventListener("click", hush, true));
    box.classList.remove("sorting");
    row.classList.remove("held");
    for (const r of rows) r.el.style.transform = "";
  };
  /** Dal punto in cui la riga è stata lasciata al suo posto. */
  const settle = (was: number) => {
    const by = was - row.getBoundingClientRect().top;
    if (!reduced.matches && Math.abs(by) > 1) {
      row.classList.add("landing");
      row.animate([{ transform: `translateY(${by}px)` }, { transform: "none" }], { duration: 180, easing: EASE }).finished.catch(() => {}).finally(() => row.classList.remove("landing"));
    }
  };

  drag(e, head, {
    slack: 5,
    move(m) {
      point.x = m.clientX; point.y = m.clientY;
      if (!rows.length) {
        const top = box.getBoundingClientRect().top - box.scrollTop;
        rows = [...box.querySelectorAll<HTMLElement>("[data-track]")].map((el) => { const r = el.getBoundingClientRect(); return { el, top: r.top - top, h: r.height }; });
        from = rows.findIndex((r) => r.el === row);
        scroll0 = box.scrollTop;
        box.classList.add("sorting");
        row.classList.add("held");
        halt = edgeScroll(head, point, place);
        // Il clic che segue il rilascio non deve aprire il pannello.
        head.addEventListener("click", hush, true);
      }
      place();
    },
    end(moved) {
      if (!moved) return;
      const was = row.getBoundingClientRect().top;
      settled();
      flushSync(() => { clear(); if (to !== from) moveTrackTo(t, to); });
      settle(was);
    },
    cancel() { if (!rows.length) return; const was = row.getBoundingClientRect().top; clear(); settle(was); },
  });
}
