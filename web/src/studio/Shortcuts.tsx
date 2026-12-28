import { X } from "lucide-react";
import { useModal } from "../ui/hooks.ts";
import { IconButton } from "../ui/ui.tsx";

const KEYS: [string, [string, string][]][] = [
  ["Ascolto", [["Spazio", "Ascolta o metti in pausa"], ["← →", "Battuta precedente, successiva"], ["Invio", "Torna all'inizio"], ["L", "Ripeti la selezione"], ["N", "Aggiungi un punto, anche mentre suona"], ["tieni N", "Segna un tratto, dall'inizio alla fine"], ["trascina il cursore", "Scorri il brano"], ["tasto destro", "Aggiungi un punto lì, o togline uno"]]],
  ["Tracce", [["↑ ↓", "Traccia sopra, sotto"], ["M", "Muto"], ["S", "Solo"], ["⌥↑ ⌥↓", "Sposta la traccia"]]],
  ["Clip", [["T", "Taglia al cursore"], ["⌘D", "Duplica"], ["⌫", "Elimina"], ["⌥← ⌥→", "Sposta di un battito"], ["⌥⇧↑ ⌥⇧↓", "Porta su un'altra traccia"], ["⇧ trascina", "Seleziona un intervallo"], ["⌥ trascina", "Copia la clip"], ["⌘ trascina", "Senza aggancio"], ["⌘A", "Seleziona tutto"]]],
  ["Vista", [["+ −", "Zoom"], ["⌘ rotella", "Zoom verso il puntatore"], ["F", "Tutto in vista"], ["Esc", "Chiudi, deseleziona"]]],
  ["Ovunque", [["⌘K", "Cerca un comando"], ["/", "Chiedi a Claude"], ["@", "Nella chat: indica una traccia, un progetto, un attrezzo"], ["⌘Z", "Annulla"], ["⇧⌘Z", "Ripristina"], ["?", "Queste scorciatoie"]]],
];

export default function Shortcuts() {
  const { ref, onClose } = useModal("shortcuts");
  return (
    <dialog ref={ref} className="keys" aria-labelledby="keys-t" {...{ closedby: "any" }} onClose={onClose}>
      <div className="dhead"><h1 id="keys-t">Scorciatoie</h1><IconButton icon={X} label="Chiudi" onClick={() => ref.current?.close()} /></div>
      <div className="cols">{KEYS.map(([t, l]) => <section key={t}><h2>{t}</h2><dl>{l.map(([k, d]) => <div key={k}><dt>{d}</dt><dd><kbd>{k}</kbd></dd></div>)}</dl></section>)}</div>
    </dialog>
  );
}
