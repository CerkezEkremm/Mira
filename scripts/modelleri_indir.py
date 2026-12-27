"""Mira'nın modellerini herkese açık kaynaklarından models/ altına indirir (toplam ~3,6 GB).

  python scripts/modelleri_indir.py          # ses tanıma, uyandırma, Pocket sesi
  python scripts/modelleri_indir.py --enpe   # isteğe bağlı Enpe sesi de (~160 MB)
Var olan dosyalar yeniden indirilmez. Sohbet modeli ayrıca: ollama pull qwen3:4b-instruct-2507-q4_K_M
"""
from __future__ import annotations

import argparse
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "models"
VOSK = "vosk-model-small-tr-0.3"
VOSK_URL = f"https://alphacephei.com/vosk/models/{VOSK}.zip"
HUGGING_FACE = [
    ("turkish-sa-asr/bitig-large-v1.0-ct2", "bitig-large-v1.0-ct2", None),
    ("wite-tech/pocket-tts-turkish", "pocket-tr",
     ["README.md", "config.yaml", "model.safetensors", "tokenizer.model", "voices/female_*.wav"]),
]
ENPE = ("Enpeai/enpe-ai-tts", "enpe", ["LICENSE", "onnx_studio/*"])


def vosk() -> None:
    if (MODELS / VOSK).is_dir():
        print(f"Var: {VOSK}")
        return
    print(f"İndiriliyor: {VOSK}")
    with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
        archive = Path(tmp) / "vosk.zip"
        with urllib.request.urlopen(VOSK_URL, timeout=60) as r, archive.open("wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        (Path(tmp) / VOSK).rename(MODELS / VOSK)


def main() -> None:
    ap = argparse.ArgumentParser(description="Mira modellerini indirir")
    ap.add_argument("--enpe", action="store_true", help="isteğe bağlı Enpe sesini de indir")
    a = ap.parse_args()
    from huggingface_hub import snapshot_download

    MODELS.mkdir(exist_ok=True)
    for repo, folder, patterns in HUGGING_FACE + ([ENPE] if a.enpe else []):
        print(f"İndiriliyor: {repo}")
        snapshot_download(repo, local_dir=MODELS / folder, allow_patterns=patterns)
    vosk()
    print("Modeller hazır.")


if __name__ == "__main__":
    main()
