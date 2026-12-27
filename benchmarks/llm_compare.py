"""Sohbet modeli karşılaştırması: ses tanıma ekran kartındayken (gerçek VRAM durumu) ilk cümle süresi, hız, VRAM, cevaplar.

python benchmarks/llm_compare.py qwen3:4b-instruct-2507-q4_K_M qwen3:8b [--no-stt]
Sınır (kullanıcıyla konuşuldu): ilk cümle < 1 sn, üretim ≥ 15 token/sn, model tamamen ekran kartında.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from llm import SYSTEM, _SENT_END  # noqa: E402

URL = "http://127.0.0.1:11434"
PROMPTS = [
    "Nasılsın Mira?",
    "Bugün çok yoruldum, toplantılar bitmek bilmedi.",
    "Bana kısaca kara deliklerin nasıl oluştuğunu anlatır mısın?",
    "Akşam yemeği için hızlı bir şey önerir misin?",
    "Kapatabilirsin bile.",
    "Windows 11 Pro olanı.",
    "Bir fıkra anlatır mısın?",
    "Yarın sınavım var, çok stresliyim.",
]


def unload(model: str) -> None:
    requests.post(f"{URL}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)


def ask(model: str, text: str) -> dict:
    body = {"model": model, "stream": True, "keep_alive": "5m", "think": False,
            "messages": [{"role": "system", "content": SYSTEM.format(address="patron")},
                         {"role": "user", "content": text}],
            "options": {"num_ctx": 4096, "num_predict": 140, "temperature": 0.35, "repeat_penalty": 1.15}}
    t0 = time.perf_counter()
    first_tok = first_sent = None
    out, final = "", {}
    with requests.post(f"{URL}/api/chat", json=body, stream=True, timeout=(2, 120)) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            d = json.loads(line)
            piece = d.get("message", {}).get("content", "")
            if piece and first_tok is None:
                first_tok = time.perf_counter() - t0
            out += piece
            if first_sent is None and _SENT_END.search(out + " "):
                first_sent = time.perf_counter() - t0
            if d.get("done"):
                final = d
    if first_sent is None:
        first_sent = time.perf_counter() - t0
    tps = final.get("eval_count", 0) / (final.get("eval_duration", 1) / 1e9)
    return {"text": out.strip(), "first_tok": first_tok, "first_sent": first_sent, "tps": tps,
            "thinking": bool(re.search(r"</?think>", out)) or bool(final.get("message", {}).get("thinking"))}


def placement(model: str) -> tuple[float, float]:
    rows = requests.get(f"{URL}/api/ps", timeout=5).json()["models"]
    m = next((m for m in rows if m["name"] == model or m["model"] == model), None)
    return (m["size"] / 2**30, m["size_vram"] / 2**30) if m else (0.0, 0.0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+")
    ap.add_argument("--no-stt", action="store_true")
    a = ap.parse_args()
    stt = None
    if not a.no_stt:
        from audio.stt import STT
        s = config.load()["stt"]
        stt = STT(str(config.resolve(s["model_path"])), device=s["device"], compute_type=s["compute_type"])
        print(f"ses tanıma ekran kartında yüklü ({stt.device})")
    report = []
    for model in a.models:
        for other in a.models:
            unload(other)
        time.sleep(2)
        t = time.perf_counter()
        ask(model, "Merhaba")                                  # yükleme + ısınma
        load_s = time.perf_counter() - t
        size, vram = placement(model)
        rows = [ask(model, p) for p in PROMPTS]
        fs = [r["first_sent"] for r in rows]
        tps = [r["tps"] for r in rows]
        ok = statistics.median(fs) < 1.0 and statistics.median(tps) >= 15 and vram >= size - 0.05
        print(f"\n== {model}\n  yükleme {load_s:.1f} sn | bellek {size:.2f} GB, ekran kartında {vram:.2f} GB "
              f"({100 * vram / size if size else 0:.0f}%)\n  ilk cümle ortanca {statistics.median(fs):.2f} sn "
              f"(en kötü {max(fs):.2f}) | hız ortanca {statistics.median(tps):.1f} token/sn | "
              f"düşünme sızdı: {sum(r['thinking'] for r in rows)} | sınıra uyuyor: {'EVET' if ok else 'HAYIR'}")
        for p, r in zip(PROMPTS, rows):
            print(f"  · {p}\n    → {r['text']}")
        report.append({"model": model, "load_s": load_s, "size_gb": size, "vram_gb": vram, "rows": rows,
                       "prompts": PROMPTS, "ok": ok})
    unload(a.models[-1])
    out = ROOT / "benchmarks" / "llm_compare.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(f"\nkaydedildi: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
