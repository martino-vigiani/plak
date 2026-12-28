import { useEffect, useState } from "react";
import { attach, isImage } from "../chat/shots.tsx";
import { t } from "../i18n.ts";
import { run } from "../state/actions.ts";
import { api } from "../state/api.ts";
import { get, oops, toast } from "../state/store.ts";

const AUDIO = /\.(wav|aiff?|flac|mp3|m4a|aac|ogg|opus|wma|mp4|mov|webm|mkv|caf)$/i;

/** Dalla pagina iniziale nasce un progetto; dentro lo studio il file diventa una traccia. */
export async function importFile(file: File): Promise<string | null> {
  if (!file.type.startsWith("audio/") && !file.type.startsWith("video/") && !AUDIO.test(file.name)) {
    toast(t("“{name}” isn’t an audio file", { name: file.name }), { tone: "error" });
    return null;
  }
  try {
    if (file.size > 60e6) toast(t("Uploading “{name}”", { name: file.name }));
    const { path } = await api.upload(file);
    const name = file.name.replace(/\.[^.]+$/, "");
    return await run("import.file", get().projectId ? { path, name, projectId: get().projectId, separate: false } : { path, name });
  } catch (e) { oops(e); return null; }
}
export function chooseFile(done: (id: string | null) => void = () => {}): void {
  const i = document.createElement("input");
  i.type = "file";
  i.accept = "audio/*,video/mp4,video/quicktime,.flac,.opus,.aiff";
  i.onchange = () => { const f = i.files?.[0]; if (f) void importFile(f).then(done); };
  i.click();
}

/** Trascinamento di un file sulla pagina intera. Nello studio le immagini vanno a Claude. */
export function useDrop(done: (id: string | null) => void): false | "audio" | "image" {
  const [over, setOver] = useState<false | "audio" | "image">(false);
  useEffect(() => {
    let depth = 0;
    const has = (e: DragEvent) => e.dataTransfer?.types.includes("Files") ?? false;
    const enter = (e: DragEvent) => { if (has(e)) { e.preventDefault(); depth++; const l = [...(e.dataTransfer?.items ?? [])]; setOver(get().projectId && l.length && l.every(isImage) ? "image" : "audio"); } };
    const leave = (e: DragEvent) => { if (has(e) && --depth <= 0) { depth = 0; setOver(false); } };
    const hold = (e: DragEvent) => { if (has(e)) { e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = "copy"; } };
    const drop = (e: DragEvent) => {
      if (!has(e)) return;
      e.preventDefault(); depth = 0; setOver(false);
      const files = [...(e.dataTransfer?.files ?? [])];
      // Nello studio ogni file è una traccia; dalla pagina iniziale nasce un progetto solo.
      if (!get().projectId && files.length > 1) toast(t("One song at a time: opening “{name}”", { name: String(files[0]?.name) }));
      void (async () => { if (get().projectId && files.some(isImage)) void attach(files.filter(isImage)); for (const f of get().projectId ? files.filter((x) => !isImage(x)) : files.slice(0, 1)) done(await importFile(f)); })();
    };
    addEventListener("dragenter", enter); addEventListener("dragleave", leave); addEventListener("dragover", hold); addEventListener("drop", drop);
    return () => { removeEventListener("dragenter", enter); removeEventListener("dragleave", leave); removeEventListener("dragover", hold); removeEventListener("drop", drop); };
  }, [done]);
  return over;
}
