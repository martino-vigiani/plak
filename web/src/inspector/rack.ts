/** Effetti di una traccia o del master: si sentono mentre si trascina, si salvano al rilascio. */
import { useCallback, useRef } from "react";
import { player, setEngineProject } from "../audio/player.ts";
import { t } from "../i18n.ts";
import { applyOps } from "../model/ops.ts";
import { get } from "../state/store.ts";
import { commit } from "../state/sync.ts";
import type { Effect, EffectType } from "../types.ts";
import { chainIndex, makeEffect } from "./effects.ts";

export type Params = Record<string, number | string>;

export function useEffectControl(target: string, type: EffectType, effect: Effect | undefined, list: Effect[], label: string) {
  // Un effetto che ancora non c'è nasce nel motore al primo movimento, e nel progetto al rilascio.
  const born = useRef<Effect | null>(null);
  if (effect) born.current = null;
  const live = useCallback((params: Params) => {
    const e = effect ?? born.current;
    if (e) { for (const [k, v] of Object.entries(params)) player.engine?.setEffectParam(target, e.id, k, v); return; }
    const p = get().project;
    if (!p) return;
    born.current = makeEffect(type, params);
    setEngineProject(applyOps(p, [{ op: "effect.add", target, effect: born.current, index: chainIndex(list, type) }]));
  }, [target, type, effect, list]);
  const save = useCallback((params: Params) => {
    if (effect) { void commit([{ op: "effect.update", target, effectId: effect.id, patch: { params: { ...params }, ...(effect.enabled ? {} : { enabled: true }) } as Partial<Effect> }], label); return; }
    const e = born.current ?? makeEffect(type, params);
    born.current = null;
    void commit([{ op: "effect.add", target, effect: { ...e, params: { ...e.params, ...params } }, index: chainIndex(list, type) }], label);
  }, [target, type, effect, list, label]);
  // Tornati a zero senza lasciare: l'effetto nato sotto al dito non resta a suonare nel motore.
  const drop = useCallback(() => { if (!born.current) return; born.current = null; setEngineProject(get().project); }, []);
  const remove = useCallback((text: string) => { if (effect) void commit([{ op: "effect.remove", target, effectId: effect.id }], text, { undo: text }); }, [target, effect]);
  const toggle = useCallback(() => { if (effect) void commit([{ op: "effect.update", target, effectId: effect.id, patch: { enabled: !effect.enabled } }], t(effect.enabled ? "{name}: off" : "{name}: on", { name: label })); }, [target, effect, label]);
  return { live, save, drop, remove, toggle };
}
