"""Gira nel venv di chi legge le parole (mai importato dal demone).

uso: python -I lyrics_worker.py <richiesta.json>   {audio: nome della memoria comune (media/servizio.py), samples: quanti, mono 16 kHz, model, language, hint, spans, out}
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../media"))
from servizio import condivisa  # noqa: E402

OUT = sys.stdout
sys.stdout = sys.stderr         # le librerie stampano: il canale verso Plak resta uno solo


def say(part: float) -> None:
    OUT.write(f"@{part:.3f}\n")
    OUT.flush()


def holes(audio: np.ndarray, words: list[dict], least: float = 0.6, most: int = 16) -> list[tuple[float, float]]:
    """I tratti cantati forte in cui non c'è nessuna parola, i più lunghi: [(inizio, fine)] in secondi."""
    hop = 320
    n = len(audio) // hop
    if not n:
        return []
    level = np.sqrt(np.mean(audio[:n * hop].reshape(n, hop) ** 2, axis=1))
    loud = level > 0.12 * np.percentile(level, 95)
    for w in words:
        loud[max(0, int((w["start"] - 0.1) * 50)):int((w["end"] + 0.1) * 50) + 1] = False
    runs: list[list[int]] = []
    for i in np.flatnonzero(loud):
        if runs and i - runs[-1][1] <= 12:
            runs[-1][1] = int(i) + 1
        else:
            runs.append([int(i), int(i) + 1])
    found = [(a / 50, b / 50) for a, b in runs if loud[a:b].sum() / 50 >= least]
    return sorted(sorted(found, key=lambda r: r[0] - r[1])[:most])


def quick_attention() -> None:
    """mlx_whisper calcola l'attenzione a pezzi: l'operazione unica di MLX fa lo stesso conto in un quarto del tempo.
    I punteggi servono solo per mettere le parole nel tempo: MLX li calcola soltanto se qualcuno li legge."""
    import mlx.core as mx
    from mlx_whisper.whisper import MultiHeadAttention

    def attend(self, q, k, v, mask=None):
        q, k, v = (t.reshape(*t.shape[:2], self.n_head, -1).transpose(0, 2, 1, 3) for t in (q, k, v))
        scale, n = q.shape[-1] ** -0.5, q.shape[2]
        mask = None if mask is None else mask[:n, :n].astype(q.dtype)
        out = mx.fast.scaled_dot_product_attention(q, k, v, scale=scale, mask=mask)
        return out.transpose(0, 2, 1, 3).flatten(2), (q * scale) @ k.swapaxes(-1, -2)

    MultiHeadAttention.qkv_attention = attend


def main() -> None:
    import mlx.core as mx
    import mlx_whisper

    quick_attention()
    mx.set_cache_limit(256 << 20)       # senza limite Metal si tiene altri 2 GB di memoria già usata, oltre ai 3 del modello
    job = json.load(open(sys.argv[1]))
    audio = np.frombuffer(condivisa(job["audio"], 4 * job["samples"]), np.float32)
    # pezzi vicini insieme, fino a mezzo minuto: abbastanza contesto per capire, niente silenzi lunghi
    groups: list[list[float]] = []
    for a, b in job["spans"]:
        if groups and b - groups[-1][0] < 28 and a - groups[-1][1] < 4:
            groups[-1][1] = b
        else:
            groups.append([a, b])
    language, words, row = job["language"], [], 0
    if language is None:        # la lingua si decide sul pezzo più lungo, non sulle prime sillabe
        a, b = max(groups, key=lambda g: g[1] - g[0])
        language = mlx_whisper.transcribe(audio[int(a * 16000):int(min(b, a + 28) * 16000)], path_or_hf_repo=job["model"], temperature=0.0,
                                          condition_on_previous_text=False)["language"]
    def listen(a: float, b: float) -> list[dict]:
        nonlocal row
        got = mlx_whisper.transcribe(audio[int(a * 16000):int(b * 16000)], path_or_hf_repo=job["model"], language=language, word_timestamps=True,
                                     condition_on_previous_text=False, initial_prompt=job["hint"], hallucination_silence_threshold=2.0)
        out = []
        for part in got["segments"]:
            row += 1
            if part["compression_ratio"] > 3 or (part["no_speech_prob"] > 0.8 and part["avg_logprob"] < -1):
                continue
            out += [{"start": float(a + w["start"]), "end": float(a + w["end"]), "text": w["word"], "sure": float(w["probability"]), "row": row} for w in part.get("words", [])]
        return out

    for i, (a, b) in enumerate(groups):
        words += listen(a, b)
        say(0.8 * (i + 1) / len(groups))
    # Su un pezzo lungo il modello a volte salta un verso intero: dove la voce c'è e le parole no, si riascolta da vicino.
    empty = holes(audio, words)
    for i, (a, b) in enumerate(empty):
        near = listen(max(0.0, a - 4), min(len(audio) / 16000, b + 4))
        words += [w for w in near if a - 0.25 < (w["start"] + w["end"]) / 2 < b + 0.25 and w["sure"] > 0.25
                  and not any(min(w["end"], x["end"]) - max(w["start"], x["start"]) > 0.4 * (w["end"] - w["start"]) for x in words)]
        say(0.8 + 0.2 * (i + 1) / len(empty))
    with open(job["out"], "w") as f:
        json.dump({"language": language, "words": words}, f, ensure_ascii=False)


if __name__ == "__main__":
    main()
