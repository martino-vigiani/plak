/** Pezzi caricati a parte, e cosa succede quando uno non arriva: mai una pagina vuota. */
import { Component, lazy, useState, type ComponentType, type JSX, type ReactNode } from "react";
import { t } from "../i18n.ts";

type Module<P> = { default: ComponentType<P> };

/** Dopo un aggiornamento di Plak i pezzi hanno un nome nuovo e quelli vecchi non ci sono più. */
async function outdated(): Promise<boolean> {
  const mine = [...document.querySelectorAll<HTMLScriptElement>("script[type=module][src]")].map((s) => new URL(s.src).pathname);
  const r = await fetch("/", { cache: "no-store" });
  const page = r.ok ? await r.text() : "";
  return page.includes("<script") && !mine.every((src) => page.includes(src));
}

/** Una ricarica sola al minuto: se non basta, meglio il riquadro d'errore di una pagina che lampeggia. */
function reloaded(): boolean {
  try {
    if (Date.now() - Number(sessionStorage.getItem("plak.reload") ?? 0) < 60_000) return false;
    sessionStorage.setItem("plak.reload", String(Date.now()));
  } catch { return false; }
  location.reload();
  return true;
}

/** Come `lazy`, ma riprova; se la dashboard è cambiata si ricarica da sola, perché il lavoro è già salvato. */
export function piece<P>(load: () => Promise<Module<P>>) {
  const get = async (): Promise<Module<P>> => {
    try { return await load(); } catch (first) {
      if (await outdated().catch(() => false) && reloaded()) return new Promise<never>(() => {});
      await new Promise((r) => setTimeout(r, 400));
      return load().catch(() => { throw first; });
    }
  };
  let warm: Promise<Module<P>> | null = null;
  const once = () => (warm ??= get().catch((e) => { warm = null; throw e; }));
  const Late = lazy(once);
  let ready: ComponentType<P> | null = null;
  // Già scaricato si apre subito: passando da `lazy` React mostrerebbe comunque un vuoto di 300 ms.
  const Piece = (props: P & JSX.IntrinsicAttributes) => {
    const [C] = useState(() => ready ?? (Late as unknown as ComponentType<P>));
    return <C {...props} />;
  };
  return Object.assign(Piece, { preload: () => void load().then((m) => { ready = m.default; }).catch(() => {}) });
}

/** Un guasto resta nel suo riquadro: il resto della dashboard continua, musica compresa. */
export class Guard extends Component<{ children: ReactNode; whole?: boolean; onClose?: () => void }, { broken: Error | null }> {
  override state = { broken: null as Error | null };
  static getDerivedStateFromError(e: unknown) { return { broken: e instanceof Error ? e : new Error(String(e)) }; }
  override componentDidCatch(e: unknown): void { console.error(e); }
  override render(): ReactNode {
    if (!this.state.broken) return this.props.children;
    const close = this.props.onClose;
    return (
      <div className={this.props.whole ? "lost" : "broken"} role="alert">
        {this.props.whole ? <h1>{t("Something went wrong")}</h1> : <b>{t("This part didn’t open")}</b>}
        <p className="dim">{t("Your work is saved: just reload the page.")}</p>
        <span className="acts">
          <button type="button" className="btn main" onClick={() => location.reload()}>{t("Reload")}</button>
          {close && <button type="button" className="btn" onClick={() => { this.setState({ broken: null }); close(); }}>{t("Close")}</button>}
        </span>
      </div>
    );
  }
}
