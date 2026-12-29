import { t } from "../i18n.ts";
import { api } from "./api.ts";
import { loadAsk, put } from "./ask.ts";
import { askOnce, ours, seen, useFinish } from "./finish.ts";
import { get, oops, set, toast, type ChatMessage, type ChatPart, type ChatStep, type Shot, type Tag, type Waiting } from "./store.ts";
import { stepLabel, toolName } from "../chat/labels.ts";

let n = 0, follow: string | null = null;
const id = () => `m${++n}`;

/** Si va avanti nella conversazione: la risposta di prima non è più una novità. */
function looked(projectId: string): void { const f = useFinish.getState().fresh; seen(f && ours(f, projectId, get().room) ? f.projectId : projectId); }

/** While Claude's arrow presses or writes, nothing goes out in the user's name: what only the user may ask for depends on their messages. */
let hands = false;
export function byArrow(act: () => void): void { hands = true; try { act(); } finally { hands = false; } }

export async function send(text: string, shots: Shot[] = [], tags: Tag[] = []): Promise<void> {
  if (hands) return;
  const said = text.trim(), projectId = get().projectId;
  if ((!said && !shots.length) || !projectId) return;
  if (get().chatBusy) return add(projectId, said, shots, tags);
  looked(projectId);
  askOnce();
  set((s) => ({
    chatOpen: true, chatBusy: true, work: { ...s.work, [projectId]: { state: "run", text: t("Thinking##claude"), claude: true } },
    chat: [...s.chat, { id: id(), role: "user", parts: [...shots.map((s): ChatPart => ({ kind: "image", url: s.url })), ...(said ? [{ kind: "text", text: said, tags } as ChatPart] : [])] }, { id: id(), role: "claude", parts: [], where: projectId }],
  }));
  try { await post(projectId, said, shots, tags); } catch (e) { agentEvent({ kind: "error", message: (e as Error).message }); }
}

const post = (projectId: string, said: string, shots: Shot[], tags: Tag[]) => api.agentSend(projectId, said, get().model || undefined, shots.map((s) => s.data), tags, get().effort, get().web, get().helpers);

/** Un messaggio per chi sta già lavorando. In coda lo mette il server, che dice quando Claude lo ha letto. */
async function add(projectId: string, text: string, shots: Shot[], tags: Tag[]): Promise<void> {
  set({ chatOpen: true });
  try {
    const r = await post(projectId, text, shots, tags) as { waiting?: boolean } | null;
    // Ha finito proprio adesso: è una richiesta nuova.
    if (!r?.waiting && get().projectId === projectId) set((s) => ({ chatBusy: true, chat: [...s.chat, asked(text, tags, shots.map((x) => x.url)), { id: id(), role: "claude", parts: [], where: projectId }] }));
  } catch (e) { oops(e); set((s) => ({ shots: [...shots, ...s.shots] })); giveBack([{ id: "", text, tags, images: [] }]); }
}
const asked = (text: string, tags: Tag[], pics: string[]): ChatMessage => ({ id: id(), role: "user", parts: [...pics.map((url): ChatPart => ({ kind: "image", url })), ...(text ? [{ kind: "text", text, tags } as ChatPart] : [])] });
const pic = (name: string): string => `/api/agent/image/${encodeURIComponent(name)}`;

/** Ciò che non è partito torna nella riga in cui si scrive. */
function giveBack(list: Waiting[]): void {
  if (list.length) dispatchEvent(new CustomEvent<Waiting[]>("riprendi", { detail: list }));
}
export async function edit(w: Waiting): Promise<void> {
  const projectId = get().projectId;
  if (!projectId) return;
  try {
    const { message } = await api.agentWithdraw(projectId, w.id);
    if (message) giveBack([message]); else toast(t("Claude already read it"));
  } catch (e) { oops(e); }
}

export async function cancel(): Promise<void> {
  const projectId = get().projectId;
  if (!projectId) return;
  say();
  patch((m) => ({ ...m, cancelled: true, parts: settleSteps(m.parts) }));
  set({ chatBusy: false });
  put(null);
  await api.agentCancel(projectId).catch(oops);
}

export async function reset(): Promise<void> {
  const projectId = get().projectId;
  if (!projectId) return;
  looked(projectId);
  hush();
  set({ chat: [], chatBusy: false, waiting: [] });
  await api.agentReset(projectId).catch(oops);
}

const settleSteps = (p: ChatPart[]): ChatPart[] => p.map((x) => (x.kind === "step" && x.step.state === "run" ? { ...x, step: over(x.step) } : x));
/** Nobody is working any more: neither the step nor, in a helper, its own. */
const over = (s: ChatStep): ChatStep => ({ ...s, state: "done", ...(s.inside && { inside: s.inside.map((x) => (x.state === "run" ? { ...x, state: "done" as const } : x)) }) });
/** When another step starts the one before is finished, but helpers work side by side: each says for itself when it is done. */
const next = (p: ChatPart[]): ChatPart[] => p.map((x) => (x.kind === "step" && x.step.helper ? x : (settleSteps([x])[0] as ChatPart)));
const within = (m: ChatMessage, by: string, f: (inside: ChatStep[]) => ChatStep[]): ChatMessage => ({ ...m, parts: m.parts.map((p) => (p.kind === "step" && p.step.id === by ? { ...p, step: { ...p.step, inside: f(p.step.inside ?? []) } } : p)) });
function patch(f: (m: ChatMessage) => ChatMessage): void {
  set((s) => {
    const last = s.chat[s.chat.length - 1];
    if (last?.role !== "claude") return { chat: [...s.chat, f({ id: id(), role: "claude", parts: [] })] };
    return { chat: [...s.chat.slice(0, -1), f(last)] };
  });
}
/** Cosa ha chiesto Claude e cosa si è risposto: nel suo passo, se la domanda viene da questa conversazione, sennò in un rigo a parte. */
export function noteAnswer(label: string): void {
  say();
  const last = get().chat.at(-1), mine = last?.role === "claude" ? last.parts.findLast((p) => p.kind === "step" && p.step.name === "ask_user") : undefined;
  if (get().chatBusy && mine?.kind === "step") {
    if (mine.step.label !== label) patch((m) => ({ ...m, parts: m.parts.map((p) => (p === mine ? { ...mine, step: { ...mine.step, label, state: "done" } } : p)) }));
  } else set((s) => ({ chat: [...s.chat, { id: id(), role: "claude", parts: [{ kind: "step", step: { id: id(), name: "ask_user", label, state: "done" } }] }] }));
}
const str = (...v: unknown[]): string => (v.find((x) => typeof x === "string") as string | undefined) ?? "";

/** Il testo arriva a sillabe: si mostra a gruppi, venti volte al secondo (una, se nessuno guarda), sennò ogni sillaba ridisegna la conversazione. */
const pace = (): number => document.hidden ? 1000 : 50, late = { text: "", timer: 0, at: 0 };
document.addEventListener("visibilitychange", say);
function say(): void {
  const { text } = late;
  clearTimeout(late.timer);
  late.text = ""; late.timer = 0;
  if (!text) return;
  late.at = performance.now();
  patch((m) => {
    const last = m.parts.at(-1);
    if (last?.kind === "text") return { ...m, parts: [...m.parts.slice(0, -1), { kind: "text", text: last.text + text }] };
    return { ...m, parts: [...m.parts, { kind: "text", text: text.trimStart() }] };
  });
}
/** La conversazione cambia: ciò che non si è ancora mostrato era di quella di prima. */
export function hush(): void { clearTimeout(late.timer); late.text = ""; late.timer = 0; }

/** The second look didn't come to an end: the first answer goes back after the steps, without what the second had begun to say. */
const restored = (p: ChatPart[], answer: string): ChatPart[] => {
  const again = p.findLastIndex((x) => x.kind === "step" && x.step.id.startsWith("again-"));
  return again < 0 ? p : [...p.slice(0, again).filter((x, i) => i < again - 1 || x.kind !== "text"), ...p.slice(again).filter((x) => x.kind !== "text"), { kind: "text", text: answer }];
};

export function agentEvent(e: Record<string, unknown>): void {
  if (e.kind !== "text") say();
  switch (e.kind) {
    case "text": {
      const text = str(e.text, e.delta);
      if (!get().chatBusy && get().chat.at(-1)?.cancelled) return;
      if (!get().chatBusy) set({ chatBusy: true });
      late.text += text;
      if (performance.now() - late.at >= pace()) say(); else late.timer ||= window.setTimeout(say, pace());
      return;
    }
    case "tool": {
      if (!get().chatBusy && get().chat.at(-1)?.cancelled) return;
      const name = toolName(str(e.name, e.tool)), sid = str(e.id, e.toolId) || id();
      const step: ChatStep = { id: sid, name, label: str(e.label) || stepLabel(name, e.input), state: "run", ...(str(e.helper) && { helper: str(e.helper) }) };
      set({ chatBusy: true });
      if (str(e.by)) patch((m) => within(m, str(e.by), (l) => [...l, step]));
      else patch((m) => ({ ...m, parts: [...next(m.parts), { kind: "step", step }] }));
      return;
    }
    case "toolResult": {
      const sid = str(e.id, e.toolId), bad = e.ok === false || e.isError === true || e.error != null;
      const ended = (s: ChatStep): ChatStep => ({ ...(s.helper ? over(s) : s), label: str(e.label) || s.label, state: bad ? "error" : "done", ...(typeof e.made === "string" && { made: e.made }), ...(str(e.said) && { said: str(e.said) }), ...(typeof e.seconds === "number" && { took: e.seconds }) });
      if (str(e.by)) patch((m) => within(m, str(e.by), (l) => l.map((s) => (s.id === sid ? ended(s) : s))));
      else patch((m) => ({ ...m, parts: m.parts.map((p) => (p.kind === "step" && (sid ? p.step.id === sid : p.step.state === "run") ? { ...p, step: ended(p.step) } : p)) }));
      return;
    }
    case "waiting": {
      const before = get().waiting;
      set({ waiting: e.messages as Waiting[] });
      if (e.back === true) giveBack(before);
      return;
    }
    case "heard":       // la risposta si divide nel punto in cui il messaggio è arrivato
      set((s) => {
        const last = s.chat.at(-1), where = last?.where, kept = last?.role === "claude" && !last.parts.length ? s.chat.slice(0, -1) : [...s.chat.slice(0, -1), ...(last ? [{ ...last, parts: settleSteps(last.parts) }] : [])];
        return { chatBusy: true, waiting: e.waiting as Waiting[], chat: [...kept, asked(str(e.text), (e.tags ?? []) as Tag[], ((e.images ?? []) as string[]).map(pic)), { id: id(), role: "claude", parts: [], ...(where && { where }) }] };
      });
      return;
    case "done":
      if (e.restored === true) patch((m) => ({ ...m, parts: restored(m.parts, str(e.answer)) }));
      patch((m) => ({ ...m, parts: settleSteps(m.parts), ...(typeof e.seconds === "number" && { took: e.seconds }), ...(typeof e.project === "string" && { where: e.project }) }));
      set({ chatBusy: false });
      // Claude ha creato un altro progetto (un remix, un brano importato): si va lì, e la conversazione viene dietro.
      if (typeof e.projectId === "string" && e.projectId !== get().projectId) { follow = e.projectId; location.hash = `#/p/${e.projectId}`; }
      return;
    case "error":
      patch((m) => ({ ...m, parts: settleSteps(m.parts), error: str(e.message, e.text, e.error) || t("The reply was cut off") }));
      set({ chatBusy: false });
  }
}

/** A step as the history keeps it. */
const past = (s: Record<string, unknown>): ChatStep => ({
  id: id(), name: toolName(str(s.name)), label: str(s.label) || stepLabel(str(s.name), s.input), state: s.ok === false ? "error" : "done", ...(typeof s.made === "string" && { made: s.made }),
  ...(str(s.helper) && { helper: str(s.helper), said: str(s.said), took: Number(s.seconds) || 0, inside: ((s.inside ?? []) as Record<string, unknown>[]).map(past) }),
});
/** Testo e passi nell'ordine in cui sono arrivati: `at` è quanto era già stato detto quando è partito il passo. */
function told(text: string, steps: Record<string, unknown>[], tags: unknown): ChatPart[] {
  const all = [...text], out: ChatPart[] = [];      // il server conta i caratteri interi, non le mezze emoji
  let from = 0;
  const say = (to: number) => { const piece = all.slice(from, to).join("").trim(); from = Math.max(from, to); if (piece) out.push({ kind: "text", text: piece, ...(Array.isArray(tags) && { tags }) }); };
  for (const s of steps) {
    if (typeof s.at === "number") say(s.at);
    out.push({ kind: "step", step: past(s) });
  }
  say(all.length);
  return out;
}

/** La cronologia può arrivare come messaggi semplici o già divisi in parti. Tra varianti dello stesso brano la conversazione è già qui. */
export async function loadChat(projectId: string): Promise<void> {
  try {
    const raw = await api.agentHistory(projectId);
    const list = (Array.isArray(raw) ? raw : ((raw as { messages?: unknown[] } | null)?.messages ?? [])) as Record<string, unknown>[];
    const chat: ChatMessage[] = list.map((m) => ({
      id: id(), role: m.role === "user" || m.role === "utente" ? "user" : "claude",
      ...(m.cancelled === true && { cancelled: true }), ...(str(m.error) && { error: str(m.error) }), ...(typeof m.seconds === "number" && { took: m.seconds }), ...(typeof m.project === "string" && { where: m.project }),
      parts: [
        ...((m.images ?? []) as string[]).map((name): ChatPart => ({ kind: "image", url: pic(name) })),
        ...told(str(m.text, m.content), (m.steps ?? m.tools ?? []) as Record<string, unknown>[], m.tags),
      ],
    }));
    const { room, busy, waiting } = (Array.isArray(raw) || !raw ? {} : raw) as { room?: string; busy?: boolean; waiting?: Waiting[] };
    if (get().projectId === projectId) {
      const other = !!get().room && room !== get().room;
      set({ room: room ?? null, ...((other || !get().chat.length) && { chat, chatBusy: !!busy, waiting: waiting ?? [] }), ...(follow === projectId && { chatOpen: true }) });
    }
    if (follow === projectId) follow = null;
    await loadAsk(projectId);
  } catch { /* senza cronologia si comincia da capo */ }
}
