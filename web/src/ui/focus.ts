/** Porta il fuoco alla riga di Claude; con `text` la riempie. */
export const focusChat = (text?: string): void => {
  const el = document.querySelector<HTMLTextAreaElement>("#chiedi"); // it
  if (!el) { document.querySelector<HTMLElement>(".dock .status")?.click(); return; }     // Claude sta lavorando: si apre la conversazione
  if (text !== undefined) el.dispatchEvent(new CustomEvent("riempi", { detail: text }));
  el.focus();
};
export const reveal = (trackId: string): void => {
  const row = document.querySelector<HTMLElement>(`[data-track="${CSS.escape(trackId)}"]`);
  row?.scrollIntoView({ block: "nearest" });
  row?.querySelector<HTMLElement>(".name")?.focus({ preventScroll: true });
};
