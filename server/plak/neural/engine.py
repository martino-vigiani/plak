"""ACE-Step 1.5 XL turbo su Apple Silicon. Gira SOLO nel venv neurale (vedi install.py), dentro worker.py.

Usa il codice ufficiale a commit bloccato (cartella src/) come libreria, senza trust_remote_code.
Cambia quattro cose rispetto al loro handler:
  - il decoder di diffusione esiste solo in MLX, a 8 bit: a parità di seme suona come l'originale
    (attacchi 0,99, armonia 0,98-1,00) e il processo occupa 8 GB invece di 40;
  - il VAE lavora a pezzi, senza cuciture, e decodifica un blocco della rete alla volta: la memoria non cresce con la durata;
  - il ciclo di diffusione segnala i passi veri, si può fermare a metà e parte anche da un audio
    rumoreggiato (cover_noise, che nella strada MLX ufficiale viene ignorato);
  - niente normalizzazione del livello: l'audio esce come lo decodifica il VAE.
"""
from __future__ import annotations

import gc
import json
import os
from pathlib import Path
from typing import Callable

import mlx.core as mx
import mlx.nn as nn
import numpy as np
import torch
from acestep.constants import TASK_INSTRUCTIONS
from acestep.handler import AceStepHandler
from acestep.models.mlx import dit_model
from acestep.models.mlx.dcw_correction_mlx import apply_mlx_dcw
from acestep.models.mlx.dit_generate import (
    _mlx_repaint_boundary_blend,
    _mlx_repaint_step_injection,
    get_timestep_schedule,
)
from transformers import AutoModel, AutoTokenizer

from plak.core.lang import t

RATE = 48_000
HOP = 1920  # campioni per frame latente: 25 al secondo
HALF = mx.bfloat16
DECODE_CORE, DECODE_MARGIN = 100, 25  # frame latenti: 4 s più 1 s per lato
# Il lavoro sta sulla GPU: alla CPU restano solo le copie. La cache di MLX senza limite arrivava a 14 GB.
torch.set_num_threads(max(1, min(4, int(os.environ.get("PLAK_THREADS", 4)))))
mx.set_cache_limit(1_000_000_000)


class Cancelled(BaseException):
    """BaseException di proposito: il codice ufficiale cattura Exception e ripiegherebbe su PyTorch."""


def _tiled(fn, x, core: int, margin: int):
    """Applica il VAE a pezzi: la memoria dipende dal pezzo, non dalla durata del brano.

    `margin` copre il campo visivo della rete, così i pezzi combaciano senza cuciture."""
    total, parts = x.shape[1], []
    for start in range(0, total, core):
        end = min(start + core, total)
        first, last = max(0, start - margin), min(total, end + margin)
        y = fn(x[:, first:last])
        scale = y.shape[1] / (last - first)
        parts.append(np.array(y[:, round((start - first) * scale): round((end - first) * scale)].astype(mx.float32)))
        del y
        mx.clear_cache()
    return mx.array(np.concatenate(parts, axis=1))


def _in_steps(*parts):
    """Gli stessi conti un blocco alla volta: compilata intera, la rete tiene in memoria tutti i passaggi insieme."""
    compiled = [mx.compile(part) for part in parts]

    def run(x):
        for part in compiled:
            x = part(x)
            mx.eval(x)
        return x

    return run


def _keep_half_precision() -> None:
    """Tempo e RoPE si calcolano in float32 ma escono in bfloat16, sennò tutto il modello sale a float32."""
    time_call = dit_model.MLXTimestepEmbedding.__call__
    rope_call = dit_model.MLXRotaryEmbedding.__call__

    def cast(call):
        return lambda self, x: tuple(a.astype(HALF) for a in call(self, x))

    dit_model.MLXTimestepEmbedding.__call__ = cast(time_call)
    dit_model.MLXRotaryEmbedding.__call__ = cast(rope_call)


_keep_half_precision()


def quantize(decoder) -> None:
    """8 bit sui blocchi del trasformatore. install.py scrive i pesi con gli stessi numeri, Engine li rilegge."""
    nn.quantize(decoder, group_size=64, bits=8,
                class_predicate=lambda path, module: path.startswith("layers.") and hasattr(module, "to_quantized"))


def _load_condition_model(folder: Path):
    """Il modello PyTorch senza decoder: encoder di testo, parole e timbro, più il tokenizer audio."""
    from acestep.models.common.configuration_acestep_v15 import AceStepConfig
    from acestep.models.xl_turbo import modeling_acestep_v15_xl_turbo as code
    from safetensors.torch import load_file
    from transformers.modeling_utils import no_init_weights

    raw = json.loads((folder / "config.json").read_text())
    config = AceStepConfig(**{k: v for k, v in raw.items() if k not in ("architectures", "auto_map")})
    config._attn_implementation = "sdpa"
    full_decoder = code.AceStepDiTModel
    code.AceStepDiTModel = lambda _config: torch.nn.Identity()
    try:
        with no_init_weights():
            model = code.AceStepConditionGenerationModel(config)
    finally:
        code.AceStepDiTModel = full_decoder
    state = load_file(folder / "cond.safetensors")
    missing, unexpected = model.load_state_dict(state, strict=False, assign=True)  # dal file alla GPU, senza copia in RAM
    if missing or unexpected:
        raise RuntimeError(t("Incomplete weights in {name}: {missing} {unexpected}", name=folder.name, missing=missing[:3], unexpected=unexpected[:3]))
    return model.to("mps", torch.bfloat16).eval()


class Engine(AceStepHandler):
    def __init__(self, models: Path):
        super().__init__()
        self.device = "mps"
        self.dtype = torch.bfloat16
        self.disable_tqdm = True
        self._on_step: Callable[[int, int], None] = lambda i, n: None
        self._on_decode: Callable[[], None] = lambda: None
        self._cover_noise = 0.0
        self._load_vae_model(checkpoint_dir=str(models), device="cpu", compile_model=False)
        self.vae.to("cpu", torch.float32)
        if not self._init_mlx_vae():
            raise RuntimeError(t("The MLX audio decoder did not start"))
        decoder = self.mlx_vae.decoder
        self._mlx_compiled_decode = _in_steps(decoder.conv1, *decoder.block, lambda x: decoder.conv2(decoder.snake1(x)))
        self.vae.to("meta")  # da qui in poi lavora solo la copia MLX
        text = str(models / "Qwen3-Embedding-0.6B")
        self.text_tokenizer = AutoTokenizer.from_pretrained(text)
        self.text_encoder = AutoModel.from_pretrained(text, dtype=self.dtype).to("mps", self.dtype).eval()
        self._load_dit(models / "xl-turbo")
        self.free_cache()

    def _load_dit(self, folder: Path) -> None:
        self.model = _load_condition_model(folder)
        self.config = self.model.config
        self.silence_latent = (
            torch.load(folder / "silence_latent.pt", weights_only=True).transpose(1, 2).to("mps", self.dtype)
        )
        decoder = dit_model.MLXDiTDecoder.from_config(self.config)
        quantize(decoder)
        decoder.load_weights(str(folder / "decoder-q8.safetensors"))  # stretto: errore se manca o avanza qualcosa
        mx.eval(decoder.parameters())
        decoder.materialize_static_buffers()
        self.mlx_decoder = decoder
        self.use_mlx_dit = True

    def free_cache(self) -> None:
        gc.collect()
        mx.clear_cache()
        torch.mps.empty_cache()

    # --- diffusione ---

    def _mlx_run_diffusion(self, encoder_hidden_states, encoder_attention_mask, context_latents, src_latents,
                           seed, shift=3.0, infer_steps=None, audio_cover_strength=1.0,
                           encoder_hidden_states_non_cover=None, context_latents_non_cover=None,
                           dcw_enabled=True, dcw_mode="double", dcw_scaler=0.05, dcw_high_scaler=0.02,
                           repaint_mask=None, clean_src_latents=None, repaint_crossfade_frames=10,
                           repaint_injection_ratio=0.5, **_):
        def to_mx(t):
            return None if t is None else mx.array(t.detach().cpu().float().numpy())

        torch.mps.empty_cache()
        n, frames, dim = src_latents.shape
        cond = to_mx(encoder_hidden_states).astype(HALF)
        ctx = to_mx(context_latents).astype(HALF)
        cond_free, ctx_free = to_mx(encoder_hidden_states_non_cover), to_mx(context_latents_non_cover)
        noise = mx.concatenate([mx.random.normal((1, frames, dim), key=mx.random.key(int(s))) for s in seed])
        steps = get_timestep_schedule(shift, None, infer_steps=infer_steps)
        x = noise
        if self._cover_noise > 0:
            # parte dall'originale rumoreggiato: più alto, più resta dell'audio di partenza
            begin = min(range(len(steps)), key=lambda i: abs(steps[i] - (1 - self._cover_noise)))
            steps = steps[begin:]
            x = steps[0] * noise + (1 - steps[0]) * to_mx(src_latents)

        mask = clean = None
        if repaint_mask is not None and clean_src_latents is not None:
            mask_np = repaint_mask.detach().cpu().numpy().astype(bool)
            mask, clean = mx.array(mask_np), to_mx(clean_src_latents)
            inject_until = round(repaint_injection_ratio * len(steps))

        cover_steps = int(len(steps) * audio_cover_strength)
        cache = dit_model.MLXCrossAttentionCache()
        for i, t in enumerate(steps):
            self._on_step(i, len(steps))
            if i == cover_steps and cond_free is not None:
                cond, ctx = cond_free.astype(HALF), ctx_free.astype(HALF)
                cache = dit_model.MLXCrossAttentionCache()
            now = mx.full((n,), t)
            v, cache = self.mlx_decoder(
                hidden_states=x.astype(HALF), timestep=now, timestep_r=now,
                encoder_hidden_states=cond, context_latents=ctx, cache=cache, use_cache=True)
            v = v.astype(mx.float32)
            t_next = steps[i + 1] if i + 1 < len(steps) else 0.0
            before, x = x, x - v * (t - t_next)
            if dcw_enabled:
                x = apply_mlx_dcw(x, before - v * t, t_curr=t, enabled=True, mode=dcw_mode,
                                  scaler=dcw_scaler, high_scaler=dcw_high_scaler, wavelet="haar")
            if mask is not None and i < inject_until:
                x = _mlx_repaint_step_injection(x, clean, mask, t_next, noise)
            mx.eval(x)
        self._on_step(len(steps), len(steps))
        if mask is not None and repaint_crossfade_frames > 0:
            x = _mlx_repaint_boundary_blend(x, clean, mask_np, repaint_crossfade_frames)
        return {"target_latents": torch.from_numpy(np.array(x)), "time_costs": {}}

    # --- VAE a pezzi ---

    def _mlx_encode_single(self, audio, pbar=None, encode_fn=None):
        return _tiled(encode_fn or self._resolve_mlx_encode_fn(), audio, 8 * RATE, RATE)

    def _mlx_decode_single(self, latents, decode_fn=None):
        decode = decode_fn or self._resolve_mlx_decode_fn()

        def tick(chunk):
            self._on_decode()
            return decode(chunk)

        return _tiled(tick, latents, DECODE_CORE, DECODE_MARGIN)

    # --- uso ---

    def run(self, *, task: str, caption: str, seeds: list[int], source: np.ndarray | None = None,
            reference: np.ndarray | None = None, duration: float = 30.0, lyrics: str = "[Instrumental]",
            language: str = "unknown", bpm: float | None = None, key: str = "", meter: str = "4",
            start: float | None = None, end: float | None = None, steps: int = 8, cover_strength: float = 1.0,
            cover_noise: float = 0.0, repaint_strength: float = 0.5, explicit_mask: bool = False,
            on_step: Callable[[int, int], None] | None = None,
            on_decode: Callable[[], None] | None = None) -> list[np.ndarray]:
        """Audio in ingresso e in uscita: float32 (frames, 2) a 48 kHz. Un risultato per ogni seme."""
        self._on_step = on_step or (lambda i, n: None)
        self._on_decode = on_decode or (lambda: None)
        self._cover_noise = cover_noise
        n = len(seeds)
        if source is None:
            frames = int(np.ceil(duration * RATE / HOP)) * HOP
            wav = torch.zeros(2, frames)
        else:
            wav = torch.from_numpy(np.ascontiguousarray(source.T, dtype=np.float32))
            frames = wav.shape[1]
            wav = torch.nn.functional.pad(wav, (0, -frames % HOP))
        ranged = task == "repaint"
        meta = self._build_metadata_dict(round(bpm) if bpm else None, key, meter, wav.shape[1] / RATE)
        refs = None
        if reference is not None:
            ref = torch.from_numpy(np.ascontiguousarray(reference.T, dtype=np.float32))
            refs = [[ref] for _ in range(n)]
        mx.random.seed(int(seeds[0]))  # il VAE campiona: stesso seme, stesso risultato
        with torch.inference_mode():
            out = self.service_generate(
                captions=[caption] * n, lyrics=[lyrics] * n, metas=[meta] * n, vocal_languages=[language] * n,
                target_wavs=torch.stack([wav] * n), refer_audios=refs, seed=seeds,
                repainting_start=[start or 0.0] * n if ranged else None,
                repainting_end=[end or wav.shape[1] / RATE] * n if ranged else None,
                instructions=[TASK_INSTRUCTIONS[task]] * n, task_type=task, infer_steps=steps, guidance_scale=1.0,
                shift=3.0, audio_cover_strength=cover_strength, dcw_enabled=None,
                chunk_mask_modes=["explicit" if explicit_mask else "auto"] * n,
                repaint_injection_ratio=1 - repaint_strength,
                repaint_crossfade_frames=round(25 * (1 - repaint_strength)),
            )
            mx.clear_cache()  # la memoria della diffusione non si somma a quella del VAE
            latents = out["target_latents"].transpose(1, 2).float()
            if not torch.isfinite(latents).all():
                raise RuntimeError(t("The model produced invalid values"))
            audio = self._mlx_vae_decode(latents).numpy()
        self.free_cache()
        return [np.ascontiguousarray(a.T[:frames]) for a in audio]
