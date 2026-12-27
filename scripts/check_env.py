"""Aşama 0: Mira ortam kontrolü. Yalnızca okur, hiçbir şeyi değiştirmez.

Kullanım:  .venv\\Scripts\\python scripts\\check_env.py
Her kontrol bağımsızdır; eksik paket tüm betiği durdurmaz.
"""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
import urllib.request

OK, WARN, FAIL = "[ OK ]", "[UYARI]", "[HATA]"
sorunlar: list[str] = []


def yaz(durum: str, baslik: str, detay: str = "") -> None:
    print(f"{durum} {baslik}" + (f": {detay}" if detay else ""))
    if durum != OK:
        sorunlar.append(f"{baslik}: {detay}")


def bolum(ad: str) -> None:
    print(f"\n=== {ad} ===")


def surum(paket: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(paket)
    except Exception:
        return None


def python_kontrol() -> None:
    bolum("Python")
    v = sys.version_info
    durum = OK if (v.major, v.minor) == (3, 11) else WARN
    yaz(durum, "Python", f"{platform.python_version()} ({sys.executable})")
    in_venv = sys.prefix != sys.base_prefix
    yaz(OK if in_venv else WARN, "venv", "etkin" if in_venv else "venv dışında çalışıyor")
    yaz(OK, "İşletim sistemi", f"{platform.system()} {platform.release()} {platform.version()}")


def nvidia_smi_kontrol() -> None:
    bolum("GPU (nvidia-smi)")
    if not shutil.which("nvidia-smi"):
        yaz(FAIL, "nvidia-smi", "bulunamadı")
        return
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used,compute_cap",
         "--format=csv,noheader"], capture_output=True, text=True)
    for satir in out.stdout.strip().splitlines():
        ad, surucu, toplam, kullanilan, cc = [s.strip() for s in satir.split(",")]
        yaz(OK, "GPU", f"{ad} | sürücü {surucu} | VRAM {kullanilan} / {toplam} | sm {cc}")
        try:
            if float(surucu.split(".")[0]) < 570:
                yaz(WARN, "Sürücü", "CUDA 12.8 için ≥570 gerekir")
        except ValueError:
            pass


def torch_kontrol() -> None:
    bolum("PyTorch / CUDA / cuDNN")
    try:
        import torch
    except Exception as e:
        yaz(FAIL, "torch", f"içe aktarılamadı ({e.__class__.__name__})")
        return
    yaz(OK, "torch", torch.__version__)
    cuda = torch.version.cuda
    yaz(OK if cuda else FAIL, "torch CUDA derlemesi", cuda or "CPU-only wheel (cu128 gerekli)")
    if not torch.cuda.is_available():
        yaz(FAIL, "torch.cuda.is_available", "False")
        return
    i = 0
    cap = torch.cuda.get_device_capability(i)
    yaz(OK, "Cihaz", f"{torch.cuda.get_device_name(i)} sm_{cap[0]}{cap[1]}")
    archs = torch.cuda.get_arch_list()
    sm = f"sm_{cap[0]}{cap[1]}"
    yaz(OK if sm in archs else FAIL, "Wheel mimari desteği", f"{sm} {'var' if sm in archs else 'YOK'} ({' '.join(archs)})")
    yaz(OK if torch.backends.cudnn.is_available() else FAIL, "cuDNN", str(torch.backends.cudnn.version()))
    try:  # gerçek çekirdek çalışıyor mu
        a = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
        (a @ a).sum().item()
        bos, toplam = torch.cuda.mem_get_info()
        yaz(OK, "CUDA matmul fp16", f"çalıştı | boş VRAM {bos/2**30:.2f} / {toplam/2**30:.2f} GiB")
    except Exception as e:
        yaz(FAIL, "CUDA matmul fp16", str(e)[:200])


def ctranslate2_kontrol() -> None:
    bolum("CTranslate2 (faster-whisper)")
    try:
        import ctranslate2
    except Exception as e:
        yaz(FAIL, "ctranslate2", f"içe aktarılamadı ({e.__class__.__name__})")
        return
    yaz(OK, "ctranslate2", ctranslate2.__version__)
    try:
        n = ctranslate2.get_cuda_device_count()
        yaz(OK if n > 0 else FAIL, "CUDA cihaz sayısı", str(n))
        if n > 0:
            tipler = sorted(ctranslate2.get_supported_compute_types("cuda"))
            yaz(OK if "float16" in tipler else WARN, "CUDA compute tipleri", ", ".join(tipler))
    except Exception as e:
        yaz(FAIL, "ctranslate2 CUDA", str(e)[:200])
    fw = surum("faster-whisper")
    yaz(OK if fw else WARN, "faster-whisper", fw or "kurulu değil")


def onnx_kontrol() -> None:
    bolum("ONNX Runtime")
    try:
        import onnxruntime as ort
        yaz(OK, "onnxruntime", f"{ort.__version__} | sağlayıcılar: {', '.join(ort.get_available_providers())}")
    except Exception as e:
        yaz(FAIL, "onnxruntime", f"içe aktarılamadı ({e.__class__.__name__})")


def ses_kontrol() -> None:
    bolum("Ses cihazları")
    try:
        import sounddevice as sd
    except Exception as e:
        yaz(FAIL, "sounddevice", f"içe aktarılamadı ({e.__class__.__name__})")
        return
    try:
        gir, cik = sd.default.device
        apis = sd.query_hostapis()
        for idx, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] < 1:
                continue
            api = apis[d["hostapi"]]["name"]
            isaret = "*" if idx == gir else " "
            print(f"   {isaret}[{idx:2}] {d['name']} | {api} | {d['max_input_channels']} kanal | {int(d['default_samplerate'])} Hz")
        yaz(OK, "Varsayılan giriş", sd.query_devices(gir)["name"] if gir is not None and gir >= 0 else "YOK")
        yaz(OK, "Varsayılan çıkış", sd.query_devices(cik)["name"] if cik is not None and cik >= 0 else "YOK")
        try:
            sd.check_input_settings(device=gir, samplerate=16000, channels=1, dtype="int16")
            yaz(OK, "16 kHz mono int16 giriş", "destekleniyor")
        except Exception as e:
            yaz(WARN, "16 kHz mono int16 giriş", f"doğrudan desteklenmiyor, yeniden örnekleme gerekir ({e})")
    except Exception as e:
        yaz(FAIL, "Ses cihazları", str(e)[:200])


def paket_kontrol() -> None:
    bolum("Python paketleri")
    paketler = ["numpy", "sounddevice", "faster-whisper", "ctranslate2", "onnxruntime",
                "silero-vad", "torch", "requests", "psutil", "pycaw", "comtypes", "pywinauto", "pillow",
                "winrt-runtime", "winrt-Windows.Media.SpeechSynthesis", "winrt-Windows.Media.Control", "ytmusicapi"]
    for p in paketler:
        v = surum(p)
        yaz(OK if v else WARN, p, v or "kurulu değil")


def ollama_kontrol() -> None:
    bolum("Ollama")
    import os
    varsayilan = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    exe = shutil.which("ollama") or (varsayilan if os.path.exists(varsayilan) else None)
    if exe:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True)
        yaz(OK, "ollama", (out.stdout or out.stderr).strip())
    else:
        yaz(WARN, "ollama", "PATH'te yok")
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
            modeller = [m["name"] for m in json.load(r).get("models", [])]
            modeller += [m.removesuffix(":latest") for m in modeller if m.endswith(":latest")]
        yaz(OK, "Ollama sunucusu", "çalışıyor | modeller: " + (", ".join(modeller) or "yok"))
        import config
        istenen = config.load()["llm"]["model"]
        yaz(OK if istenen in modeller else WARN, "sohbet modeli", istenen + ("" if istenen in modeller
                                                                            else " yok: ollama pull " + istenen))
    except Exception:
        yaz(WARN, "Ollama sunucusu", "127.0.0.1:11434 yanıt vermiyor")


def model_kontrol() -> None:
    bolum("Modeller ve ses")
    import config
    w = config.resolve(config.load()["stt"]["model_path"]) / "model.bin"
    yaz(OK if w.exists() else FAIL, "Ses tanıma modeli", str(w.parent) if w.exists() else "yok (README > Kurulum)")
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        tr = [v.display_name for v in SpeechSynthesizer.all_voices if v.language.lower().startswith("tr")]
        yaz(OK if tr else FAIL, "Türkçe TTS sesi", ", ".join(tr) or "yok (Ayarlar > Zaman ve dil > Konuşma)")
    except Exception as e:
        yaz(FAIL, "Türkçe TTS sesi", str(e))


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    print("Mira ortam kontrolü")
    for f in (python_kontrol, nvidia_smi_kontrol, torch_kontrol, ctranslate2_kontrol,
              onnx_kontrol, ses_kontrol, paket_kontrol, ollama_kontrol, model_kontrol):
        try:
            f()
        except Exception as e:  # tek kontrolün hatası diğerlerini durdurmasın
            yaz(FAIL, f.__name__, f"beklenmeyen hata: {e}")
    bolum("Özet")
    if not sorunlar:
        print("Tüm kontroller geçti.")
        return 0
    print(f"{len(sorunlar)} sorun:")
    for s in sorunlar:
        print(f" - {s}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
