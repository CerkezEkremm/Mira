"""VRAM bütçesi: Whisper (STT) + Ollama sohbet modeli aynı anda. Ayrıca sohbette ilk token süresi.

  python benchmarks/vram.py --model qwen3:4b-instruct-2507-q4_K_M
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.stt import STT  # noqa: E402

API = "http://127.0.0.1:11434"


def vram() -> tuple[int, int]:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.split(",")
    return int(out[0]), int(out[1])


def post(path: str, body: dict, stream: bool = False):
    req = urllib.request.Request(API + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=120)


def unload(model: str) -> None:
    post("/api/generate", {"model": model, "keep_alive": 0}).read()


def chat_ttft(model: str, prompt: str, ctx: int) -> tuple[float, float, int, str]:
    """İlk token süresi, toplam süre, token sayısı, metin."""
    body = {"model": model, "stream": True, "keep_alive": "10m",
            "options": {"num_ctx": ctx, "temperature": 0.6, "num_predict": 160},
            "messages": [{"role": "system", "content": "Sen Mira'sın: kısa, net, Türkçe konuşan bir masaüstü asistanı."},
                         {"role": "user", "content": prompt}]}
    t0 = time.perf_counter()
    first, n, text = None, 0, []
    with post("/api/chat", body) as r:
        for line in r:
            d = json.loads(line)
            piece = d.get("message", {}).get("content", "")
            if piece and first is None:
                first = time.perf_counter() - t0
            if piece:
                n += 1
                text.append(piece)
            if d.get("done"):
                break
    return first or 0.0, time.perf_counter() - t0, n, "".join(text).strip()


ap = argparse.ArgumentParser()
ap.add_argument("--model", default="qwen3:4b-instruct-2507-q4_K_M")
ap.add_argument("--ctx", type=int, default=4096)
ap.add_argument("--stt", help="STT model klasörü (varsayılan: settings.toml)")
a = ap.parse_args()

unload(a.model)
time.sleep(2)
base, total = vram()
print(f"Başlangıç VRAM: {base} / {total} MiB (Mira dışı: masaüstü, tarayıcı vb.)")

s = dict(config.load()["stt"])
s["model_path"] = str(config.resolve(a.stt or s["model_path"]))
stt = STT(**s)
v_stt, _ = vram()
print(f"+ {Path(s['model_path']).name} {s['compute_type']}: +{v_stt - base} MiB → {v_stt} MiB")

t = time.perf_counter()
post("/api/generate", {"model": a.model, "prompt": "", "keep_alive": "10m", "options": {"num_ctx": a.ctx}}).read()
load_s = time.perf_counter() - t
time.sleep(1)
v_llm, _ = vram()
ps = json.loads(urllib.request.urlopen(API + "/api/ps").read())
on_gpu = [(m["name"], m.get("size_vram", 0), m.get("size", 0)) for m in ps.get("models", [])]
print(f"+ {a.model} (num_ctx {a.ctx}): +{v_llm - v_stt} MiB → {v_llm} MiB | yükleme {load_s:.1f} sn")
for name, sv, sz in on_gpu:
    print(f"  Ollama: {name} GPU'da {sv / 2**20:.0f} MiB / toplam {sz / 2**20:.0f} MiB ({100 * sv / max(sz, 1):.0f}% GPU)")
print(f"Mira toplamı: {v_llm - base} MiB | boş kalan: {total - v_llm} MiB")

for p in ("Merhaba Mira, nasılsın?", "Kuantum bilgisayar nedir, iki cümleyle anlat."):
    ft, tt, n, txt = chat_ttft(a.model, p, a.ctx)
    print(f"\nSoru: {p}\n  ilk token {1000 * ft:.0f} ms | toplam {tt:.1f} sn | {n} parça ({n / max(tt - ft, 1e-3):.0f}/sn)\n  Cevap: {txt[:220]}")
