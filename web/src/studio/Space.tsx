import { X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { t } from "../i18n.ts";
import { bytes, num } from "../model/format.ts";
import { active } from "../model/work.ts";
import { api, type Disk, type Model } from "../state/api.ts";
import { useStore } from "../state/store.ts";
import type { Job } from "../types.ts";
import { useModal } from "../ui/hooks.ts";
import { cx, IconButton } from "../ui/ui.tsx";

const CLEAN = "clean", TRASH = "trash";

/** What Plak keeps on this Mac, and what can go: work files, trash, models. `models`: opened to download the optional one, which is at the end. */
export default function Space({ models: straight }: { models: boolean }) {
  const { ref, onClose } = useModal(straight ? "models" : "space"), last = useRef<HTMLUListElement>(null);
  const [disk, setDisk] = useState<Disk | null>(null), [models, setModels] = useState<Model[] | null>(null), [error, setError] = useState("");
  // Whoever is asked “sure?”, and whoever is being freed right now.
  const [sure, setSure] = useState(""), [busy, setBusy] = useState("");
  const jobs = useStore((s) => s.jobs), working = Object.values(jobs).some(active);
  const load = useCallback(() => Promise.all([api.disk().then(setDisk), api.models().then(setModels)]).catch((e: Error) => setError(e.message)), []);
  useEffect(() => { void load(); }, [load, working]);
  // Any job may be downloading a model, an import too: while one runs the numbers move.
  useEffect(() => {
    if (!working) return;
    const id = setInterval(() => void api.models().then(setModels, () => {}), 1000);
    return () => clearInterval(id);
  }, [working]);
  const shown = !!disk && !!models;
  useEffect(() => {
    if (!straight || !shown) return;
    last.current?.scrollIntoView({ block: "end" });
    last.current?.querySelector("button")?.focus({ preventScroll: true });
  }, [straight, shown]);
  const free = (id: string, how: () => Promise<unknown>) => {
    setSure(""); setBusy(id); setError("");
    void how().catch((e: Error) => setError(e.message)).then(load).then(() => setBusy(""));
  };
  const parts = disk && split(disk), total = parts?.reduce((s, x) => s + x.size, 0) ?? 0, loose = disk ? Object.values(disk.liberabili).reduce((s, n) => s + n, 0) : 0;
  const row = (m: Model) => <ModelRow key={m.id} m={m} job={mine(jobs, m.id)} sure={sure === m.id} ask={(on) => setSure(on ? m.id : "")} wait={!!busy || working} busy={busy === m.id}
    get={() => { setError(""); void api.job("models.get", null, { model: m.id }).then(load, (e: Error) => setError(e.message)); }} drop={() => free(m.id, () => api.dropModel(m.id))} />;
  return (
    <dialog ref={ref} className="kit space" data-yours="" aria-labelledby="space-t" {...{ closedby: "any" }} onClose={onClose}>
      <div className="dhead"><h1 id="space-t">{t("Disk space")}</h1><IconButton icon={X} label={t("Close")} onClick={() => ref.current?.close()} /></div>
      <div className="tbody" aria-busy={!disk && !error}>
        {error && <p className="note" role="alert">{error}</p>}
        {disk && parts && <section aria-label={t("What takes space")}>
          <p className="total"><b className="num">{bytes(total)}</b><span className="num">{t("{size} free on this Mac", { size: bytes(disk.liberi) })}</span></p>
          <div className="stack" aria-hidden>{parts.map((x) => <i key={x.id} data-part={x.id} style={{ flexGrow: x.size }} />)}</div>
          <ul>{parts.map((x) => (
            <li key={x.id}>
              <i className="key" data-part={x.id} aria-hidden />
              <div className="what"><b>{x.name}</b>{sure === x.id ? <p>{t("What is in the trash can’t be brought back after this.")}</p> : x.what && <p>{x.what}</p>}</div>
              {sure === x.id ? <Sure yes={t("Empty")} no={() => setSure("")} go={() => free(TRASH, api.emptyTrash)} /> : <>
                {x.id === TRASH && x.size > 0 && <button type="button" className="btn line" disabled={!!busy} onClick={() => setSure(TRASH)}>{t(busy === TRASH ? "Emptying…" : "Empty")}</button>}
                {x.id === CLEAN && loose >= 1e6 && <button type="button" className="btn line" disabled={!!busy} onClick={() => free(CLEAN, api.cleanDisk)}>{busy === CLEAN ? t("Freeing…") : t("Free up {size}", { size: bytes(loose) })}</button>}
                <span className="num size">{bytes(x.size)}</span>
              </>}
            </li>))}</ul>
        </section>}
        {models && <section aria-labelledby="models-t">
          <h2 id="models-t">{t("Models")}</h2>
          <p className="lead">{t("Each one downloads by itself the first time it is needed. Removing one frees its space until then.")}</p>
          <ul>{models.filter((m) => !m.optional).map(row)}</ul>
          <p className="lead">{t("This one is optional: it downloads only if you ask. Everything else works without it.")}</p>
          <ul ref={last}>{models.filter((m) => m.optional).map(row)}</ul>
        </section>}
      </div>
    </dialog>
  );
}

function Sure({ yes, no, go }: { yes: string; no: () => void; go: () => void }) {
  return <><button type="button" className="btn" autoFocus onClick={no}>{t("Cancel")}</button><button type="button" className="btn main" onClick={go}>{yes}</button></>;
}

function ModelRow({ m, job, sure, ask, wait, busy, get, drop }: { m: Model; job?: Job; sure: boolean; ask: (on: boolean) => void; wait: boolean; busy: boolean; get: () => void; drop: () => void }) {
  const on = job && active(job), coming = m.state === "arriving", part = coming && m.total ? m.got / m.total : 0;
  const how = { got: bytes(m.got), total: bytes(m.total) };
  const text = sure ? t(m.optional ? "To have it back you download it again from here: {size}." : "It downloads again when it is needed: {size}.", { size: bytes(m.download) })
    : coming ? (!m.total ? t("Preparing…") : part >= 1 ? t("Downloaded, getting it ready…") : t("{got} of {total}", how))
      : on ? t("Waiting its turn")
        : job?.status === "error" ? job.error ?? t("The download failed")
          : m.state === "missing" && m.got ? t("Stopped at {got} of {total}", how) : m.what;
  return (
    <li>
      <div className="what">
        <b>{m.name}</b>
        <p className={cx(coming && "num")} role={job?.status === "error" && !sure ? "alert" : undefined}>{text}</p>
        {coming && <div className="load" role="progressbar" aria-label={m.name} aria-valuemin={0} aria-valuemax={100} aria-valuenow={m.total ? Math.round(part * 100) : undefined}><i style={{ transform: `scaleX(${part})` }} /></div>}
      </div>
      {sure ? <Sure yes={t("Remove")} no={() => ask(false)} go={drop} />
        : on ? <button type="button" className="btn" aria-label={t("Stop downloading {name}", { name: m.name })} onClick={() => void api.cancelJob(job.id).catch(() => {})}>{t("Cancel##job")}</button>
          : coming ? <span className="num size">{m.total ? `${num(part * 100, 0)}%` : ""}</span>
            : <>
              {m.removable && (m.state === "ready" || m.got > 0) && <button type="button" className="btn" disabled={wait} aria-label={t("Remove {name}", { name: m.name })} onClick={() => ask(true)}>{t(busy ? "Removing…" : "Remove")}</button>}
              {m.state === "missing" && <button type="button" className="btn line" aria-label={t("Download {name}", { name: m.name })} onClick={get}>{m.got ? t("Resume") : t("Download {size}", { size: bytes(m.download) })}</button>}
              {m.state === "ready" && <span className="num size">{bytes(m.size)}</span>}
            </>}
    </li>
  );
}

/** The last download asked for this model. */
const mine = (jobs: Record<string, Job>, id: string): Job | undefined => Object.values(jobs).filter((j) => j.type === "models.get" && j.params.model === id).sort((a, b) => b.created - a.created)[0];

interface Part { id: string; name: string; what: string; size: number }
/** The server's items, gathered in the few that mean something to whoever reads them. */
function split({ voci: v }: Disk): Part[] {
  const sum = (...names: string[]) => names.reduce((s, n) => s + (v[n] ?? 0), 0);
  return [
    { id: "models", name: t("Models"), what: t("They separate, analyze, and transcribe"), size: sum("modelli") }, // it
    { id: "projects", name: t("Projects"), what: t("Songs with their tracks, saved items, chats, and tools"), size: sum("progetti", "salvati", "conversazioni e registri", "attrezzi") }, // it
    { id: "instruments", name: t("Instruments"), what: t("Piano, strings, organ, and the other sampled sounds"), size: sum("strumenti") }, // it
    { id: "exports", name: t("Exports"), what: "", size: sum("esportazioni") }, // it
    { id: TRASH, name: t("Trash"), what: t("Deleted projects stay here for 7 days"), size: sum("cestino dei progetti") }, // it
    { id: CLEAN, name: t("Work files"), what: t("Plak keeps them small on its own"), size: sum("rese non usate", "altre cache") }, // it
  ].filter((x) => x.size >= 1e6);
}
