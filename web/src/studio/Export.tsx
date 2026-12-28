import { Check } from "lucide-react";
import { useRef, useState, type RefObject } from "react";
import { clock, num } from "../model/format.ts";
import { api, exported } from "../state/api.ts";
import { run } from "../state/actions.ts";
import { get, oops, set, useStore } from "../state/store.ts";
import { Popover } from "../ui/Popover.tsx";
import { Icon, Seg } from "../ui/ui.tsx";

const FORMATS = [["m4a", "M4A", "leggero, per telefono e messaggi"], ["mp3", "MP3", "va ovunque"], ["wav24", "WAV", "qualità piena, per lavorarci"], ["flac", "FLAC", "qualità piena, pesa la metà"]] as const;
const LOUD = [["", "Com'è"], ["-14", "Per lo streaming"], ["-9", "Forte"]] as const;

export function ExportPopover({ anchor, anchorless }: { anchor?: RefObject<HTMLElement | null>; anchorless?: boolean }) {
  const open = useStore((s) => s.dialog === "export");
  const none = useRef<HTMLSpanElement>(null);
  return <>{anchorless && <span ref={none} />}<Popover anchor={anchor ?? none} open={open} onClose={() => set((s) => (s.dialog === "export" ? { dialog: null } : {}))} label="Esporta" width={312}><Form /></Popover></>;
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
            <p className="done"><Icon icon={Check} size={18} /><span><b>Pronto</b><small className="dim">{list.length > 1 ? `${list.length} file` : name}</small></span></p>
            {name && <button type="button" autoFocus className="btn main wide" onClick={() => void api.reveal(name).catch(oops)}>Mostra nel Finder</button>}
            {name && list.length === 1 && <a className="btn line wide" href={api.exportUrl(name)} download={name}>Scarica una copia</a>}
            <button type="button" className="btn wide" onClick={() => setId(null)}>Esporta ancora</button>
          </>
        ) : (
          <>
            <p><b>{job.message || "Preparo il file"}</b></p>
            <div className="wire" role="progressbar" aria-valuenow={Math.round(job.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Esportazione"><i style={{ transform: `scaleX(${job.progress})` }} /></div>
            <p className="dim">Si può continuare a lavorare: il file arriva lo stesso.</p>
            <button type="button" className="btn line wide" onClick={() => void api.cancelJob(job.id).then(() => setId(null), oops)}>Interrompi</button>
          </>
        )}
      </div>
    );
  }
  return (
    <form className="export" onSubmit={(e) => { e.preventDefault(); void go(); }}>
      <fieldset><legend>Formato</legend>
        <Seg>{FORMATS.map(([k, n]) => <label key={k}><input type="radio" name="f" checked={format === k} onChange={() => setFormat(k)} />{n}</label>)}</Seg>
        <small className="dim">{FORMATS.find((f) => f[0] === format)?.[2]}</small>
      </fieldset>
      {loop && <fieldset><legend>Quale parte</legend>
        <Seg>
          <label><input type="radio" name="p" checked={part === "all"} onChange={() => setPart("all")} />Tutto, {clock(duration)}</label>
          <label><input type="radio" name="p" checked={part === "loop"} onChange={() => setPart("loop")} />Il loop, {clock(loop.end - loop.start)}</label>
        </Seg></fieldset>}
      <fieldset><legend>Volume finale</legend>
        <Seg>{LOUD.map(([k, n]) => <label key={k}><input type="radio" name="l" checked={lufs === k} onChange={() => setLufs(k)} />{n}</label>)}</Seg>
        <small className="dim">{lufs ? `Portato a ${num(Number(lufs))} LUFS` : "Lo stesso volume che si sente qui"}</small>
      </fieldset>
      <label className="switch"><span>Tracce separate<small className="dim" style={{ display: "block" }}>Un file per ogni traccia</small></span><input type="checkbox" role="switch" checked={stems} onChange={(e) => setStems(e.target.checked)} /></label>
      {job?.status === "error" && <p role="alert">Non riuscito: {job.error}</p>}
      <button type="submit" className="btn main wide">Esporta</button>
    </form>
  );
}
