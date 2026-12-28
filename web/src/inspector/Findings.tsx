/** Ciò che l'ascolto ha trovato, detto a una persona, con il rimedio a un clic. */
import { Check, Play } from "lucide-react";
import { useState } from "react";
import { player } from "../audio/player.ts";
import { clock, keyName, noteName } from "../model/format.ts";
import type { Op } from "../model/ops.ts";
import type { Finding } from "../state/api.ts";
import { get } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import { view } from "../timeline/view.ts";
import type { Effect, Project } from "../types.ts";
import { focusChat } from "../ui/focus.ts";
import { Icon } from "../ui/ui.tsx";
import { chainIndex, makeEffect } from "./effects.ts";

/** codice: [titolo, cosa fa il pulsante] */
const WORDS: Record<string, [string, string]> = {
  empty: ["Non si sente niente", ""], clipping: ["Il suono gracchia", "Togli la distorsione"], truePeak: ["In cuffia può distorcere", "Proteggi dai picchi"],
  loud: ["Molto forte", "Abbassa il volume"], quiet: ["Piuttosto piano", "Alza il volume"], squashed: ["Suona schiacciato", "Abbassa un po'"],
  dc: ["C'è un disturbo continuo", "Toglilo"], click: ["Si sente uno scatto", "Ammorbidisci lo stacco"], silence: ["Un buco di silenzio", ""],
  bassPhase: ["I bassi spariscono su una cassa sola", "Portali al centro"], phase: ["Su una cassa sola sparisce", "Stringi verso il centro"],
  balance: ["Il tono è sbilanciato", "Correggi il tono"], reference: ["Tono diverso dal riferimento", "Avvicina il tono"], referenceLoud: ["Volume diverso dal riferimento", "Pareggia il volume"],
  sibilance: ["Le «s» pungono", "Ammorbidiscile"], masking: ["Una traccia ne copre un'altra", "Fai spazio"], timing: ["Una traccia è fuori tempo", "Rimettila a tempo"],
  trackKey: ["Una traccia è fuori tonalità", "Rimettila in tonalità"], outOfKey: ["Note fuori tonalità", "Correggile"], clash: ["Due note si urtano", ""],
};
/** Dove il messaggio è troppo tecnico, una frase da persona: tempi e traccia restano nel pulsante e nel titolo. */
const SAYS: Record<string, string> = {
  clipping: "Il volume supera il massimo e le punte vengono tagliate.", truePeak: "Le punte arrivano al limite: con cuffie Bluetooth si può sentire distorto.",
  squashed: "Piano e forte sono quasi uguali: manca respiro.", dc: "Non si sente, ma toglie spazio al volume e può far schioccare gli stacchi.",
  bassPhase: "Da telefono o da una cassa sola i bassi si annullano fra loro.", phase: "Destra e sinistra si annullano fra loro quando suonano insieme.",
};
const NOTE: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

/** Il messaggio è scritto anche per Claude: qui restano i fatti, senza il rimedio tecnico e con i nomi italiani. */
function plain(message: string): string {
  return message.replace(/\s*(Rimedio:|Controlla mute|Se non è voluto:|Se non sono volute,)[\s\S]*$/, "")
    .replace(/\b([A-G](?:#|b)?) (major|minor)\b/g, (k) => keyName(k))
    .replace(/\b([A-G])(#|b)?(\d)\b/g, (_, n: string, a: string | undefined, o: string) => noteName((NOTE[n] as number) + (a === "#" ? 1 : a ? -1 : 0) + (Number(o) + 1) * 12))
    .replace(/(\d)\.(\d)/g, "$1,$2").replace(/(^|[\s(])-(\d)/g, "$1−$2");
}

/** Il tono di una traccia è uno solo: se la banda è libera si usa quello che c'è, invece di metterne un secondo. */
function fitted(ops: Op[], p: Project): Op[] {
  return ops.map((o) => {
    if (o.op !== "effect.add") return o;
    const list = o.target === "master" ? p.master.effects : p.tracks.find((t) => t.id === o.target)?.effects ?? [];
    const { type, params } = o.effect as Effect, same = type === "eq" ? list.find((e) => e.type === "eq") : undefined;
    const gain = Object.keys(params).find((k) => k.endsWith("Gain"));
    if (same && gain && !Number(same.params[gain] ?? 0)) return { op: "effect.update", target: o.target, effectId: same.id, patch: { enabled: true, params } };
    return { op: "effect.add", target: o.target, effect: makeEffect(type, params), index: chainIndex(list, type) };
  });
}
const setsVolume = (f: Finding): boolean => f.ops.some((o) => o.op === "master.update" && o.patch.gainDb !== undefined);

export function useFixes(measured: number, revision: number) {
  const [done, setDone] = useState<Finding[]>([]), [rev, setRev] = useState(measured);
  const stale = rev !== revision;
  return {
    done, stale,
    /** Il volume generale è un valore assoluto: cambiato una volta, gli altri rimedi sul volume non valgono più. */
    spent: (f: Finding) => setsVolume(f) && done.some((d) => d !== f && setsVolume(d)),
    apply: async (f: Finding) => {
      const p = get().project;
      if (!p) return;
      const label = WORDS[f.code]?.[1] || "Rimedio applicato";
      setDone((l) => [...l, f]);
      await commit(fitted(f.ops, p), label, { undo: label });
      setRev(get().project?.revision ?? revision);
    },
  };
}
type Fixes = ReturnType<typeof useFixes>;

export function Fix({ f, fixes }: { f: Finding; fixes: Fixes }) {
  if (fixes.done.includes(f)) return <span className="fixed"><Icon icon={Check} size={16} />Fatto</span>;
  if (f.ops.length) return <button type="button" className="btn line" disabled={fixes.stale || fixes.spent(f)} onClick={() => void fixes.apply(f)}>{WORDS[f.code]?.[1] || "Sistema"}</button>;
  return <button type="button" className="btn line" onClick={() => focusChat(`${plain(f.message)} Puoi sistemarlo?`)}>Chiedi a Claude</button>;
}

export function Findings({ list, fixes }: { list: Finding[]; fixes: Fixes }) {
  if (!list.length) return null;
  return (
    <ul className="finds" aria-label="Cosa si può migliorare">
      {list.map((f) => (
        <li key={`${f.code}${f.message}`}>
          <b>{WORDS[f.code]?.[0] ?? "Da controllare"}</b>
          <p>{SAYS[f.code] ?? plain(f.message)}</p>
          <div className="row2">
            <Fix f={f} fixes={fixes} />
            {f.start !== null && <button type="button" className="btn num" aria-label={`Ascolta da ${clock(f.start)}`} onClick={() => { const t = Math.max(0, (f.start as number) - 1); view.reveal(t); void player.play(t).catch(() => {}); }}><Icon icon={Play} size={13} />{clock(f.start)}</button>}
          </div>
        </li>
      ))}
    </ul>
  );
}
