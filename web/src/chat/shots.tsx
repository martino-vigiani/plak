import { X } from "lucide-react";
import { useRef } from "react";
import { t } from "../i18n.ts";
import { get, set, toast, useStore, type Shot } from "../state/store.ts";
import { useLast, useModal } from "../ui/hooks.ts";
import { useFlow } from "../ui/motion.ts";
import { cx, Icon, IconButton } from "../ui/ui.tsx";

const MOST = 6, EDGE = 2000, HEAVY = 3e6;     // come in server/plak/agent/images.py; oltre 2000 punti Claude non vede di più
let n = 0;
export const isImage = (f: { type: string }): boolean => f.type.startsWith("image/");

const base64 = (b: Blob): Promise<string> => new Promise((ok, no) => {
  const r = new FileReader();
  r.onload = () => ok((r.result as string).split(",")[1] ?? "");
  r.onerror = () => no(r.error);
  r.readAsDataURL(b);
});

/** Così com'è se è già piccola e di un tipo che Claude legge, altrimenti ridotta. */
async function pack(file: File): Promise<Shot> {
  const bitmap = await createImageBitmap(file), k = Math.min(1, EDGE / Math.max(bitmap.width, bitmap.height));
  let blob: Blob = file;
  if (k < 1 || file.size > HEAVY || !/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
    const c = new OffscreenCanvas(Math.max(1, Math.round(bitmap.width * k)), Math.max(1, Math.round(bitmap.height * k)));
    c.getContext("2d")?.drawImage(bitmap, 0, 0, c.width, c.height);
    blob = await c.convertToBlob({ type: "image/webp", quality: 0.92 });
    if (blob.size > HEAVY) blob = await c.convertToBlob({ type: "image/jpeg", quality: 0.85 });
  }
  bitmap.close();
  return { id: `s${++n}`, name: file.name, url: URL.createObjectURL(blob), data: await base64(blob) };
}

/** Mette le immagini nella riga di Claude, pronte per il prossimo messaggio. */
export async function attach(files: File[]): Promise<void> {
  const room = MOST - get().shots.length;
  if (files.length > room) toast(t("Up to {n} images per message", { n: MOST }));
  for (const f of files.slice(0, Math.max(0, room))) {
    try { const shot = await pack(f); set((s) => ({ shots: [...s.shots, shot] })); } catch { toast(t("“{name}” won’t open as an image", { name: f.name }), { tone: "error" }); }
  }
  if (get().chatBusy) set({ chatOpen: true });
  requestAnimationFrame(() => document.querySelector<HTMLElement>("#chiedi")?.focus()); // it
}
export function chooseImages(): void {
  const i = document.createElement("input");
  i.type = "file"; i.accept = "image/*"; i.multiple = true;
  i.onchange = () => { if (i.files?.length) void attach([...i.files]); };
  i.click();
}
export function dropShots(ids: string[] = get().shots.map((s) => s.id)): void {
  for (const s of get().shots) if (ids.includes(s.id)) URL.revokeObjectURL(s.url);
  set((s) => ({ shots: s.shots.filter((x) => !ids.includes(x.id)) }));
}

/** Le miniature sopra a ciò che si scrive. */
export function Shots() {
  const shots = useStore((s) => s.shots), shown = useLast(shots, shots.length > 0), row = useRef<HTMLDivElement>(null);
  useFlow(row, shown.map((s) => s.id).join());
  return (
    <div className={cx("unfold", shots.length > 0 && "open")} inert={!shots.length}><div><div className="shots" ref={row}>
      {shown.map((s, i) => (
        <div key={s.id} data-flow={s.id} className="shot">
          <button type="button" className="see" aria-label={t("Enlarge image {n}", { n: i + 1 })} onClick={() => look(s.url)}><img src={s.url} alt="" /></button>
          <button type="button" className="off" aria-label={t("Remove image {n}", { n: i + 1 })} onClick={() => { dropShots([s.id]); document.querySelector<HTMLElement>("#chiedi")?.focus(); // it
          }}><Icon icon={X} size={12} /></button>
        </div>
      ))}
    </div></div></div>
  );
}

export const look = (url: string): void => set({ dialog: "look", look: url });
export function Look() {
  const { ref, onClose } = useModal("look"), url = useStore((s) => s.look);
  return (
    <dialog ref={ref} className="look" aria-label={t("Image")} {...{ closedby: "any" }} onClose={onClose}>
      {url && <img src={url} alt={t("Attached image")} onClick={() => ref.current?.close()} />}
      <IconButton icon={X} label={t("Close")} onClick={() => ref.current?.close()} />
    </dialog>
  );
}
