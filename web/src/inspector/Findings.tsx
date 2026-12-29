/** Ciò che l'ascolto ha trovato, detto a una persona, con il rimedio a un clic. */
import { Check, Play } from "lucide-react";
import { useState } from "react";
import { player } from "../audio/player.ts";
import { language, t } from "../i18n.ts";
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
  empty: [t("No sound at all"), ""], clipping: [t("The sound crackles"), t("Remove the distortion")], truePeak: [t("May distort in headphones"), t("Protect from peaks")],
  loud: [t("Very loud"), t("Lower the volume")], quiet: [t("Rather quiet"), t("Raise the volume")], squashed: [t("Sounds squashed"), t("Ease off a bit")],
  dc: [t("There’s a constant noise"), t("Remove it")], click: [t("There’s a click"), t("Smooth the cut")], silence: [t("A gap of silence"), ""],
  bassPhase: [t("Bass vanishes on a single speaker"), t("Move it to the center")], phase: [t("Vanishes on a single speaker"), t("Narrow toward the center")],
  balance: [t("The tone is unbalanced"), t("Fix the tone")], reference: [t("Tone differs from the reference"), t("Match the tone")], referenceLoud: [t("Volume differs from the reference"), t("Match the volume")],
  sibilance: [t("The “s” sounds sting"), t("Soften them")], masking: [t("One track covers another"), t("Make room")], timing: [t("A track is out of time"), t("Fix the timing")],
  trackKey: [t("A track is out of key"), t("Put it back in key")], outOfKey: [t("Out-of-key notes"), t("Correct them")], clash: [t("Two notes clash"), ""],
  wrongNotes: [t("Wrong notes for a while"), t("Put them right")], outOfTune: [t("A track is out of tune"), t("Tune it")],
};
/** Dove il messaggio è troppo tecnico, una frase da persona: tempi e traccia restano nel pulsante e nel titolo. */
const SAYS: Record<string, string> = {
  clipping: t("The volume goes past the maximum and the peaks get cut off."), truePeak: t("The peaks reach the limit: it may sound distorted on Bluetooth headphones."),
  squashed: t("Quiet and loud are almost the same: there’s no room to breathe."), dc: t("You can’t hear it, but it eats headroom and can make cuts pop."),
  bassPhase: t("On a phone or a single speaker the bass cancels itself out."), phase: t("Left and right cancel each other out when played together."),
};
const NOTE: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

/** Il messaggio è scritto anche per Claude: qui restano i fatti, senza il rimedio tecnico e con i nomi nella lingua dello schermo. */
function plain(message: string): string {
  return message.replace(/\s*(Rimedio:|Controlla mute|Se non è voluto:|Se non sono volute,)[\s\S]*$/, "") // it
    .replace(/\b([A-G](?:#|b)?) (major|minor)\b/g, (k) => keyName(k))
    .replace(/\b([A-G])(#|b)?(\d)\b/g, (_, n: string, a: string | undefined, o: string) => noteName((NOTE[n] as number) + (a === "#" ? 1 : a ? -1 : 0) + (Number(o) + 1) * 12))
    .replace(/(\d)\.(\d)/g, language === "it" ? "$1,$2" : "$1.$2").replace(/(^|[\s(])-(\d)/g, "$1−$2");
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
      const label = WORDS[f.code]?.[1] || t("Fix applied");
      setDone((l) => [...l, f]);
      await commit(fitted(f.ops, p), label, { undo: label });
      setRev(get().project?.revision ?? revision);
    },
  };
}
type Fixes = ReturnType<typeof useFixes>;

export function Fix({ f, fixes }: { f: Finding; fixes: Fixes }) {
  if (fixes.done.includes(f)) return <span className="fixed"><Icon icon={Check} size={16} />{t("Done")}</span>;
  if (f.ops.length) return <button type="button" className="btn line" disabled={fixes.stale || fixes.spent(f)} onClick={() => void fixes.apply(f)}>{WORDS[f.code]?.[1] || t("Fix")}</button>;
  return <button type="button" className="btn line" onClick={() => focusChat(t("{problem} Can you fix it?", { problem: plain(f.message) }))}>{t("Ask Claude")}</button>;
}

export function Findings({ list, fixes }: { list: Finding[]; fixes: Fixes }) {
  if (!list.length) return null;
  return (
    <ul className="finds" aria-label={t("What could be better")}>
      {list.map((f) => (
        <li key={`${f.code}${f.message}`}>
          <b>{WORDS[f.code]?.[0] ?? t("To check")}</b>
          <p>{SAYS[f.code] ?? plain(f.message)}</p>
          <div className="row2">
            <Fix f={f} fixes={fixes} />
            {f.start !== null && <button type="button" className="btn num" aria-label={t("Play from {time}", { time: clock(f.start) })} onClick={() => { const t = Math.max(0, (f.start as number) - 1); view.reveal(t); void player.play(t).catch(() => {}); }}><Icon icon={Play} size={13} />{clock(f.start)}</button>}
          </div>
        </li>
      ))}
    </ul>
  );
}
