"""Scorciatoie per i trascrittori, solo nel loro venv: stessi pesi e stessi conti, senza i giri a vuoto.

I due modelli passavano quasi tutto il tempo a lanciare migliaia di operazioni minuscole sulla GPU:
Transkun per cercare il percorso migliore un fotogramma alla volta, YourMT3 per generare a vuoto i canali
già finiti (12 su 13, con un solo strumento) e per chiedere alla GPU chi va a quale esperto.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
import torch

EOS, PAD = 1, 0


def best_path(score, noise, start=None) -> list[list[tuple[int, int]]]:
    """`viterbiBackward` di Transkun in numpy: un solo passaggio dalla GPU, poi memoria contigua."""
    frames, _, lanes = score.shape
    s = score.permute(1, 2, 0).contiguous().float().cpu().numpy()  # [inizio, tasto, fine]
    rest = noise.float().cpu().numpy()
    single = np.einsum("iji->ij", s)  # note lunghe un fotogramma solo
    keep = single > 0
    best = np.zeros((lanes, frames), np.float32)  # quanto vale, da qui alla fine
    choice = np.zeros((frames, lanes), np.int32)  # -1 = silenzio, altrimenti distanza della fine - 1
    best[:, -1] = single[-1] * keep[-1]
    lane = np.arange(lanes)
    for i in range(frames - 2, -1, -1):
        held = best[:, i + 1:] + s[i, :, i + 1:]
        at = held.argmax(1)
        value, skip = held[lane, at], best[:, i + 1] + rest[i]
        choice[i] = np.where(skip >= value, -1, at)
        best[:, i] = np.maximum(skip, value) + single[i] * keep[i]
    out = []
    for k in range(lanes):
        j, found = start[k] if start is not None else 0, []
        while j < frames - 1:
            if keep[j, k]:
                found.append((j, j))
            if choice[j, k] < 0:
                j += 1
            else:
                end = j + 1 + int(choice[j, k])
                found.append((j, end))
                j = end
        if keep[-1, k]:
            found.append((frames - 1, frames - 1))
        out.append(found)
    return out


def in_pieces(spectrum: Callable, frames: int = 128) -> Callable:
    """Lo spettro di Transkun pochi fotogrammi alla volta: su 16 s insieme la GPU teneva 2 GB di passaggi."""
    return lambda self, x: torch.cat([spectrum(self, part) for part in x.split(frames, -2)], -3)


def experts(self, hidden: torch.Tensor):
    """Il blocco MoE di YourMT3: i gettoni si ordinano per esperto e la GPU si interroga una volta, non sedici."""
    shape = hidden.shape
    x = hidden.reshape(-1, shape[-1])
    logits = self.gate(x)
    weight, chosen = torch.topk(torch.softmax(logits.float(), 1), self.top_k, dim=-1)
    weight = (weight / weight.sum(-1, keepdim=True)).to(x.dtype).reshape(-1)
    chosen = chosen.reshape(-1)
    order = torch.argsort(chosen)
    counts = torch.nn.functional.one_hot(chosen, self.num_experts).sum(0).tolist()
    token = order // self.top_k
    parts = torch.split(x[token], counts)
    done = torch.cat([self.experts[i](p) for i, p in enumerate(parts) if len(p)])
    out = torch.zeros_like(x).index_add_(0, token, done * weight[order, None])
    return out.reshape(shape), logits


def listen(net, audio: torch.Tensor) -> torch.Tensor:
    """Segmenti (n, 1, campioni) → quello che il modello ne ha capito (n, canali, tempi, 512)."""
    return net.pre_decoder(net.encoder(inputs_embeds=net.pre_encoder(net.spectrogram(audio)))["last_hidden_state"])


def tokens(net, hidden: torch.Tensor, limit: int = 1024, every: int = 4) -> np.ndarray:
    """→ gettoni (n, canali, lunghezza). Ogni `every` passi escono dal lotto le voci finite:
    il risultato è lo stesso, ma si passa da centinaia di voci a poche decine."""
    n, channels = hidden.shape[:2]
    hidden = hidden.flatten(0, 1)
    stack, embed, head = net.decoder.decoder, net.embed_tokens, net.lm_head
    now = torch.zeros((n * channels, 1), dtype=torch.long, device=hidden.device)
    past, alive, live = None, torch.arange(n * channels, device=hidden.device), None
    out = np.full((n * channels, limit), PAD, np.int64)
    written: list[torch.Tensor] = []
    at = 0
    for step in range(limit):
        made = stack(inputs_embeds=embed(now), encoder_hidden_states=hidden, past_key_values=past, use_cache=True, return_dict=True)
        past = made["past_key_values"]
        now = head(made["last_hidden_state"]).argmax(-1)
        written.append(now)
        if len(written) < (1 if step < 3 else every) and step < limit - 1:
            continue
        block = torch.cat(written, 1).cpu().numpy()
        rows = alive.cpu().numpy() if live is None else live
        ended = (block == EOS).any(1)
        for r, line in zip(rows, block):
            stop = np.flatnonzero(line == EOS)
            line = line[:stop[0] + 1] if len(stop) else line
            out[r, at:at + len(line)] = line
        at += block.shape[1]
        written = []
        if ended.all():
            break
        live = rows[~ended]
        if ended.any():
            stay = torch.from_numpy(np.flatnonzero(~ended)).to(hidden.device)
            hidden, now = hidden[stay], now[stay]
            past = tuple(tuple(t[stay] for t in layer) for layer in past)
    return out[:, :max(1, at)].reshape(n, channels, -1)


def transcribe(adapter, x: np.ndarray, batch: int, say: Callable[[float], None], group: int = 2):
    """L'audio intero (16 kHz) → MidiFile. I segmenti (2 s) muti non si calcolano; gli altri si ascoltano
    `group` alla volta, che è anche il passo dell'avanzamento e decide quanta memoria serve (8 insieme: 5 GB,
    2: 2,4 GB, stesse note), e si scrivono `batch` alla volta."""
    from mt3_infer.models.yourmt3.model.ff_layer import MixtralSparseMoeBlock

    MixtralSparseMoeBlock.forward = experts
    net = adapter.model
    size = net.audio_cfg["input_frames"]
    count = max(1, -(-len(x) // size))
    pieces = np.pad(x, (0, count * size - len(x))).reshape(count, 1, size).astype(np.float32)
    loud = np.flatnonzero(np.abs(pieces).max((1, 2)) > 1e-4)
    rows: list = [None] * count
    with torch.inference_mode():
        for i in range(0, len(loud), batch):
            which = loud[i:i + batch]
            heard = []
            for k in range(0, len(which), group):
                heard.append(listen(net, torch.from_numpy(pieces[which[k:k + group]]).to(adapter.device_str)))
                if adapter.device_str == "mps":
                    torch.mps.synchronize()  # sennò l'avanzamento conterebbe lavoro solo messo in coda
                say((i + 0.75 * min(k + group, len(which))) / len(loud))
            for w, made in zip(which, tokens(net, torch.cat(heard))):
                rows[w] = made[None]
            say((i + len(which)) / len(loud))
        empty = np.full((1, net.task_manager.num_decoding_channels, 1), EOS, np.int64)
        return adapter.decode([r if r is not None else empty for r in rows])
