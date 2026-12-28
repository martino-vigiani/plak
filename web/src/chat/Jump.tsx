import { Download, Pause, Play } from "lucide-react";
import { createContext, useContext, type ReactNode } from "react";
import { t } from "../i18n.ts";
import { clock } from "../model/format.ts";
import { MODELS, parseLink, type Link } from "../model/links.ts";
import { goTo, useExcerpt } from "../state/excerpt.ts";
import { set, useStore } from "../state/store.ts";
import { cx } from "../ui/ui.tsx";

/** Di quale progetto parla la risposta che si sta leggendo. `null`: non è una risposta, e i minuti restano parole. */
export const Where = createContext<{ project?: string | undefined } | null>(null);

/** Un punto del brano dentro una risposta: un clic ci porta e lo fa sentire. `bare`: un minuto scritto e basta, senza segno davanti. */
export function Jump({ href, bare, children }: { href: string; bare?: boolean; children: ReactNode }) {
  const at = useContext(Where), link = at && parseLink(href), key = `${at?.project ?? ""}${href}`;
  const on = useExcerpt((s) => !!s.now?.on && s.now.key === key);
  const where = link?.project ?? at?.project;
  const other = useStore((s) => (where && where !== s.projectId ? (s.projects?.find((p) => p.id === where)?.name ?? null) : null));
  const long = useStore((s) => (!where || where === s.projectId ? s.project?.duration : s.projects?.find((p) => p.id === where)?.duration) ?? Infinity);
  const who = useStore((s) => (link ? names(link, (id) => s.project?.tracks.find((x) => x.id === id)?.name ?? (id.startsWith("trk_") ? "" : id)) : ""));
  if (href === MODELS) return <button type="button" className="jump" onClick={() => set({ dialog: "models" })}><Download size={11} aria-hidden /><span className="cut">{children}</span></button>;
  if (!link || (bare && (link.start as number) >= long)) return <>{children}</>;
  const time = link.start === undefined ? "" : link.end === undefined ? t("from {time}", { time: clock(link.start) }) : `${clock(link.start)}–${clock(link.end)}`;
  const tip = [on ? t("Stop") : time ? t("Listen {time}", { time }) : link.track ? t("Show the track") : t("Open the project"), !on && who, !on && other && t("in “{name}”", { name: other })].filter(Boolean).join(" · ");
  return (
    <button type="button" className={cx("jump", on && "on")} data-tip={tip} aria-pressed={link.end !== undefined ? on : undefined} onClick={() => void goTo(link, key, at?.project)}>
      {!bare && time && (on ? <Pause size={10} fill="currentColor" strokeWidth={0} aria-hidden /> : <Play size={10} fill="currentColor" strokeWidth={0} aria-hidden />)}<span className="cut">{children}</span>
    </button>
  );
}
function names(l: Link, name: (id: string) => string): string {
  const list = (l.solo ?? l.without ?? []).map(name).filter(Boolean);
  return list.length ? t(l.solo ? "only {names}" : "without {names}", { names: list.join(", ") }) : "";
}
