"""Un secondo parere su che strumento è: il riconoscitore di suoni di macOS (SoundAnalysis), che gira sul Mac e non scarica niente."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from plak.core import lang

FINESTRA, QUANTE = 3.0, 12   # si ascoltano i 12 pezzi da 3 s più pieni: bastano, e durano mezzo secondo
VUOTO = 0.05                 # sotto un ventesimo dell'energia del più pieno non c'è lo strumento: in media lo annacquerebbe


def _pieni(x: np.ndarray, sr: int) -> np.ndarray:
    n = int(FINESTRA * sr)
    if len(x) <= n * 2:
        return x
    e = (x.astype(np.float32) ** 2).sum(1)
    forza = np.add.reduceat(e, np.arange(0, len(e) - n + 1, n))[: len(e) // n]
    return np.concatenate([x[i * n:(i + 1) * n] for i in np.sort(np.argsort(forza)[-QUANTE:]) if forza[i] >= forza.max() * VUOTO])


def ascolta(x: np.ndarray, sr: int = 48_000) -> dict[str, float]:
    """(frame, 2) -> quanto ci sente ogni strumento, 0..1, in media sui tratti più pieni. Vuoto se il riconoscitore non c'è."""
    try:
        import objc
        from Foundation import NSURL, NSObject
        import SoundAnalysis as SN
    except ImportError:
        return {}
    y = _pieni(x, sr)
    forza = float(np.sqrt((y.astype(np.float32) ** 2).mean())) if len(y) else 0.0
    if forza < 1e-5:
        return {}
    with objc.autorelease_pool(), tempfile.TemporaryDirectory(prefix="plak-orecchio-") as d:
        f = Path(d) / "a.wav"
        sf.write(f, np.clip(y * (0.13 / forza), -1, 1), sr, "PCM_16")
        analista, err = SN.SNAudioFileAnalyzer.alloc().initWithURL_error_(NSURL.fileURLWithPath_(str(f)), None)
        richiesta, err2 = SN.SNClassifySoundRequest.alloc().initWithClassifierIdentifier_error_(SN.SNClassifierIdentifierVersion1, None)
        if analista is None or richiesta is None:
            raise RuntimeError(lang.t("sound classifier: {error}", error=err or err2))
        chi = _osservatore(NSObject, objc).alloc().init()
        chi.voti, chi.n = {}, 0
        ok, err = analista.addRequest_withObserver_error_(richiesta, chi, None)
        if not ok:
            raise RuntimeError(lang.t("sound classifier: {error}", error=err))
        analista.analyze()
        return {k: v / max(chi.n, 1) for k, v in chi.voti.items()}


_classe = None


def _osservatore(base, objc):
    global _classe
    if _classe is None:
        class PlakOrecchio(base, protocols=[objc.protocolNamed("SNResultsObserving")]):
            def request_didProduceResult_(self, richiesta, esito):
                self.n += 1
                for c in esito.classifications():
                    self.voti[str(c.identifier())] = self.voti.get(str(c.identifier()), 0.0) + float(c.confidence())
        _classe = PlakOrecchio
    return _classe
