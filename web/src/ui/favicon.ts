/** L'icona della scheda: le barre di sempre, con un puntino blu mentre Claude lavora; una spunta quando ha finito. */
export type Badge = "work" | "done" | "error" | null;
const STYLE = "<style>.b{fill:#0a0a0a}.f{fill:#fff}.s{stroke:#fff}.d{fill:#2f7bff}@media (prefers-color-scheme:dark){.b{fill:#f2f2f2}.f{fill:#0b0b0b}.s{stroke:#0b0b0b}.d{fill:#5b9dff}}</style>";
const BARS = '<g class="f"><rect x="6.5" y="13" width="3" height="6" rx="1.5"/><rect x="11.5" y="8" width="3" height="16" rx="1.5"/><rect x="16.5" y="11" width="3" height="10" rx="1.5"/><rect x="21.5" y="5.5" width="3" height="21" rx="1.5"/></g>';
const BOX = '<rect class="b" width="32" height="32" rx="9"/>';
const SIGNS = {
  // Il puntino è staccato dal resto: a 16 px si legge solo così.
  work: `<mask id="m"><path fill="#fff" d="M0 0h32v32H0z"/><circle cx="25" cy="25" r="9.5"/></mask><g mask="url(#m)">${BOX}${BARS}</g><circle class="d" cx="25" cy="25" r="7"/>`,
  done: `${BOX}<path class="s" fill="none" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" d="m8.5 16.8 5 5L23.5 11"/>`,
  error: `${BOX}<path class="s" stroke-width="4" stroke-linecap="round" d="M16 8.5v8.5M16 23.4v.1"/>`,
};
export function setBadge(b: Badge): void {
  const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
  if (link) link.href = b ? `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">${STYLE}${SIGNS[b]}</svg>`)}` : "/icon.svg";
}
