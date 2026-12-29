import { Check, ChevronRight, CircleAlert, GitBranch, Globe, Lightbulb } from "lucide-react";
import { useState, type ReactNode } from "react";
import { language, plural, t } from "../i18n.ts";
import { set, useStore, type ChatMessage, type ChatPart, type ChatStep } from "../state/store.ts";
import { cx, Icon } from "../ui/ui.tsx";
import { HelperRow } from "./HelperRow.tsx";

/** The server’s sentences say what it is doing («Leggo le note», "Reading the notes"); here they come after «per», "to". */
const ITALIAN = "Guardo guardare,Analizzo analizzare,Leggo leggere,Modifico modificare,Regolo regolare,Cambio cambiare,Scrivo scrivere,Creo creare,Genero generare,Ascolto ascoltare," // it
  + "Esporto esportare,Chiedo chiedere,Ripasso ripassare,Cerco cercare,Importo importare,Preparo preparare,Riascolto riascoltare,Prendo prendere,Studio studiare,Metto mettere,Riprendo riprendere,Tolgo togliere," // it
  + "Costruisco costruire,Provo provare,Elimino eliminare,Apro aprire,Sposto spostare,Aggiungo aggiungere,Spengo spegnere,Accendo accendere,Taglio tagliare,Ripeto ripetere,Silenzio silenziare,Riaccendo riaccendere,Faccio far," // it
  + "Seleziono selezionare,Accompagno accompagnare,Trascrivo trascrivere,Separo separare,Comando comandare,Ripristino ripristinare,Annullo annullare,Duplico duplicare,Lavoro lavorare,Porto portare,Confronto confrontare," // it
  + "Scelgo scegliere,Sistemo sistemare,Torno tornare"; // it
const ENGLISH = "Checking check,Analyzing analyze,Reading read,Editing edit,Adjusting adjust,Changing change,Writing write,Making make,Generating generate,Listening listen,"
  + "Exporting export,Asking ask,Looking look,Searching search,Importing import,Preparing prepare,Picking pick,Studying study,Bookmarking bookmark,Bringing bring,Removing remove,"
  + "Building build,Testing test,Deleting delete,Suggesting suggest,Noting note,Opening open,Moving move,Adding add,Turning turn,Cutting cut,Repeating repeat,Muting mute,Unmuting unmute,"
  + "Playing play,Pausing pause,Looping loop,Selecting select,Accompanying accompany,Transcribing transcribe,Separating separate,Splitting split,Controlling control,Restoring restore,"
  + "Undoing undo,Duplicating duplicate,Creating create,Cleaning clean,Working work,Comparing compare,Choosing choose,Arranging arrange,Going go,Fixing fix,Trying try,Blending blend,Joining join";
const VERBS: Record<string, string> = Object.fromEntries((language === "it" ? ITALIAN : ENGLISH).split(",").map((p) => p.split(" ") as [string, string]));
/** Quoted names, in the Italian quotes and in the English ones. */
const QUOTED = /«[^»]*»|“[^”]*”/g, QUOTES = /(?:«[^»]*»|“[^”]*”)(?:, (?:«[^»]*»|“[^”]*”))*/, WEB = new Set(["search_web", "read_web_page", "search_youtube", "find_songs"]), OWN = new Set(["custom_tools", "ask_user", ...WEB]);

/** A tool at work: «Uso level_vocals», "Running level_vocals". */
const RUNS = /^(?:Uso|Running) /;
/** «Uso level_vocals» → «level_vocals», anche com'era scritto prima: «Uso l'attrezzo «…»». */
const used = (label: string): string => label.replace(RUNS, "").replace(/^l'attrezzo «(.*)»$/, "$1"); // it

/** Uno strumento che a Claude è mancato: l'ha lasciato scritto nelle proposte. */
const idea = (label: string): string | undefined => ["Propongo uno strumento nuovo:", "Suggesting a new tool:"].find((x) => label.startsWith(x)); // it

interface Row { id: string; name: string; label: string; key: string; n: number; bad: number; state: ChatStep["state"]; what: Set<string>; helper?: ChatStep; /** stays in view, where it happened */ stone?: boolean }
/** Ciò che Claude dice tra un passo e l'altro: sta coi passi, non con la risposta. */
export interface Note { id: string; note: string }
type Said = Extract<ChatPart, { kind: "text" }>;
/** Un messaggio diviso in ciò che ha fatto, in ordine, e la risposta: solo quello che dice dopo l'ultimo passo. */
export function divide(m: ChatMessage, live: boolean): { did: (ChatStep | Note)[]; answer: Said[] } {
  const last = m.parts.findLastIndex((p) => p.kind === "step"), did: (ChatStep | Note)[] = [], answer: Said[] = [];
  m.parts.forEach((p, i) => {
    if (p.kind === "step") did.push(p.step, ...(p.step.inside ?? []).filter((s) => s.made));
    else if (p.kind === "text") { if (i > last) answer.push(p); else did.push({ id: `n${i}`, note: p.text }); }
  });
  // Ha finito su un passo, senza altro da dire: vale l'ultima cosa che ha detto.
  const n = answer.length || live || m.cancelled || m.error ? -1 : did.findLastIndex((x) => "note" in x);
  if (n >= 0) answer.push({ kind: "text", text: (did.splice(n, 1)[0] as Note).note });
  return { did, answer };
}
/** I passi uguali e vicini diventano uno. */
export function rows(steps: (ChatStep | Note)[]): (Row | Note)[] {
  const out: (Row | Note)[] = [];
  for (const s of steps) {
    if ("note" in s) { out.push(s); continue; }
    if (s.helper) { out.push({ id: s.id, name: s.helper, label: s.label, key: s.id, n: 1, bad: Number(s.state === "error"), state: s.state, what: new Set(), helper: s }); continue; }
    if (stands(s)) { out.push({ id: s.id, name: s.name, label: s.label, key: s.id, n: 1, bad: 0, state: s.state, what: new Set(), stone: true }); continue; }
    const key = `${s.name} ${OWN.has(s.name) ? s.label : s.label.replace(QUOTES, "«»")}`, prev = out.at(-1), last = prev && "key" in prev ? prev : undefined, what = s.label.match(QUOTED) ?? [];
    if (last?.key === key) { last.n++; last.bad += Number(s.state === "error"); last.state = s.state; for (const w of what) last.what.add(w); }
    else out.push({ id: s.id, name: s.name, label: s.label, key, n: 1, bad: Number(s.state === "error"), state: s.state, what: new Set(what) });
  }
  return out;
}

function Words({ row }: { row: Row }) {
  const { name, n, what } = row, many = n > 1 && what.size > 1 && !OWN.has(name);
  const label = many ? row.label.replace(QUOTES, t("{n} tracks", { n: what.size })) : row.label;
  const [, first = "", rest = ""] = /^(\S+)(.*)$/s.exec(label) ?? [], verb = VERBS[first], times = n > (many ? what.size : 1) && <small>×{n}</small>;
  const asked = idea(label);
  if (asked) return <><button type="button" className="cut link" data-tip={t("See the idea")} onClick={() => set({ dialog: "ideas" })}>{asked} <b>{label.slice(asked.length + 1)}</b></button>{times}</>;
  if (RUNS.test(label)) return <><span className="cut">{first} <b>{used(label)}</b></span>{times}</>;       // un attrezzo, col suo nome
  if (!name || name === "wait_for_job" || (!verb && name !== "edit_project")) return <><span className="cut">{label}</span>{times}</>;
  return <><span className="cut">{t("Using##step")} <b>{name}</b>{verb ? ` ${t("to##step")} ${verb}${rest}` : `: ${label.charAt(0).toLowerCase()}${label.slice(1)}`}</span>{times}</>;
}

export const THINKS: ChatStep = { id: "", name: "", label: t("Thinking"), state: "run" };
const LIVE = 3;       // quanti se ne vedono mentre Claude lavora
const span = (s: number): string => (s < 60 ? `${Math.max(1, s)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`);
/** Una fila di passi, con ciò che ha detto facendoli. Mentre crescono si vedono gli ultimi; finiti, stanno in una riga che si apre. */
export function Steps({ steps, live, took, say, tell, onToggle }: { steps: (ChatStep | Note)[]; live: boolean; took?: number; say: (text: string) => ReactNode; tell: (text: string) => ReactNode; onToggle: () => void }) {
  const [open, setOpen] = useState(false), list = rows(steps), busy = list.findIndex((r) => "key" in r && r.helper?.state === "run"), plain = list.flatMap((r, i) => ("key" in r && r.stone ? [] : [i])), real = list.filter((r) => "key" in r && !r.stone) as Row[], total = real.reduce((s, r) => s + r.n + (r.helper?.inside?.length ?? 0), 0);
  const from = open || plain.length < 2 ? 0 : live ? Math.min(plain.at(-LIVE) ?? 0, busy < 0 ? Infinity : busy) : list.length;
  const away = list.slice(0, from).reduce((s, r) => s + ("key" in r && !r.stone ? r.n : 0), 0), bad = real.reduce((s, r) => s + r.bad, 0), names = [...new Set(real.filter((r) => !idea(r.label)).map((r) => (RUNS.test(r.label) ? used(r.label) : r.name)))].filter(Boolean);
  const fold = plain.length > 1 && (!live || open || from > 0);
  return (
    <div className={cx("steps", open && "all")}>
      {fold && (
        <button type="button" className="did fold" aria-expanded={open} onClick={() => { onToggle(); setOpen(!open); }}>
          <Icon icon={ChevronRight} size={14} />
          <span className="cut">{live && !open ? (away ? plural(away, "{n} earlier step", "{n} earlier steps") : t("Earlier")) : <>{!live && took ? plural(total, "{n} step in {time}", "{n} steps in {time}", { time: span(took) }) : plural(total, "{n} step", "{n} steps")}<span className="with"> · {names.slice(0, 3).join(", ")}{names.length > 3 && ` ${t("and {n} more", { n: names.length - 3 })}`}</span></>}</span>
          {bad > 0 && !live && <small>{plural(bad, "{n} failed##one", "{n} failed##many")}</small>}
        </button>
      )}
      {/* La fila cresce solo in fondo: il posto fa da chiave, e il primo passo prende quello di «Ci penso». */}
      {list.map((r, i) => "note" in r ? <p key={i} className={cx("did note", i < from && "away")} aria-hidden={i < from || undefined}><span className="cut">{say(r.note.replace(/\s+/g, " "))}</span></p> : r.stone ? <Stone key={r.id} step={steps.find((s) => s.id === r.id) as ChatStep} /> : r.helper ? <HelperRow key={r.id} step={r.helper} away={i < from} span={span} words={(s) => <Words row={rows([s])[0] as Row} />} tell={tell} onToggle={onToggle} /> : (
        <p key={i} className={cx("did", r.state, i < from && "away")} aria-hidden={i < from || undefined} inert={i < from}>
          {r.state === "run" ? <i className="pulse" /> : <Icon icon={r.bad === r.n ? CircleAlert : WEB.has(r.name) ? Globe : idea(r.label) ? Lightbulb : Check} size={14} />}<Words row={r} />{r.bad > 0 && <small>{r.n === 1 ? t("failed##step") : plural(r.bad, "{n} failed##one", "{n} failed##many")}</small>}
        </p>
      ))}
    </div>
  );
}

/** Ciò che resta in vista, nel punto in cui è successo: un fork o un brano nato in questa risposta, e quello che si è risposto a una domanda. */
const stands = (s: ChatStep): boolean => !!s.made || (s.name === "ask_user" && s.state === "done" && !/^(?:Chiedo|Asking you) /.test(s.label)); // it
function Stone({ step }: { step: ChatStep }) {
  const here = useStore((s) => s.projectId), body = <><Icon icon={step.name === "manage_forks" ? GitBranch : Check} size={14} /><span className="cut">{step.label}</span></>;
  return step.made && step.made !== here ? <a className="did stone" href={`#/p/${step.made}`}>{body}</a> : <p className="did stone">{body}</p>;
}
