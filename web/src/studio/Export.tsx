import { Check } from "lucide-react";
import { useRef, useState, type RefObject } from "react";
import { mark, plural, t } from "../i18n.ts";
import { clock, num } from "../model/format.ts";
import { api, exported } from "../state/api.ts";
import { run } from "../state/actions.ts";
import { get, oops, set, useStore } from "../state/store.ts";
import { Popover } from "../ui/Popover.tsx";
import { Icon, Seg } from "../ui/ui.tsx";

const FORMATS = [["m4a", "M4A", mark("light, for phones and messages")], ["mp3", "MP3", mark("plays anywhere")], ["wav24", "WAV", mark("full quality, for editing")], ["flac", "FLAC", mark("full quality, half the size")]] as const;
const LOUD = [["", mark("As is")], ["-14", mark("For streaming")], ["-9", mark("Loud")]] as const;

export function ExportPopover({ anchor, anchorless }: { anchor?: RefObject<HTMLElement | null>; anchorless?: boolean }) {
  const open = useStore((s) => s.dialog === "export");
  const none = useRef<HTMLSpanElement>(null);
  return <>{anchorless && <span ref={none} />}<Popover anchor={anchor ?? none} open={open} onClose={() => set((s) => (s.dialog === "export" ? { dialog: null } : {}))} label={t("Export")} width={312}><Form /></Popover></>;
}

function Form() {
  const loop = useStore((s) => s.loop), duration = useStore((s) => s.project?.duration ?? 0);
  const [format, setFormat] = useState<string>("m4a"), [part, setPart] = useState("all"), [stems, setStems] = useState(false), [lufs, setLufs] = useState("");
  // Riaprendo il riquadro si ritrova l'esportazione in corso.
  const [id, setId] = useState<string | null>(() => Object.values(get().jobs).find((j) => j.type === "export" && j.projectId === get().projectId && (j.status === "running" || j.status === "queued"))?.id ?? null);
  const job = useStore((s) => (id ? s.jobs[id] : undefined));
  const go = async () => setId(await run("export", {
    format, stems, ...(part === "loop" && loop ? { start: loop.start, end: loop.end } : {}), ...(lufs ? { targetLufs: Number(lufs) } : {}),
  }));

  if (job && job.status !== "error" && job.status !== "cancelled") {
    const list = exported(job.result), name = list[0];
    return (
      <div className="export moved" key={job.status === "done" ? "done" : "run"}>
        {job.status === "done" ? (
          <>
            <p className="done"><Icon icon={Check} size={18} /><span><b>{t("Ready")}</b><small className="dim">{list.length > 1 ? plural(list.length, "{n} file", "{n} files") : name}</small></span></p>
            {name && <button type="button" autoFocus className="btn main wide" onClick={() => void api.reveal(name).catch(oops)}>{t("Show in Finder")}</button>}
            {name && list.length === 1 && <a className="btn line wide" href={api.exportUrl(name)} download={name}>{t("Download a copy")}</a>}
            <button type="button" className="btn wide" onClick={() => setId(null)}>{t("Export again")}</button>
          </>
        ) : (
          <>
            <p><b>{job.message || t("Preparing the file")}</b></p>
            <div className="wire" role="progressbar" aria-valuenow={Math.round(job.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label={t("Export progress")}><i style={{ transform: `scaleX(${job.progress})` }} /></div>
            <p className="dim">{t("Keep working: the file will still arrive.")}</p>
            <button type="button" className="btn line wide" onClick={() => void api.cancelJob(job.id).then(() => setId(null), oops)}>{t("Cancel##job")}</button>
          </>
        )}
      </div>
    );
  }
  return (
    <form className="export" onSubmit={(e) => { e.preventDefault(); void go(); }}>
      <fieldset><legend>{t("Format")}</legend>
        <Seg>{FORMATS.map(([k, n]) => <label key={k}><input type="radio" name="f" checked={format === k} onChange={() => setFormat(k)} />{n}</label>)}</Seg>
        <small className="dim">{t(FORMATS.find((f) => f[0] === format)?.[2] ?? "")}</small>
      </fieldset>
      {loop && <fieldset><legend>{t("Which part")}</legend>
        <Seg>
          <label><input type="radio" name="p" checked={part === "all"} onChange={() => setPart("all")} />{t("All, {time}", { time: clock(duration) })}</label>
          <label><input type="radio" name="p" checked={part === "loop"} onChange={() => setPart("loop")} />{t("Loop, {time}", { time: clock(loop.end - loop.start) })}</label>
        </Seg></fieldset>}
      <fieldset><legend>{t("Final volume")}</legend>
        <Seg>{LOUD.map(([k, n]) => <label key={k}><input type="radio" name="l" checked={lufs === k} onChange={() => setLufs(k)} />{t(n)}</label>)}</Seg>
        <small className="dim">{lufs ? t("Set to {n} LUFS", { n: num(Number(lufs)) }) : t("The same volume you hear here")}</small>
      </fieldset>
      <label className="switch"><span>{t("Separate tracks")}<small className="dim" style={{ display: "block" }}>{t("One file per track")}</small></span><input type="checkbox" role="switch" checked={stems} onChange={(e) => setStems(e.target.checked)} /></label>
      {job?.status === "error" && <p role="alert">{t("Failed: {error}", { error: job.error ?? "" })}</p>}
      <button type="submit" className="btn main wide">{t("Export")}</button>
    </form>
  );
}
