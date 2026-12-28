import { X } from "lucide-react";
import { t } from "../i18n.ts";
import { useModal } from "../ui/hooks.ts";
import { IconButton } from "../ui/ui.tsx";

const KEYS: [string, [string, string][]][] = [
  [t("Playback"), [[t("Space"), t("Play or pause")], ["← →", t("Previous, next bar")], [t("Enter"), t("Back to the start")], ["L", t("Loop the selection")], ["N", t("Add a marker, even while playing")], [t("hold N"), t("Mark a range, start to end")], [t("drag the playhead"), t("Scrub through the song")], [t("right-click"), t("Add a marker there, or remove one")]]],
  [t("Tracks"), [["↑ ↓", t("Track above, below")], ["M", t("Mute")], ["S", t("Solo")], ["⌥↑ ⌥↓", t("Move the track")]]],
  [t("Clips"), [["T", t("Split at the playhead")], ["⌘D", t("Duplicate")], ["⌫", t("Delete")], ["⌥← ⌥→", t("Move by one beat")], ["⌥⇧↑ ⌥⇧↓", t("Move to another track")], [t("⇧ drag"), t("Select a range")], [t("⌥ drag"), t("Copy the clip")], [t("⌘ drag"), t("No snapping")], ["⌘A", t("Select all")]]],
  [t("View"), [["+ −", t("Zoom")], [t("⌘ scroll"), t("Zoom toward the pointer")], ["F", t("Zoom to fit")], ["Esc", t("Close, deselect")]]],
  [t("Everywhere"), [["⌘K", t("Search commands")], ["/", t("Ask Claude")], ["@", t("In chat: point to a track, project, or tool")], ["⌘Z", t("Undo")], ["⇧⌘Z", t("Redo")], ["?", t("These shortcuts")]]],
];

export default function Shortcuts() {
  const { ref, onClose } = useModal("shortcuts");
  return (
    <dialog ref={ref} className="keys" aria-labelledby="keys-t" {...{ closedby: "any" }} onClose={onClose}>
      <div className="dhead"><h1 id="keys-t">{t("Shortcuts")}</h1><IconButton icon={X} label={t("Close")} onClick={() => ref.current?.close()} /></div>
      <div className="cols">{KEYS.map(([title, l]) => <section key={title}><h2>{title}</h2><dl>{l.map(([k, d]) => <div key={k}><dt>{d}</dt><dd><kbd>{k}</kbd></dd></div>)}</dl></section>)}</div>
    </dialog>
  );
}
