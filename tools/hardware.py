"""Windows donanımı ve yerel Mira modelleri için salt okunur önkoşul raporu."""
from __future__ import annotations

import csv
import importlib.util
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import psutil
import requests

import config
from startup import Check
from tools import Result, winmaint

GB = 2**30
READY, LIMITED, DOWN = "çalışıyor", "sınırlı", "çalışmıyor"


@dataclass(frozen=True)
class GPU:
    vendor: str
    name: str
    vram: int | None
    cuda: bool = False  # nvidia-smi ile doğrulanan NVIDIA kartı


def _vendor(name: str, pnp_id: str) -> str:
    key = f"{name} {pnp_id}".upper()
    if "NVIDIA" in key or "VEN_10DE" in key:
        return "NVIDIA"
    if "RADEON" in key or "AMD" in key or "VEN_1002" in key:
        return "AMD"
    if "INTEL" in key or "VEN_8086" in key:
        return "Intel"
    return "Diğer"


def graphics() -> list[GPU] | None:
    """Boş liste fiziksel kart bulunmadığını, None sorgunun başarısız olduğunu belirtir."""
    cards = []
    try:
        rows = winmaint._run(["nvidia-smi", "--query-gpu=name,memory.total",
                              "--format=csv,noheader,nounits"], 3)
        for name, memory in csv.reader(rows.splitlines(), skipinitialspace=True):
            memory = memory.strip()
            cards.append(GPU("NVIDIA", name.strip(), int(memory) * 2**20 if memory.isdecimal() else None, True))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    try:
        rows = winmaint._cim("Win32_VideoController", "Name", "PNPDeviceID", "AdapterRAM")
    except (OSError, subprocess.SubprocessError, ValueError):
        return cards or None
    nvidia_names = {card.name.removeprefix("NVIDIA ").casefold() for card in cards}
    for row in rows:
        name, pnp_id = str(row["Name"] or ""), str(row["PNPDeviceID"] or "")
        if not name or pnp_id.upper().startswith(("ROOT\\", "SWD\\")):
            continue
        vendor = _vendor(name, pnp_id)
        if vendor == "NVIDIA" and name.removeprefix("NVIDIA ").casefold() in nvidia_names:
            continue
        memory = row["AdapterRAM"]
        # WMI AdapterRAM uint32. Büyük kartlarda doygun veya kırpılmış olabilir.
        cards.append(GPU(vendor, name, memory if isinstance(memory, int) and 0 < memory < 2**32 - 1 else None))
    return cards


def model_dirs(source: Path, cuda: bool, ram: int) -> tuple[list[str], str | None]:
    from tools import backup

    base = source / "models"
    if not backup._regular(base, directory=True):
        return [], None
    dirs = {path.name: path for path in base.iterdir() if backup._regular(path, directory=True)}
    selected = [name for name in ("vosk-model-small-tr-0.3", "pocket-tr", "enpe") if name in dirs]
    variants = (("large", cuda or ram >= 12 * GB),
                ("turbo", cuda or ram >= 8 * GB), ("small", cuda or ram >= 6 * GB))
    for variant, fits in variants:
        candidates = sorted(name for name, path in dirs.items()
                            if name.startswith("bitig-") and variant in name and
                            backup._regular(path / "model.bin") and backup._regular(path / "config.json"))
        # large-v3-turbo dosyaları turbo sınıfındadır.
        if variant == "large":
            candidates = [name for name in candidates if "turbo" not in name]
        if fits and candidates:
            return [*selected, candidates[0]], candidates[0]
    return selected, None


def recommend(root: Path) -> dict:
    """Kurulu Bitig modellerinden donan?ma uygun ses tan?ma ayarlar?n? se?."""
    cards = graphics()
    vram = max((card.vram or 0 for card in cards or [] if card.cuda), default=0)
    cuda = vram >= 6 * GB
    _, bitig = model_dirs(root, cuda, psutil.virtual_memory().total)
    return {
        "model_path": f"models/{bitig or 'bitig-large-v1.0-ct2'}",
        "device": "cuda" if cuda else "cpu",
        "compute_type": "int8_float16" if cuda else "int8",
    }


def _installed(package: str) -> bool:
    try:
        return importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        return False


def _files(directory: str, names: tuple[str, ...]) -> str:
    path = config.resolve(directory)
    try:
        missing = [name for name in names if not (path / name).is_file() or not (path / name).stat().st_size]
    except OSError:
        return f"Model dosyaları okunamadı ({directory})."
    return f"Eksik model dosyaları ({directory}): {', '.join(missing)}." if missing else ""


def _check(name: str, packages: tuple[str, ...], directory: str = "", files: tuple[str, ...] = ()) -> Check:
    missing = [package for package in packages if not _installed(package)]
    details = [f"Eksik paketler: {', '.join(missing)}."] if missing else []
    if files and (issue := _files(directory, files)):
        details.append(issue)
    return Check(name, not details, " ".join(details))


def _tts_check(settings: dict, engine: str) -> Check:
    label = {"pocket": "Pocket", "enpe": "Enpe", "windows": "Windows"}.get(engine, engine)
    name = f"{label} ses motoru"
    base = ("sounddevice", "winrt.windows.media.speechsynthesis", "winrt.windows.storage.streams")
    if engine == "pocket":
        voice = settings.get("pocket_voice", "female_1")
        return _check(name, (*base, "pocket_tts_turkish", "torch", "win32api"),
                      settings.get("pocket_path", "models/pocket-tr"),
                      ("config.yaml", "model.safetensors", "tokenizer.model", f"voices/{voice}.wav"))
    if engine == "enpe":
        return _check(name, (*base, "onnxruntime"), settings.get("enpe_path", "models/enpe/onnx_studio"),
                      ("config.json", "encoder.onnx", "decoder_step.onnx", "vocos_spec.onnx"))
    if engine == "windows":
        check = _check(name, base)
        if not check.ok:
            return check
        voice = settings.get("voice", "Tolga")
        try:
            from winrt.windows.media.speechsynthesis import SpeechSynthesizer

            found = any(voice.lower() in v.display_name.lower() for v in SpeechSynthesizer.all_voices)
        except (ImportError, OSError, RuntimeError):
            return Check(name, False, "Windows sesleri okunamadı.")
        return Check(name, found, "" if found else f"Windows sesi bulunamadı ({voice}).")
    return Check(name, False, "Ses motoru tanınmıyor.")


def _voice_inputs(cfg: dict) -> tuple[Check, Check, Check]:
    stt, wake = cfg.get("stt", {}), cfg.get("wake", {})
    vad = _check("Konuşma algılama", ("silero_vad", "onnxruntime"))
    if vad.ok:
        location = importlib.util.find_spec("silero_vad").submodule_search_locations
        problem = _files(location[0], ("data/silero_vad.onnx",)) if location else "Silero modeli bulunamadı."
        vad = Check(vad.name, not problem, problem)
    return (
        _check("Bitig", ("faster_whisper", "ctranslate2"),
               stt.get("model_path", "models/bitig-large-v1.0-ct2"), ("model.bin", "config.json")),
        _vosk_check(wake.get("model_path", "models/vosk-model-small-tr-0.3")),
        vad,
    )


def _vosk_check(directory: str) -> Check:
    # Küçük modellerin düz ve am/graph/conf alt dizinli paketleri var.
    files = ("final.mdl", "HCLr.fst", "Gr.fst", "mfcc.conf")
    if not (config.resolve(directory) / "final.mdl").is_file():
        files = ("am/final.mdl", "graph/HCLr.fst", "graph/Gr.fst", "conf/mfcc.conf")
    return _check("Vosk", ("vosk", "win32api"), directory, files)


def startup_checks(cfg: dict, voice_engine: str | None, text_only: bool) -> list[Check]:
    """Ağ, ses akışı ve çıkarım başlatmadan eksik önkoşulları bul."""
    tts = cfg.get("tts", {})
    checks = [_tts_check(tts, voice_engine or tts.get("engine", "windows"))]
    if not text_only:
        bitig, vosk, vad = _voice_inputs(cfg)
        checks.extend((_check("Ses aygıtı desteği", ("sounddevice",)), bitig, vad))
        if cfg.get("wake", {}).get("enabled"):
            checks.append(vosk)
    return checks


def _audio_devices(device: str | int | None, output_device: str | int | None = None) -> tuple[Check, Check]:
    microphone, speakers = "Mikrofon", "Hoparlör"
    try:
        import sounddevice as sd
    except (ImportError, OSError, RuntimeError):
        return (Check(microphone, False, "sounddevice kullanılamıyor."),
                Check(speakers, False, "sounddevice kullanılamıyor."))

    def query(name: str, kind: str, selected=None) -> Check:
        try:
            info = sd.query_devices(selected, kind)
            return Check(name, True, info["name"])
        except (ValueError, OSError, sd.PortAudioError):
            return Check(name, False, "Seçili aygıt bulunamadı." if selected is not None
                         else "Varsayılan aygıt bulunamadı.")

    return (query(microphone, "input", device if device not in ("", None) else None),
            query(speakers, "output", output_device if output_device not in ("", None) else None))


def _internet() -> bool:
    try:
        with requests.get("http://www.msftconnecttest.com/connecttest.txt", timeout=2,
                          allow_redirects=False, stream=True) as response:
            return (response.status_code == 200
                    and next(response.iter_content(chunk_size=64), b"").strip() == b"Microsoft Connect Test")
    except (requests.RequestException, OSError):
        return False


def _ollama(url: str) -> dict[str, int] | None:
    try:
        response = requests.get(f"{url.rstrip('/')}/api/tags", timeout=2)
        response.raise_for_status()
        return {row["name"]: row["size"] for row in response.json()["models"]
                if isinstance(row["name"], str) and isinstance(row["size"], int)}
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return None


def _gb(size: int) -> str:
    return f"{size / GB:.1f}".replace(".", ",") + " GB"


def _control_center() -> tuple[str, str]:
    if not _installed("pywinauto"):
        return DOWN, "pywinauto paketi eksik."
    try:
        packages = winmaint._run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                  "$ErrorActionPreference='Stop'; Get-AppxPackage -Name CCU.WinUI"], 3)
    except (OSError, subprocess.SubprocessError):
        return LIMITED, "Game Garaj uygulamasının kurulumu doğrulanamadı."
    return ((LIMITED, "Game Garaj uygulaması kurulu. İşlev denemesi gerekli.") if packages.strip()
            else (DOWN, "Game Garaj Kontrol Merkezi kurulu görünmüyor."))


def report(cfg: dict | None = None, *, runtime: dict[str, Check] | None = None,
           voice_engine: str | None = None, text_only: bool = False, no_llm: bool = False) -> Result:
    cfg = config.load() if cfg is None else cfg
    runtime = dict(runtime or {})
    cards = graphics()
    vram = max((card.vram or 0 for card in cards or [] if card.cuda), default=0)
    ram = psutil.virtual_memory().total
    physical, logical = psutil.cpu_count(logical=False), psutil.cpu_count()
    try:
        disk = _gb(shutil.disk_usage(config.ROOT).free)
    except OSError:
        disk = "okunamadı"
    gpu = "sorgulanamadı" if cards is None else "yok"
    if cards:
        gpu = "; ".join(f"{card.vendor} · {card.name} ({_gb(card.vram) if card.vram else 'VRAM bilinmiyor'}"
                        f"{' · WMI tahmini' if card.vram and not card.cuda else ''})" for card in cards)
    lines = [f"Ekran kartı: {gpu}", f"RAM: {_gb(ram)}",
             f"İşlemci: {physical or 'bilinmiyor'} fiziksel çekirdek, {logical or 'bilinmiyor'} mantıksal işlemci",
             f"Mira diskinde boş alan: {disk}", "", "Özellikler"]
    counts = dict.fromkeys((READY, LIMITED, DOWN), 0)

    def add(name: str, status: str, reason: str) -> None:
        counts[status] += 1
        lines.append(f"{name} — {status}. {reason}")

    def checked(name: str, probe: Check, pending: str = "", actual: str = "") -> None:
        observed = runtime.get(actual)
        if not probe.ok:
            add(name, DOWN, probe.detail)
        elif observed:
            add(name, READY if observed.ok else DOWN, observed.detail)
        else:
            add(name, LIMITED if pending else READY, pending or probe.detail)

    audio = cfg.get("audio", {})
    mic, speakers = _audio_devices(audio.get("device"), audio.get("output_device"))
    checked("Mikrofon", mic, f"{mic.detail} bulundu. Ses girişi sınanmadı.", "mikrofon")
    checked("Hoparlör", speakers, f"{speakers.detail} bulundu. Ses çıkışı sınanmadı.", "ses çıkışı")
    internet = _internet()
    add("İnternet erişimi", READY if internet else LIMITED,
        "Dış bağlantı kuruldu." if internet else "Dış bağlantı doğrulanamadı.")
    add("İnternet kullanan işler", LIMITED,
        "Müzik, araştırma, hava, döviz ve WinGet hizmetleri ayrı ayrı sınanmadı." if internet
        else "Müzik, araştırma, hava, döviz ve WinGet için internet erişimi gerekli.")
    add("Yerel yazılı komutlar", READY, "Kural tabanlı komut yönlendirme hazır.")
    bitig, vosk, vad = _voice_inputs(cfg)
    wake_on = cfg.get("wake", {}).get("enabled", False)
    vad = runtime.get("konuşma algılama", vad)
    mic_check = runtime.get("mikrofon", mic)
    voice_issue = next((check.detail for check in (mic, mic_check, vad) if not check.ok), "")
    if text_only:
        voice_issue = "Yazı modu açık."
    if voice_issue:
        add("Ses tanıma", DOWN, voice_issue)
    else:
        stt = cfg.get("stt", {})
        checked("Ses tanıma", bitig, "Model dosyaları hazır. Yükleme ve çıkarım sınanmadı.",
                "ses tanıma")
        if bitig.ok and stt.get("device") == "cuda" and vram < 6 * GB:
            lines.append("  Ayarlarda CUDA seçili. Önerilen 6 GB NVIDIA belleği doğrulanamadı.")
    for name in ("Hey Mira", "Vosk komut dilbilgisi"):
        if voice_issue or not wake_on:
            add(name, DOWN, voice_issue or "Sesli uyandırma ayarlarda kapalı.")
        elif name == "Vosk komut dilbilgisi" and (not bitig.ok or
                ("ses tanıma" in runtime and not runtime["ses tanıma"].ok)):
            add(name, DOWN, "Komut akışının çalışması için Bitig de gerekli.")
        else:
            checked(name, vosk, "Model dosyaları hazır. Tanıma sınanmadı.", "sesli uyandırma")
    add("Alkışla uyandırma", DOWN if voice_issue or not cfg.get("clap", {}).get("enabled") else LIMITED,
        voice_issue or ("Gerçek alkışla sınanmalı." if cfg.get("clap", {}).get("enabled") else "Ayarlarda kapalı."))
    tts = cfg.get("tts", {})
    engine = voice_engine or tts.get("engine", "windows")
    selected = _tts_check(tts, engine)
    fallback = selected if engine == "windows" else _tts_check(tts, "windows")
    voice = runtime.get("ses sentezi")
    output = runtime.get("ses çıkışı", speakers)
    if not speakers.ok or not output.ok:
        add("Sesli yanıt", DOWN, speakers.detail if not speakers.ok else output.detail)
    elif voice and not voice.ok:
        add("Sesli yanıt", DOWN, voice.detail)
    elif voice and voice.ok and "yüklenemedi" in voice.detail:
        add("Sesli yanıt", LIMITED, voice.detail)
    elif not selected.ok and fallback.ok:
        add("Sesli yanıt", LIMITED, f"{selected.detail} Windows sesi yedek olarak kullanılabilir.")
    else:
        checked("Sesli yanıt", selected, f"{engine} önkoşulları hazır. Ses üretimi sınanmadı.", "ses sentezi")
    llm = cfg.get("llm", {})
    tags = _ollama(llm.get("url", "http://127.0.0.1:11434"))
    model = llm.get("model", "")
    tag = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
    if no_llm or not llm.get("enabled"):
        add("Yerel sohbet", DOWN, "Sohbet modeli kapalı.")
    elif tags is None:
        add("Yerel sohbet", DOWN, "Ollama model listesine ulaşılamadı.")
    else:
        installed = model in tags or tag in tags
        checked("Yerel sohbet", Check("Sohbet modeli", installed, f"{model} Ollama’da bulunamadı."),
                f"{model} kurulu. Yanıt üretimi sınanmadı.", "sohbet modeli")
    gpu_game = any(card.vendor in ("NVIDIA", "AMD", "Intel") for card in cards or [])
    if not cfg.get("ui", {}).get("game_mode") or cards == []:
        add("Oyun modu", DOWN, "Ayarlarda kapalı." if not cfg.get("ui", {}).get("game_mode")
            else "Ekran kartı bulunamadı.")
    else:
        add("Oyun modu", LIMITED, "Oyun algılama ve bellek boşaltma sınanmadı." if gpu_game
            else "Desteklenen ekran kartı doğrulanamadı.")
    add("Kontrol Merkezi", *_control_center())

    lines.extend(("", "Model önerileri"))
    stt_preference = ("Bitig large, NVIDIA GPU, int8_float16" if vram >= 6 * GB
                      else "Bitig, işlemci, int8")
    lines.append(f"Ses tanıma: {stt_preference} ({'dosyalar hazır' if bitig.ok else bitig.detail})")
    lines.append(f"Komut yedeği: {'Vosk, işlemci ve komut dilbilgisi' if vosk.ok else vosk.detail}")
    if bitig.ok and vosk.ok and not wake_on:
        lines.append("  Komut yedeği için sesli uyandırma açık olmalı.")
    # Model dosya boyutu yaklaşık bir ölçüttür. STT, bağlam ve işletim sistemi de bellek kullanır.
    budget = max(0, ram - 6 * GB) // 2
    choices = {name: size for name, size in (tags or {}).items() if 0 < size <= budget}
    preferred = next((name for name in (model, tag) if name in choices), None)
    if preferred or choices:
        name = preferred or max(choices, key=choices.get)
        # Bitig aynı kartta çalışacaksa ona ve bağlama yer bırak. Ölçüm (2026-12-11, RTX 5060 8 GB): Bitig large
        # int8_float16 ≈ 3 GB, sohbet modeli 3,0 GB, ikisi birlikte 6,2 GB.
        gpu_budget = max(0, vram - (3 * GB if vram >= 6 * GB else 0) - GB)
        device = "GPU denenebilir" if choices[name] <= gpu_budget else "işlemci önerilir"
        lines.append(f"Sohbet: {name} ({_gb(choices[name])} model dosyası), {device}. Bellek ve hız sınanmalı.")
    else:
        size = "1–3 milyar" if ram < 12 * GB else "4 milyar" if ram < 24 * GB else "7–8 milyar"
        lines.append(f"Sohbet: {size} parametreli, 4 bit model. Bu bütçeye uygun kurulu model doğrulanamadı.")
    recommendation = next((check.name for check in (selected, fallback) if check.ok), None)
    if not recommendation:
        for candidate in ("pocket", "enpe"):
            check = _tts_check(tts, candidate)
            if check.ok:
                recommendation = check.name
                break
    lines.append(f"Sesli yanıt: {recommendation}, işlemci." if recommendation
                 else "Sesli yanıt: Kullanılabilir ses motoru bulunamadı.")
    summary = (f"{counts[READY]} özellik çalışıyor, {counts[LIMITED]} özellik sınırlı, "
               f"{counts[DOWN]} özellik çalışmıyor.")
    return Result(True, summary, "\n".join(lines))
