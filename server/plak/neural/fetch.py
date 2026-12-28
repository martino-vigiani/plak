"""Scarica i pesi di ACE-Step 1.5 XL turbo a revisione bloccata, ne controlla lo sha256 e li lascia nel formato del worker.

Il checkpoint ufficiale è in float32 (20 GB). Si usa la stessa cosa già arrotondata a bfloat16 da
Comfy-Org (10 GB), confrontata a campione con l'originale: stesse 829 chiavi, scarto massimo 2^-8, cioè
solo l'arrotondamento. Configurazione e latente del silenzio vengono dal repo ufficiale.
Lo lancia setup.sh con il Python del venv neurale. In xl-turbo/ restano:
  decoder-q8.safetensors  il trasformatore di diffusione a 8 bit, per MLX (4,5 GB)
  cond.safetensors        encoder delle condizioni e tokenizer audio, per PyTorch (1,6 GB)
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import mlx.core as mx
from huggingface_hub import hf_hub_download

sys.path.insert(1, str(Path(__file__).resolve().parents[2]))  # Plak’s server, only for `plak.core.lang` (standard library)
from plak.core.lang import t  # noqa: E402

# huggingface.co/ACE-Step reindirizza a ACE-Music. Licenza MIT per tutti.
DIT = ("ACE-Music/acestep-v15-xl-turbo", "d4a0b288b83ebb7e25a8c0b32c573c22e134e8ee")
BF16 = ("Comfy-Org/ACE-Step-1.5", "371bb1680f8c88d8c1083f6ffb6330d3d55bff76")
BF16_FILE = "split_files/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors"
SHARED = ("ACE-Music/Ace-Step1.5", "19671f406d603126926c1b7e2adc169acbcade22")
SHA256 = {
    "config.json": "e3665376d46477cbd3e76203cd4e241f11a6a6bb5f88464c49f3c6aae51a918b",
    "silence_latent.pt": "a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b",
    BF16_FILE: "86a1afb0a1f711f0e3304ff65d874df3ae6783db683dcf982513fb9b6d14ae71",
}
SHARED_FILES = {
    "vae/config.json": "14e019904df567f26df750317a70e2bd08f9f8f3c40ff4a24c97d1cd3f20ccd2",
    "vae/diffusion_pytorch_model.safetensors": "da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0",
    "Qwen3-Embedding-0.6B/config.json": "bb23c1607cfe059a58d8f0196cf1cebb52082b1056b8e358a579da80a5759420",
    "Qwen3-Embedding-0.6B/model.safetensors": "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    "Qwen3-Embedding-0.6B/tokenizer.json": "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
    "Qwen3-Embedding-0.6B/tokenizer_config.json": "443bfa629eb16387a12edbf92a76f6a6f10b2af3b53d87ba1550adfcf45f7fa0",
    "Qwen3-Embedding-0.6B/special_tokens_map.json": "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd",
    "Qwen3-Embedding-0.6B/added_tokens.json": "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680",
    "Qwen3-Embedding-0.6B/vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "Qwen3-Embedding-0.6B/merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
}


def verify(path: Path, expected: str) -> Path:
    """Il file com'era alla revisione provata; se non corrisponde si cancella, e al prossimo giro si riscarica."""
    with open(path, "rb") as f:
        found = hashlib.file_digest(f, "sha256").hexdigest()
    if found != expected:
        from plak.core.lang import t  # here too: the tests run this function on its own

        path.unlink()
        raise SystemExit(t("{name}: the downloaded file does not match the expected one. Run setup.sh again.", name=path.name))
    return path


def _to_mlx(name: str, value: mx.array) -> tuple[str, mx.array]:
    """Nomi e assi come in acestep/models/mlx/dit_convert.py."""
    if name.startswith("proj_in.1."):
        name = name.replace("proj_in.1.", "proj_in.")
        if name.endswith(".weight"):
            value = value.swapaxes(1, 2)
    elif name.startswith("proj_out.1."):
        name = name.replace("proj_out.1.", "proj_out.")
        if name.endswith(".weight"):
            value = value.transpose(1, 2, 0)
    return name, value


def save_decoder(weights: dict[str, mx.array], config: dict, file: Path) -> None:
    from acestep.models.common.configuration_acestep_v15 import AceStepConfig
    from acestep.models.mlx.dit_model import MLXDiTDecoder
    from engine import quantize
    from mlx.utils import tree_flatten

    decoder = MLXDiTDecoder.from_config(AceStepConfig(
        **{k: v for k, v in config.items() if k not in ("architectures", "auto_map")}))
    decoder.load_weights(list(weights.items()))
    quantize(decoder)
    mx.save_safetensors(str(file), dict(tree_flatten(decoder.parameters())))


def fetch_dit(dest: Path) -> None:
    out = dest / "xl-turbo"
    if (out / "ok").exists():
        print(t("Model already in place"))
        return
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    tmp = dest / "download"  # resta se la rete cade: il prossimo giro riprende da lì
    for file in ("config.json", "silence_latent.pt"):
        shutil.copy(verify(Path(hf_hub_download(DIT[0], file, revision=DIT[1], local_dir=tmp)), SHA256[file]), out / file)
    print(t("Downloading the model: 10 GB, 6 remain afterwards"), flush=True)
    weights = verify(Path(hf_hub_download(BF16[0], BF16_FILE, revision=BF16[1], local_dir=tmp)), SHA256[BF16_FILE])
    decoder, cond = {}, {}
    for key, value in mx.load(str(weights)).items():
        if not key.startswith("decoder."):
            cond[key] = value
        elif "rotary_emb" not in key:
            name, value = _to_mlx(key.removeprefix("decoder."), value)
            decoder[name] = value
    mx.save_safetensors(str(out / "cond.safetensors"), cond, metadata={"format": "pt"})
    save_decoder(decoder, json.loads((out / "config.json").read_text()), out / "decoder-q8.safetensors")
    (out / "ok").write_text(f"{DIT[1]}\n{BF16[1]}\n")


def fetch_shared(dest: Path) -> None:
    repo, rev = SHARED
    for file, expected in SHARED_FILES.items():
        verify(Path(hf_hub_download(repo, file, revision=rev, local_dir=dest)), expected)
    shutil.rmtree(dest / ".cache", ignore_errors=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    fetch_shared(root)
    fetch_dit(root)
    shutil.rmtree(root / "download", ignore_errors=True)
