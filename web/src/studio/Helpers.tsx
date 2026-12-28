import { Pencil, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { t } from "../i18n.ts";
import { api, type Helper } from "../state/api.ts";
import { switchHelpers, useStore } from "../state/store.ts";
import { IconButton, Seg } from "../ui/ui.tsx";

const EMPTY: Helper = { name: "", description: "", instructions: "", can: "listen", model: "", builtin: false };
const MODELS = [["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]] as const;
const named = (s: string): string => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replace(/[^a-z0-9]+/g, "_").replace(/^_/, "").slice(0, 40);

/** Whoever Claude can hand a task to: its own ones and those of the person, who writes them here or has Claude write them. */
export function Helpers({ ask }: { ask: (text: string) => void }) {
  const auto = useStore((s) => s.helpers), [list, setList] = useState<Helper[] | null>(null), [error, setError] = useState(""), [gone, setGone] = useState<Helper[]>([]), [form, setForm] = useState<Helper | null>(null);
  const load = () => api.helpers().then(setList, (e: Error) => setError(e.message));
  useEffect(() => { void load(); }, []);
  if (!list) return error ? <p className="note" role="alert">{error}</p> : null;
  const drop = (h: Helper) => void api.dropHelper(h.name).then(() => { setGone((g) => [...g.filter((x) => x.name !== h.name), h]); setList((l) => l?.filter((x) => x !== h) ?? null); }, (e: Error) => setError(e.message));
  const back = (h: Helper) => void api.saveHelper(h).then(() => { setGone((g) => g.filter((x) => x !== h)); return load(); }, (e: Error) => setError(e.message));
  const row = (h: Helper) => form?.name === h.name && !h.builtin ? <li key={h.name}><Form first={form} close={() => setForm(null)} saved={load} /></li> : (
    <li key={h.name}>
      <div className="what"><b>{h.name}{(h.can === "make" || h.model) && <small>{[h.can === "make" && t("Works on a variant"), MODELS.find(([id]) => id === h.model)?.[1]].filter(Boolean).join(" · ")}</small>}</b><p>{h.description}</p></div>
      {!h.builtin && <><IconButton small quiet icon={Pencil} own label={t("Edit {name}", { name: h.name })} onClick={() => setForm(h)} /><IconButton small quiet icon={Trash2} label={t("Delete {name}", { name: h.name })} onClick={() => drop(h)} /></>}
      <button type="button" className="btn line" aria-label={t("Call {name}", { name: h.name })} onClick={() => ask(t("Have {name} ", { name: h.name }))}>{t("Call##helper")}</button>
    </li>
  );
  const own = list.filter((h) => !h.builtin);
  return (
    <>
      <ul><li>
        <div className="what"><b>{t("Claude calls them on its own")}{!auto && <small>{t("Off")}</small>}</b><p>{auto ? t("When a second opinion or shared work is worth it. Each one uses part of the quota.") : t("Only when asked")}</p></div>
        <button type="button" className="btn" data-yours="" aria-label={t(auto ? "Turn off calling helpers on its own" : "Turn on calling helpers on its own")} onClick={() => switchHelpers(!auto)}>{t(auto ? "Turn off" : "Turn on")}</button>
      </li></ul>
      {error && <p className="note" role="alert">{error}</p>}
      <section aria-labelledby="mine-t">
        <h2 id="mine-t">{t("Custom")}</h2>
        <ul>
          {own.map(row)}
          {gone.map((h) => <li key={`gone ${h.name}`} className="gone"><span className="cut">{t("“{name}” deleted", { name: h.name })}</span><button type="button" className="btn" onClick={() => back(h)}>{t("Undo")}</button></li>)}
          {form && !form.name && <li><Form first={form} close={() => setForm(null)} saved={load} /></li>}
        </ul>
        {!form && <div className="none">
          {!own.length && <p>{t("Another Claude with a character of its own: a bass player, a strict sound engineer, someone who only knows disco. It never changes the song.")}</p>}
          <div className="acts"><button type="button" className="btn line" data-yours="" onClick={() => setForm(EMPTY)}>{t("New helper")}</button><button type="button" className="btn" onClick={() => ask(t("Make me a helper that "))}>{t("Have Claude write it")}</button></div>
        </div>}
      </section>
      <section aria-labelledby="ready-t"><h2 id="ready-t">{t("Built in")}</h2><ul>{list.filter((h) => h.builtin).map(row)}</ul></section>
    </>
  );
}

function Form({ first, close, saved }: { first: Helper; close: () => void; saved: () => Promise<void> }) {
  const [h, setH] = useState(first), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const put = (x: Partial<Helper>) => setH((old) => ({ ...old, ...x }));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    void api.saveHelper({ ...h, name: h.name.replace(/_$/, "") }).then(async () => { await saved(); close(); }, (x: Error) => { setError(x.message); setBusy(false); });
  };
  return (
    <form data-yours="" className="helper-form" onSubmit={submit} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } }}>
      <label>{t("Name")}<input className="field" required autoFocus={!first.name} readOnly={!!first.name} maxLength={40} placeholder="bass_player" spellCheck={false} autoComplete="off" value={h.name} onChange={(e) => put({ name: named(e.target.value) })} /></label>
      <label>{t("When to call it")}<input className="field" required autoFocus={!!first.name} maxLength={300} placeholder={t("When the bass has to be judged")} value={h.description} onChange={(e) => put({ description: e.target.value })} /></label>
      <label>{t("How it works")}<textarea className="field" required rows={4} maxLength={4000} placeholder={t("Thirty years of funk bass. Looks at how the bass sits with the kick, and says which notes to remove.")} value={h.instructions} onChange={(e) => put({ instructions: e.target.value })} /></label>
      <div className="pair">
        <Seg role="group" aria-label={t("What it can do")}>
          <button type="button" aria-pressed={h.can === "listen"} onClick={() => put({ can: "listen" })}>{t("Gives an opinion")}</button>
          <button type="button" aria-pressed={h.can === "make"} onClick={() => put({ can: "make" })}>{t("Makes a variant")}</button>
        </Seg>
        <select className="field" aria-label={t("Model")} value={h.model} onChange={(e) => put({ model: e.target.value as Helper["model"] })}>
          <option value="">{t("Same model as the chat")}</option>{MODELS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </div>
      {error && <p className="note" role="alert">{error}</p>}
      <div className="acts"><button type="submit" className="btn main" disabled={busy}>{t("Save")}</button><button type="button" className="btn" onClick={close}>{t("Cancel")}</button></div>
    </form>
  );
}
