import { useEffect, useRef, useState } from "react";
import { player } from "../audio/player.ts";
import { dbText, dbToPos, num, posToDb } from "../model/format.ts";
import { api, type Listening } from "../state/api.ts";
import { get, useStore } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import type { Project } from "../types.ts";
import { view } from "../timeline/view.ts";
import { Slider } from "../ui/ui.tsx";
import { Effects, Value } from "./Effects.tsx";
import { Findings, Fix, useFixes } from "./Findings.tsx";
import { Side } from "./SidePanel.tsx";

export function MasterPanel({ project }: { project: Project }) {
  const top = dbToPos(project.master.gainDb);
  return (
    <Side label="Volume generale" title={<h2>Volume generale</h2>}>
      <Live />
      <div className="ctl"><div className="lab"><b>Volume</b><Value id="master.gain" v={top} text={(v) => dbText(posToDb(v))} /></div>
        <Slider id="master.gain" label="Volume generale" value={top} min={0} max={1} reset={0.8} mark={0.8} text={(v) => dbText(posToDb(v))} onLive={(v) => player.engine?.setMasterGain(posToDb(v))}
          onCommit={(v) => void commit([{ op: "master.update", patch: { gainDb: Math.round(posToDb(v) * 100) / 100 } }], "Volume generale")} /></div>
      <Loudness project={project} />
      <Effects target="master" list={project.master.effects} />
      <label className="switch"><span><b>Protezione dai picchi</b><small className="dim" style={{ display: "block" }}>Niente distorsioni, anche a volume alto</small></span>
        <input type="checkbox" role="switch" checked={project.master.limiter} onChange={(e) => void commit([{ op: "master.update", patch: { limiter: e.target.checked } }], e.target.checked ? "Protezione accesa" : "Protezione spenta")} /></label>
    </Side>
  );
}

/** Lo spettro di ciò che esce, dal vivo. */
function Live() {
  const ref = useRef<HTMLCanvasElement>(null), dark = useStore((s) => s.dark);
  useEffect(() => {
    const el = ref.current, c = el?.getContext("2d");
    if (!el || !c) return;
    const N = 48, now = new Float32Array(N), shown = new Float32Array(N), d = Math.min(3, devicePixelRatio || 1), w = el.clientWidth, h = el.clientHeight;
    el.width = w * d; el.height = h * d;
    const ink = getComputedStyle(el).color;
    return view.tick(() => {
      if (player.playing) player.engine?.spectrum(now); else now.fill(0);
      c.setTransform(d, 0, 0, d, 0, 0);
      c.clearRect(0, 0, w, h);
      c.fillStyle = ink;
      const s = w / N;
      for (let i = 0; i < N; i++) {
        const v = Math.min(1, now[i] as number);
        shown[i] = v > (shown[i] as number) ? v : Math.max(v, (shown[i] as number) - 0.025);
        const hh = Math.max(1.5, (shown[i] as number) * h);
        c.globalAlpha = (shown[i] as number) > 0.01 ? 1 : 0.25;
        c.beginPath(); c.roundRect(i * s, h - hh, s - 2, hh, 1.5); c.fill();
      }
    });
  }, [dark]);
  return <canvas ref={ref} className="spectrum" aria-hidden />;
}

function Loudness({ project }: { project: Project }) {
  const [m, setM] = useState<{ r: Listening; rev: number } | null>(null), [busy, setBusy] = useState(false), [bad, setBad] = useState<string | null>(null);
  const measure = async () => {
    setBusy(true); setBad(null);
    // La misura parla del brano com'era quando è partita.
    const rev = get().project?.revision ?? project.revision;
    try { setM({ r: await api.listen(project.id), rev }); } catch (e) { setBad((e as Error).message); }
    setBusy(false);
  };
  return (
    <div className="loud">
      {m ? <Report key={m.rev} r={m.r} rev={m.rev} now={project.revision} busy={busy} again={() => void measure()} />
        : <><div className="lab"><b>Quanto suona forte</b></div><Gauge lufs={null} /></>}
      {bad && <p role="alert">{bad}</p>}
      {!m && <button type="button" className="btn line wide" disabled={busy || !project.tracks.length} onClick={() => void measure()}>{busy ? "Ascolto tutto il brano" : "Misura il brano"}</button>}
    </div>
  );
}

function Report({ r, rev, now, busy, again }: { r: Listening; rev: number; now: number; busy: boolean; again: () => void }) {
  const fixes = useFixes(rev, now), { lufs, truePeakDb: peak } = r.metrics;
  const say = lufs === null ? "Qui non si sente niente." : lufs < -18 ? "Piano: accanto ad altri brani sembrerà debole." : lufs < -11.5 ? "Giusto: suona come i brani in streaming." : lufs < -8 ? "Forte: lo streaming lo abbasserà un po'." : "Molto forte: la dinamica ne risente.";
  // Del volume si parla già qui sopra: il suo rimedio sta accanto.
  const level = r.findings.find((f) => f.code === "quiet" || f.code === "loud"), rest = r.findings.filter((f) => f !== level);
  const changed = fixes.stale || fixes.done.length > 0;
  return (
    <>
      <div className="lab"><b>Quanto suona forte</b>{lufs !== null && <span className="val num">{num(lufs)} LUFS</span>}</div>
      <Gauge lufs={lufs} />
      <p>{say}{peak !== null && <> Picco a <span className="num">{num(peak)} dB</span>{peak > 0 ? ", oltre il limite." : peak > -0.8 ? ", al limite." : "."}</>}</p>
      {level && <div className="row2"><Fix f={level} fixes={fixes} /></div>}
      <Findings list={rest} fixes={fixes} />
      {!r.findings.length && lufs !== null && <p className="dim">Nessun difetto da segnalare.</p>}
      {changed && <button type="button" className="btn wide" disabled={busy} onClick={again}>{busy ? "Ascolto tutto il brano" : fixes.stale ? "Il brano è cambiato: misura di nuovo" : "Misura di nuovo"}</button>}
    </>
  );
}

/** Scala da −24 a −6 LUFS; le piattaforme portano tutto attorno a −14. */
function Gauge({ lufs }: { lufs: number | null }) {
  return (
    <>
      <div className="gauge" aria-hidden><i className="ok" />{lufs !== null && <span style={{ transform: `translateX(${Math.max(0, Math.min(1, (lufs + 24) / 18)) * 100}%)` }}><b /></span>}</div>
      <div className="ends" aria-hidden><span>Piano</span><span>Giusto</span><span>Forte</span></div>
    </>
  );
}
