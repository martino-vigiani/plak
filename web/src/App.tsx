import { VolumeX } from "lucide-react";
import { Suspense, useEffect } from "react";
import { loadEngine, player } from "./audio/player.ts";
import { t } from "./i18n.ts";
import { Home } from "./home/Home.tsx";
import { Projects } from "./home/Projects.tsx";
import { bindKeys } from "./state/keys.ts";
import { useFinish } from "./state/finish.ts";
import { start } from "./state/sync.ts";
import { set, useStore } from "./state/store.ts";
import { Look } from "./chat/shots.tsx";
import { Guard, piece } from "./ui/lazy.tsx";
import { setBadge } from "./ui/favicon.ts";
import { useLast, useStay } from "./ui/hooks.ts";
import { MenuHost, Tips, Toasts } from "./ui/ui.tsx";

const Studio = piece(() => import("./studio/Studio.tsx"));
const Commands = piece(() => import("./studio/Commands.tsx"));
const Shortcuts = piece(() => import("./studio/Shortcuts.tsx"));
const Tools = piece(() => import("./studio/Tools.tsx"));
const Space = piece(() => import("./studio/Space.tsx"));
const Sheet = piece(() => import("./studio/Sheet.tsx"));

const night = matchMedia("(prefers-color-scheme: dark)");

export function App() {
  const projectId = useStore((s) => s.projectId), family = useStore((s) => s.family), place = useStore((s) => s.place), theme = useStore((s) => s.theme), dialog = useStore((s) => s.dialog);
  const name = useStore((s) => s.project?.name), playing = useStore((s) => s.playing);
  const over = useFinish((s) => (s.away ? s.fresh : null)), claude = useStore((s) => s.chatBusy || Object.values(s.work).some((w) => w.claude && w.state === "run"));
  useEffect(() => {
    start();
    // Il motore e lo studio arrivano appena la prima vista è a posto.
    const warm = () => { void loadEngine().catch(() => {}); Studio.preload(); Commands.preload(); Shortcuts.preload(); };
    const id = "requestIdleCallback" in window ? requestIdleCallback(warm, { timeout: 1200 }) : setTimeout(warm, 400);
    const off = bindKeys();
    return () => { off(); if (typeof id === "number" && "cancelIdleCallback" in window) cancelIdleCallback(id); };
  }, []);
  useEffect(() => {
    const root = document.documentElement;
    const apply = () => {
      if (theme === "auto") delete root.dataset.theme; else root.dataset.theme = theme;
      set({ dark: theme === "auto" ? night.matches : theme === "dark" });
    };
    apply();
    night.addEventListener("change", apply);
    return () => night.removeEventListener("change", apply);
  }, [theme]);
  useEffect(() => { document.title = over ? `${t(over.ok ? "✓ Done" : "Stopped##claude")} · ${over.name || "Plak"}` : name ? `${playing ? "▶ " : ""}${name}` : place === "projects" ? t("My Projects") : "Plak"; }, [name, playing, place, over]);
  const badge = over ? (over.ok ? "done" : "error") : claude ? "work" : null;
  useEffect(() => setBadge(badge), [badge]);
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    navigator.mediaSession.metadata = name ? new MediaMetadata({ title: name, artist: "Plak" }) : null;
    navigator.mediaSession.setActionHandler("play", () => void player.play().catch(() => {}));
    navigator.mediaSession.setActionHandler("pause", () => player.pause());
  }, [name]);
  return (
    <>
      <Guard whole key={family ?? place}>{projectId ? <Suspense fallback={<div className="blank" />}><Studio /></Suspense> : place === "projects" ? <Projects /> : <Home />}</Guard>
      <Offline />
      <Guard key={dialog} onClose={() => set({ dialog: null })}><Suspense fallback={null}>
        {dialog === "commands" && <Commands />}
        {dialog === "shortcuts" && <Shortcuts />}
        {dialog === "attrezzi" && // it
          <Tools open="tools" />}
        {(dialog === "ideas" || dialog === "helpers") && <Tools key={dialog} open={dialog} />}
        {(dialog === "space" || dialog === "models") && <Space models={dialog === "models"} />}
        {dialog === "sheet" && <Sheet />}
        {dialog === "look" && <Look />}
      </Suspense></Guard>
      <Toasts />
      <MenuHost />
      <Tips />
    </>
  );
}

/** La pillola di quando qualcosa non va: entra dal basso, e quando tutto torna a posto esce da lì. */
function Offline() {
  const conn = useStore((s) => s.conn), mute = useStore((s) => (s.projectId ? s.engineError : null));
  const now = conn === "offline" ? "off" : mute ? "mute" : null, stay = useStay(!!now, 240), [kind, why] = useLast([now, mute] as const, !!now);
  if (!stay || !kind) return null;
  return kind === "mute" ? (
    <div className="offline mute" role="alert" data-gone={now ? undefined : ""} inert={!now}>
      <VolumeX size={18} strokeWidth={1.6} aria-hidden />
      <span><b>{t("No sound.")}</b> {why} {t("Your work is safe.")}</span>
      <button type="button" className="btn" onClick={() => location.reload()}>{t("Reload")}</button>
    </div>
  ) : (
    <div className="offline" role="alert" data-gone={now ? undefined : ""} inert={!now}>
      <i className="pulse" />
      <span><b>{t("Plak is off.")}</b> {t("Your work is safe: the dashboard reconnects on its own when Plak starts again.")}</span>
    </div>
  );
}
