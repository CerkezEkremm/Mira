"""Mira — konsol: uyan (çift alkış / Enter) → dinle (VAD) → yazıya çevir (STT) → komut ya da sohbet → konuş (TTS).

  python main.py            # tam
  python main.py --no-llm   # sohbet kapalı (yalnızca komutlar)
  python main.py --text     # mikrofonsuz: klavyeden yaz, Mira konuşsun (hızlı deneme)
  python main.py --check-hardware  # salt okunur donanım ve özellik raporu
  pythonw main.py           # uygulama: terminal yok, tepsi simgesi + küre, günlük data/mira.log
Konuşurken Esc: sus. Çıkış: Ctrl+C ya da "Mira, kendini kapat".
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import msvcrt
import os
import sys
import threading
import time
import winsound
from typing import TYPE_CHECKING

import psutil

import config
import startup
import understand
from commands import route
from textutil import choose_address
from assistant import Assistant
from audio.clap import ClapDetector
from audio.stt import LOW_CONFIDENCE, STT, invented, unclear
from audio.listen import CommandListener, EarlyText, snap
from audio.wake import WakeListener
from llm import Chat

if TYPE_CHECKING:
    from audio.mic import Mic
    from audio.tts import TTS


# ---------- günlük ve küçük yardımcılar ----------
def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


CONSOLE = sys.stdout is not None             # pythonw (uygulama modu) konsolsuz çalışır


def to_logfile() -> None:
    """Uygulama modunda çıktıyı data/mira.log'a yaz (son açılışın günlüğü)."""
    path = config.resolve("data/mira.log")
    path.parent.mkdir(exist_ok=True)
    sys.stdout = sys.stderr = open(path, "w", encoding="utf-8", buffering=1)


def log_voice_status(detail: str) -> None:
    log(detail)
    if CONSOLE:
        path = config.resolve("data/mira.log")
        try:
            path.parent.mkdir(exist_ok=True)
            with path.open("a", encoding="utf-8") as file:
                print(f"[{time.strftime('%H:%M:%S')}] {detail}", file=file)
        except OSError as e:
            log(f"Ses durumu günlüğe yazılamadı. {e}")


def single_instance() -> bool:
    """İkinci bir Mira açılmasın (kısayola iki kez tıklanırsa)."""
    global _MUTEX
    _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\MiraAssistant")
    return ctypes.windll.kernel32.GetLastError() != 183       # ERROR_ALREADY_EXISTS


def keys() -> set[str]:
    """Basılan tuşlar: 'enter', 'esc' (konsol yoksa boş)."""
    out = set()
    while CONSOLE and msvcrt.kbhit():
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            out.add("enter")
        elif ch == "\x1b":
            out.add("esc")
    return out


def play_startup(mic: Mic | None, path: str) -> None:
    p = config.resolve(path) if path else None
    if not p or not p.is_file():
        return
    if mic:
        mic.mute()               # açılış sesi alkış sanılmasın
    try:
        winsound.PlaySound(str(p), winsound.SND_FILENAME)
    finally:
        if mic:
            mic.unmute()


def play_sound(mic: Mic | None, path: str) -> None:
    """Arayüz sesini arka planda çal (mikrofon o sırada kapalı: ses komut sanılmasın)."""
    def run():
        play_startup(mic, path)
    threading.Thread(target=run, daemon=True, name="arayüz sesi").start()


# ---------- açılış: ses tanıma, ses, sohbet modeli, mikrofon ----------
def _load_stt(cfg: dict) -> tuple[STT | None, startup.Check]:
    s = dict(cfg["stt"], model_path=str(config.resolve(cfg["stt"]["model_path"])))
    try:
        stt = STT(**s)                                       # yüklerken ısınma çözümlemesi yapar
        elapsed = f"{stt.load_s:.1f}".replace(".", ",")
        where = "" if stt.device == "cuda" else ", ekran kartı yok: işlemcide"
        return stt, startup.Check("ses tanıma", True, f"Deneme çözümlemesi tamamlandı ({elapsed} sn{where}).")
    except Exception as e:
        return None, startup.Check("ses tanıma", False, str(e))


def _transcribe(audio, stt: STT, listener: CommandListener | None) -> tuple[str, float, float]:
    """(metin, güven, çözme süresi ms)"""
    t = time.perf_counter()
    text = listener.transcribe(audio, stt) if listener else snap(stt.transcribe(audio))
    return text, stt.last_confidence, 1000 * (time.perf_counter() - t)


def _create_tts(t: dict, engine: str) -> TTS:
    if engine == "enpe":
        from audio.enpe import EnpeTTS

        return EnpeTTS(config.resolve(t.get("enpe_path", "models/enpe/onnx_studio")),
                       t.get("enpe_voice", "kadin_4"))
    if engine == "pocket":
        from audio.pocket import PocketTTS

        return PocketTTS(config.resolve(t.get("pocket_path", "models/pocket-tr")), t.get("pocket_voice", "female_1"),
                         t.get("pocket_emotion", ""))
    if engine == "windows":
        from audio.tts import TTS

        return TTS(t.get("voice", "Tolga"), t.get("rate", 1.1))
    raise ValueError(f"Bilinmeyen ses motoru: {engine}")


def _load_tts(cfg: dict, voice_engine: str | None) -> tuple[TTS | None, list[startup.Check]]:
    t = cfg["tts"]
    engine = voice_engine or t.get("engine", "windows")
    choice = config.voice_choice(t, engine)
    selected = t.get("voice", "Tolga") if engine == "windows" else config.VOICE_OPTIONS.get(choice, choice)
    checks = []
    for candidate in dict.fromkeys((engine, "windows")):
        try:
            tts = _create_tts(t, candidate)
            if not tts.synth("Tamam.").any():
                raise RuntimeError("Ses üretilemedi.")
        except Exception as e:
            name = selected if candidate == engine else t.get("voice", "Tolga")
            checks.append(startup.Check("ses sentezi", False, f"{name} yüklenemedi. {e}"))
        else:
            detail = f"Etkin ses: {tts.voice_name}"
            if candidate != engine:
                detail = f"{selected} yüklenemedi. {detail}"
            return tts, [*checks, startup.Check("ses sentezi", True, detail)]
    return None, [*checks, startup.Check("ses sentezi", False, "Etkin ses yok.")]


def _preview_voice(choice: str, settings: dict, mic: Mic | None) -> str:
    try:
        values = config.voice_values(choice)
        t = {**settings, **{key.removeprefix("tts."): value for key, value in values.items()}}
        tts = _create_tts(t, t["engine"])
        if not tts.say("Merhaba, ben Mira. Sizi dinliyorum.", mic):
            raise RuntimeError("Ses üretilemedi.")
        return f"Dinlenen ses: {tts.voice_name}"
    except Exception as e:
        label = config.VOICE_OPTIONS.get(choice, choice)
        log(f"Ses örneği ({label}): {e}")
        return f"{label} dinletilemedi."


def _check_output(tts: TTS) -> startup.Check:
    import numpy as np
    import sounddevice as sd

    try:
        with sd.OutputStream(samplerate=tts.sr, channels=1, dtype="float32", latency="high") as stream:
            stream.write(np.zeros((max(1, tts.sr // 20), 1), np.float32))
        return startup.Check("ses çıkışı", True, "50 ms sessiz test oynatıldı")
    except Exception as e:
        return startup.Check("ses çıkışı", False, str(e))


def _load_voice(cfg: dict, voice_engine: str | None) -> tuple[TTS | None, list[startup.Check]]:
    """Ses motoru + hoparlör denemesi. Hoparlör yoksa None: cevaplar yalnız yazılır."""
    tts, checks = _load_tts(cfg, voice_engine)
    if tts is not None:
        out = _check_output(tts)
        checks.append(out)
        tts = tts if out.ok else None
    return tts, checks


# Rapor veren işler: sesli cevap kısa, ayrıntı (liste, olaylar, taslak) pencereye ayrı mesaj olarak yazılır
REPORTS = {"history", "what_happened", "updates_check", "apps_installed", "disk_overview", "disk_plan", "file_list",
           "file_dupes", "startup_list", "slow_boot", "recent_changes", "win_updates", "gpu_driver", "device_problem",
           "bios_info", "backup_list", "email_draft", "audio_devices", "net_status", "jobs_status", "diag_slow",
           "diag_network", "diag_mic", "wake_report", "disk_installers", "app_wont_open", "after_sleep", "game_move",
           "hardware_report", "machine_settings", "mira_remove", "skill", "errand", "doc_compare", "audio_peaks"}


def report_detail(r) -> str:
    return r.detail if r.detail and r.intent in REPORTS or (r.detail and "pencereye" in r.spoken) else ""


def _prepare_chat(chat: Chat, wait_s: float = 90.0) -> tuple[Chat, startup.Check]:
    """Ollama'ya bağlan ve modeli ısıt. Windows açılışında Ollama geç kalkar: wait_s boyunca bekler.
    Yine olmazsa da sorun değil, Chat.stream ilk sohbette yeniden bağlanmayı dener."""
    ok, why = chat.ensure_available()
    end = time.monotonic() + wait_s
    while not ok and why == "Ollama çalışmıyor" and time.monotonic() < end:
        time.sleep(1)
        ok, why = chat.available()
    if ok:
        try:
            chat.warm()
        except Exception as e:
            ok, why = False, str(e)
    return chat, startup.Check("sohbet modeli", ok, why or chat.model)


class Loading:
    """Arka planda yüklenen bileşen: Mira onu beklemeden açılır, gerektiği an (ve yalnız o an) hazır olmasını bekler.

    Ölçüm (2026-12-11): Whisper ~25 sn, Pocket ses ~12 sn, sohbet modeli ~13 sn (soğuk). Üçü aynı anda yüklenir;
    pencere, komutlar, alkış ve "Hey Mira" bunları beklemez.
    """
    _pool = None

    def __init__(self, fn, *args, on_done=None):
        from concurrent.futures import ThreadPoolExecutor

        if Loading._pool is None:
            Loading._pool = ThreadPoolExecutor(3, thread_name_prefix="yükleme")
        self._future = Loading._pool.submit(fn, *args)
        if on_done:
            self._future.add_done_callback(lambda f: on_done(*f.result()))

    @property
    def ready(self) -> bool:
        return self._future.done()

    def get(self):
        return self._future.result()[0]


def _start_mic(settings: dict) -> tuple[Mic | None, startup.Check]:
    mic = None
    try:
        from audio.mic import Mic

        mic = Mic(settings["samplerate"], settings["chunk"], settings["device"], settings["ring_seconds"])
        mic.start()
        if mic.read(timeout=2.0) is None:
            raise RuntimeError("mikrofon açıldı ama ses örneği gelmedi")
        return mic, startup.Check("mikrofon", True, mic.device_name)
    except Exception as exc:
        if mic:
            mic.stop()
        return None, startup.Check("mikrofon", False, str(exc))


# ---------- giriş noktası ve pencere ----------
def main() -> int:
    ap = argparse.ArgumentParser(description="Mira")
    ap.add_argument("--portable-plan", metavar="HEDEF", help="flaş kurulum planını yazdır")
    ap.add_argument("--portable-source", metavar="KAYNAK", help="flaş üzerindeki Mira klasörü")
    ap.add_argument("--portable-personal", action="store_true", help="plana kişisel verileri de ekle")
    ap.add_argument("--check-hardware", action="store_true", help="yalnız donanım ve özellik raporunu yazdır")
    ap.add_argument("--no-llm", action="store_true", help="sohbet modelini yükleme")
    ap.add_argument("--text", action="store_true", help="mikrofonsuz, klavyeden yazarak dene")
    ap.add_argument("--tray", action="store_true", help="Windows tepsi simgesi ve durum küresi")
    ap.add_argument("--tts-engine", choices=("windows", "enpe", "pocket"), help="ses motoru seçimi")
    ap.add_argument("--no-window", action="store_true", help="uygulama penceresi açma (yalnız tepsi + küre)")
    ap.add_argument("--autostart", action="store_true",
                    help="Windows açılışı: sessiz başla, pencere gizli, arka planda uyandırılmayı bekle")
    args = ap.parse_args()
    if args.portable_plan is not None:
        from tools import portable

        try:
            plan = portable.plan_install(args.portable_source or config.ROOT, args.portable_plan,
                                         include_personal=args.portable_personal)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Kurulum planı hazırlanamadı. {exc}", file=sys.stderr)
            return 1
        print(plan.report())
        return 0
    if args.check_hardware:
        from tools import hardware

        result = hardware.report(voice_engine=args.tts_engine, text_only=args.text, no_llm=args.no_llm)
        print(result.detail)
        return 0
    if not CONSOLE:                                  # masaüstü kısayolu: pythonw → her zaman tepsi
        args.tray, args.text = True, False
    if args.tray:
        # görev çubuğu Mira'yı python.exe ile gruplamasın: kendi kimliği, kendi simgesi
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Mira.Asistan")
        if not single_instance():
            log("Mira zaten açık.")
            return 0
        if not CONSOLE:                              # ikinci açılış, çalışan Mira'nın günlüğünü silmesin
            to_logfile()
        if args.text:
            ap.error("--tray ve --text birlikte kullanılamaz")
        from desktop import Desktop

        desktop = Desktop()
        desktop.want_splash = not args.autostart and bool(config.load()["ui"].get("splash", True))
        rc = desktop.run(lambda: run(args, desktop),
                         make_window(desktop, hidden=args.autostart or desktop.want_splash)
                         if not args.no_window else None)
        for stream in (sys.stdout, sys.stderr):
            if stream:
                stream.flush()
        os._exit(rc)                             # pythonnet'in .NET kapanışı ~9 sn bekletir; kayıtlar zaten yazıldı
    return run(args)


def make_window(desktop, hidden: bool = False):
    """Uygulama penceresi; pywebview yoksa None (yalnız tepsi + küre)."""
    try:
        from ui.window import AppWindow
    except ImportError:
        log("pywebview yok: uygulama penceresi açılmayacak.")
        return None

    def on_text(text: str) -> None:
        handler = desktop.handle_text
        if handler is None:
            desktop.window.add("mira", "Bir saniye, hâlâ açılıyorum.", False)
            desktop.window.state("idle")
        else:
            handler(text)

    def new_chat() -> None:
        if desktop.chat is not None:
            desktop.chat.history.clear()

    def agent_exit() -> None:
        if desktop.agent_exit:
            desktop.agent_exit()

    def on_listen() -> None:
        if desktop.voice_ready:
            desktop.wake.set()
        elif desktop.voice_ready is None:
            desktop.window.add("mira", "Sesli sohbetin kontrolleri sürüyor.")
        else:
            desktop.window.add("mira", "Sesli sohbet şu anda kullanılamıyor. Yazarak devam edebilirsiniz.", False)

    return AppWindow(on_text, on_listen, desktop.dismiss.set, new_chat, agent_exit, hidden=hidden)


# ---------- asistan: kurulum ve ses döngüsü ----------
def run(args, desktop=None) -> int:
    from tools import hardware

    try:
        from audio.tts import clean
    except (ImportError, OSError, RuntimeError):
        clean = str.strip

    ducker = None

    def show(state: str) -> None:
        if ducker:
            ducker.restore() if state == "idle" else ducker.duck()
        if desktop:
            desktop.show(state)

    def interrupted() -> bool:
        return bool((desktop and (desktop.dismiss.is_set() or desktop.stop.is_set())) or "esc" in keys())

    # ---------- ayarlar ve açılış durumu ----------
    try:
        cfg = config.initialize_machine()
    except OSError as e:
        log(f"Bilgisayar profili oluşturulamadı: {e}")
        cfg = config.load()
    a, ui = cfg["audio"], cfg["ui"]
    if a.get("output_device") not in (None, ""):
        try:
            import sounddevice as sd

            sd.default.device[1] = a["output_device"]
        except (ImportError, OSError, ValueError, RuntimeError) as e:
            log(f"Hoparlör seçilemedi: {e}")
    if ui.get("duck_media", True):
        from audio.duck import Ducker
        ducker = Ducker(log=log)
    if desktop and ui.get("hotkey"):
        from tools import hotkey
        try:
            hotkey.start(ui["hotkey"], desktop.wake.set, log)
        except ValueError as e:
            log(str(e))
    address, alternate_address = ui["address"], ui.get("alternate_address", "")
    salutation = startup.welcome(choose_address(address, alternate_address))
    voice_welcomes = startup.voice_welcomes(address, alternate_address)
    if desktop and desktop.window:
        desktop.window.welcome(salutation)
    proc = psutil.Process()
    t_boot = time.perf_counter()
    show("starting")
    log("Mira açılıyor...")

    runtime_checks: dict[str, startup.Check] = {}
    hardware_options = dict(runtime=runtime_checks, voice_engine=args.tts_engine,
                            text_only=args.text, no_llm=args.no_llm)

    def report(_value, checks, *, runtime=True) -> None:
        """Arka plandaki bir yükleme bitti: günlüğe yaz; başarısızsa pencerede söyle."""
        for c in checks if isinstance(checks, list) else [checks]:
            if runtime:
                runtime_checks[c.name] = c
            elapsed = f"{time.perf_counter() - t_boot:.1f}".replace(".", ",")
            log(f"  {'✓' if c.ok else '✗'} {c.name}: {c.detail}  [{elapsed} sn]")
            if getattr(desktop, "step", None):
                desktop.step(c.name, c.ok)
            if not c.ok and desktop:
                desktop.said("mira", f"{c.name.capitalize()} çalışmıyor: {c.detail}", False)

    report(None, [c for c in hardware.startup_checks(cfg, args.tts_engine, args.text) if not c.ok], runtime=False)
    mic = None                                    # aşağıda açılır; o ana kadar konuşma kapatılacak mikrofon yok
    stt_l = Loading(_load_stt, cfg, on_done=report) if not args.text else None    # en uzunu: önce başlar
    voice = None                                  # ses motoru: hafif parçalar hazır olunca yüklenir (aşağıda)
    chat = None
    if not args.no_llm and cfg["llm"]["enabled"]:
        l = cfg["llm"]
        chat = Chat(l["model"], l["url"], address, l["num_ctx"], l["keep_alive"], alternate_address=alternate_address)

    speaking = threading.Lock()                   # tek ses kanalı: iki konuşma asla üst üste binmez
    barge = {"watch": None}                       # konuşurken araya girme (mikrofon ve Vosk açılınca kurulur)
    barge_wake = threading.Event()                # "Hey Mira" ile susturuldu: hemen dinlemeye geç
    greeting_cut = threading.Event()              # uyanınca açılış selamı yarıda kesilir

    def speak(sentences, extra_stop=None) -> str:
        tts = voice.get() if voice else None      # ses henüz yükleniyorsa yalnız burada beklenir
        if tts is None:
            return " ".join(clean(sentence) for sentence in sentences)
        show_speech = desktop is not None and desktop.voice_ready is True
        why: list[str] = []

        def stop() -> bool:
            reason = ("sesli oturum kapatıldı (Esc ya da geri)" if desktop and desktop.dismiss.is_set() else
                      "kapanış" if desktop and desktop.stop.is_set() else
                      "konsolda Esc" if "esc" in keys() else
                      "yeni uyandırma" if extra_stop and extra_stop() else
                      f"araya girildi: {watch.why}" if watch and watch() else "")
            if reason and not why:
                why.append(reason)
            return bool(reason)

        watch = barge["watch"] if mic and not mic.off else None
        if barge.get("reference") is not None:
            tts.reference = barge["reference"]
        with speaking, (watch or contextlib.nullcontext()):
            said = tts.say_stream(sentences, mic, interrupt=stop,
                                  on_play=(lambda: show("speaking")) if show_speech else None,
                                  on_level=desktop.level if show_speech else None)
        if watch and watch.why == "Hey Mira":
            barge_wake.set()
        if why:
            log(f"Konuşma kesildi ({why[0]}); söylenen: {said[-60:]}")
        if getattr(tts, "underflows", 0):
            log(f"Ses tamponu {tts.underflows} kez boşaldı (konuşmada boşluk ya da cızırtı olabilir)")
        return said

    def calibration_prompt(phrase: str) -> str:
        if voice is not None and voice.get() is not None:
            return speak([phrase])
        if desktop:
            desktop.said("mira", phrase)
        else:
            log(phrase)
        return phrase

    # ---------- ajan, hafıza, zamanlayıcılar ----------
    from agent import Agent
    agent = Agent()                               # yazılı ve sesli asistan aynı ajan durumunu paylaşır

    def apply_agent(r) -> None:
        """Cevap ajan modunu açtı/kapattıysa arayüzü ve ölçüm akışını güncelle."""
        if r.agent is None or not (desktop and desktop.window):
            return
        play_sound(mic, ui.get("agent_on_sound" if r.agent else "agent_off_sound", ""))
        if r.agent:
            desktop.window.agent(True)
            agent.start_feed(desktop.window.agent_stats, log=log)
        else:
            agent.stop_feed()
            desktop.window.agent(False)

    from memory import Memory
    memory = Memory()                             # "şunu hatırla": kalıcı, iki asistan paylaşır
    from tools.timers import Scheduler, say_clock

    resting_state = "starting"

    def run_skill(key, trigger, arrived=None):
        with lock:
            r = bot._skills("çalıştır", key, event=trigger, arrived=arrived)
            if desktop and r.spoken:
                desktop.said("mira", r.spoken, r.ok)
                if r.detail:
                    desktop.said("mira", r.detail)
            show(resting_state)

    def on_due(item: dict) -> None:
        """Alarm / zamanlayıcı / hatırlatma zamanı: çan + söyle + pencereye yaz."""
        if item["kind"] == "skill":
            run_skill(item["key"], item["trigger"])
            return
        import datetime as dt
        late = time.time() - item["at"] > 120               # Mira kapalıyken geçmiş
        when = say_clock(dt.datetime.fromtimestamp(item["at"]))
        salutation = choose_address(address, alternate_address).capitalize()
        if item["kind"] == "task":                       # zamanlanmış komut: normal komut gibi çalıştır
            if time.time() - item["at"] > 3600:
                log(f"Zamanlanmış görev kaçırıldı (Mira kapalıydı): {item['label']}")
                return
            log(f"Zamanlanmış görev: {item['label']}")
            for _ in range(50):                         # açılışta: asistan henüz kurulmamış olabilir
                if "handle" in assistants:
                    break
                time.sleep(0.1)
            with lock:
                r = assistants["handle"](item["label"])
                if desktop:
                    desktop.said("mira", r.spoken, r.ok)
                show(resting_state)
            return
        msg = {"timer": f"{salutation}, süre doldu.",
               "alarm": f"{salutation}, {when.removeprefix('saat ')} oldu, alarmınız.",
               "reminder": f"{salutation}, hatırlatma: {item['label']}."}[item["kind"]]
        if late:
            msg = f"Kapalıyken kaçırdığınız bir {'alarm' if item['kind'] == 'alarm' else 'hatırlatma'} var: " \
                  f"{when}, {item['label'] or 'alarm'}."
        log(f"Zamanlayıcı: {msg}")
        with lock:
            if desktop:
                desktop.said("mira", msg)
            with speaking:
                play_startup(mic, ui.get("alarm_sound", ""))
            speak([msg])
            show(resting_state)

    lock = threading.Lock()                       # yazılı ve sesli mesajlar sırayla: aynı sohbet geçmişi
    assistants: dict = {}                         # zamanlanmış görevler için: {"handle": bot.handle}
    timers = Scheduler(on_due)                    # kalıcı: data/zamanlayicilar.json
    from tools.agenda import Agenda
    agenda_book = Agenda()                        # kalıcı: data/takvim.json; asistan ve "Yaklaşan" paylaşır
    if desktop and desktop.window:                # pencerede "Yaklaşan" listesi
        import datetime as _dt

        def upcoming() -> list:
            names = {"alarm": "Alarm", "timer": "Zamanlayıcı", "task": "Görev"}
            out = []
            try:
                skill_items = timers.skill_source() if timers.skill_source else []
            except (OSError, ValueError):
                skill_items = []
            today = _dt.date.today()
            events = [{"kind": "event", "label": e["title"],
                       "at": _dt.datetime.fromisoformat(e["start"]).timestamp(), "all_day": e["all_day"]}
                      for e in agenda_book.between(today, today + _dt.timedelta(days=7))]
            events = [e for e in events if e["all_day"] or e["at"] > time.time()]
            for i in sorted([*timers.pending(), *skill_items, *events], key=lambda i: i["at"])[:6]:
                when = _dt.datetime.fromtimestamp(i["at"])
                day = "" if when.date() == _dt.date.today() else \
                    "Yarın " if when.date() == _dt.date.today() + _dt.timedelta(days=1) else f"{when:%d.%m} "
                clock = "" if i.get("all_day") else f"{when:%H:%M}"
                out.append({"when": f"{day}{clock}".strip() or "Bugün",
                            "label": i.get("label") or names.get(i["kind"], "")})
            return out
        desktop.window.upcoming_source = upcoming
    # ---------- asistan nesnesi ve kayıtlar ----------
    from context import History
    history = History(config.resolve("data/islemler.jsonl"))   # işlem geçmişi: iki asistan paylaşır
    bot = Assistant(chat, speak, address, log, agent, memory, timers, silent_withdraw=not args.text,
                    alternate_address=alternate_address, history=history)
    bot.agenda = agenda_book
    from tools.portable import remove_after_exit
    bot.remove_mira = remove_after_exit
    bot.calibration_prompt = calibration_prompt
    bot.hardware_options = hardware_options
    bot.confirm = bool(ui.get("confirm", True))     # false: onay sorulmaz, komut doğrudan yapılır
    bot.agent_enabled = bool(ui.get("agent", False))
    timers.skill_source = bot.skills.timers
    timers.wake()
    assistants["handle"] = bot.handle
    from tools.jobs import Jobs
    bot.jobs = Jobs(config.resolve("data/bakim_isleri.json"))      # arka plan güncellemeleri
    from changes import Ledger
    bot.changes = Ledger(config.resolve("data/degisiklikler.jsonl"))   # bilgisayarda değiştirdiklerim
    from dialog import Trace
    bot.trace = Trace(config.resolve("data/konusma_izi.jsonl"))       # ne duydum → ne karar verdim → ne dedim
    if desktop and desktop.window:                # pencere bölümleri: canlı bilgi + hatırlatma silme
        from ui import panels
        desktop.window.panel_source = panels.Source(bot, timers)
        desktop.window.live_source = panels.Live()

        def timer_remove(item_id: int) -> bool:
            item = next((i for i in timers.pending() if i.get("id") == item_id), None)
            ok = timers.remove(item_id)
            if ok and item:
                bot.changes.add(f"Pencereden silindi: {item.get('label') or item.get('kind')} ({item.get('kind')})")
            return ok
        desktop.window.timer_remove = timer_remove

    def show_extras(a, since: float, ms: float | None = None) -> None:
        """Cevabın altına: bekleyen onay için Evet/Hayır, bu komutla yapılan değişiklikler için ✓ ve ↶ Geri al."""
        if not (desktop and desktop.window):
            return
        if a._confirm is not None:
            desktop.window.ask(["Evet", "Hayır"])
        rows = [r for r in a.changes.rows(time.time() - since + 2) if r.get("at", 0) >= since] if a.changes else []
        items = [{"text": r["ne"]} for r in rows[-3:]]
        if rows and rows[-1].get("geri"):
            items.append({"text": rows[-1]["ne"], "undo": rows[-1]["geri"]})
        desktop.window.chips(items)
        if ms is not None:
            desktop.window.meta(ms)

    def notify(msg: str) -> None:                 # arka plan işi bitti: zamanlayıcı gibi söyle
        log(f"Arka plan: {msg}")
        with lock:
            if desktop:
                desktop.said("mira", msg)
            speak([msg])
            show(resting_state)
    bot.notify = notify
    bot.on_report = (lambda detail: desktop.said("mira", detail)) if desktop else (lambda detail: log(detail))
    from tools.tasks import Queue
    bot.tasks = Queue(config.resolve("data/arka_plan_isleri.json"), notify,
                      record=lambda what, note: bot.changes.add(what, note=note))
    if bot.tasks.start():                         # yarıda kalan yedekleme/dönüştürme: biten adımlar tekrarlanmaz
        log("Arka plan: yarıda kalan işlere kaldığı yerden devam ediliyor.")
    from tools.faults import FaultWatch
    mic_count = {"n": 0}                          # ana döngü saydığı mikrofon blokları (arıza izleme okur)
    bot.faults = FaultWatch(config.resolve("data/ariza_izleme.json"), config.resolve("data/ariza_raporlari"),
                            notify, mic_blocks=lambda: mic_count["n"])
    from tools.folderwatch import Watcher
    Watcher(notify, skills=bot.skills.watches, on_skill=run_skill)

    def run_cmd(cmd: str):                        # geçici ayarın süresi/koşulu bitti: eski hale getir
        log(f"Geçici ayar geri alınıyor: {cmd}")
        with lock:
            r = bot.handle(cmd)
            if desktop:
                desktop.said("mira", r.spoken, r.ok)
            show(resting_state)
        return r
    bot.run_cmd = run_cmd

    # ---------- oyun modu ve yazılı sohbet ----------
    l_keep = chat.keep_alive if chat is not None else "30m"
    gaming = {"on": ""}                           # oyun modu: öndeki oyunun adı ya da boş
    if ui.get("game_mode", True):
        from tools.gamewatch import GameWatch

        def on_game(name: str) -> None:
            gaming["on"] = name
            if name and bot.tasks.pending():            # oyunda ağır işler güvenli noktada bekler
                log(f"Arka plan: {bot.tasks.pause('oyun')}")
            elif not name:
                back = bot.tasks.resume("oyun")
                if back:
                    notify(back)
            if name:
                log(f"Oyun modu: {name} açık — sohbet modeli boşaltıldı, Mira sessiz.")
                if chat is not None:
                    chat.keep_alive = 0                      # oyun sırasında sorulursa cevaptan sonra yine boşalt
                    try:
                        chat.unload()
                        bot.changes.add(f"Oyun modu ({name}): sohbet modeli ekran kartı belleğinden boşaltıldı",
                                        note="Oyun kapanınca kendiliğinden geri yüklenir.")
                    except Exception as e:
                        log(f"Sohbet modeli boşaltılamadı: {e}")
            else:
                log("Oyun kapandı: normal düzen.")
                if chat is not None:
                    chat.keep_alive = l_keep
                    threading.Thread(target=lambda: _prepare_chat(chat, 5), daemon=True).start()
        watcher = GameWatch(on_game, tuple(ui.get("game_extra", [])))
        bot.game = lambda: watcher._pid if watcher.game else 0
    if desktop and desktop.window:
        win = desktop.window

        def write(sentences) -> str:              # yazılı cevap: sesli okunmaz, cümle cümle akar
            said = []
            for sentence in sentences:
                sentence = clean(sentence)
                if sentence:
                    win.stream(sentence)
                    said.append(sentence)
            return " ".join(said)

        text_bot = Assistant(chat, write, address, log, agent, memory, timers, silent_withdraw=True,
                             alternate_address=alternate_address, history=history)
        text_bot.hardware_options = hardware_options
        text_bot.confirm, text_bot.agent_enabled = bot.confirm, bot.agent_enabled
        text_bot.remove_mira = bot.remove_mira
        text_bot.jobs, text_bot.notify = bot.jobs, notify
        text_bot.on_report = bot.on_report
        text_bot.changes, text_bot.tasks, text_bot.faults = bot.changes, bot.tasks, bot.faults
        text_bot.trace = bot.trace

        def agent_exit() -> None:                 # ajan ekranında Esc
            if agent.active:
                agent.leave()
                apply_agent(type("R", (), {"agent": False})())

        def handle_text(text: str) -> None:
            from textutil import fold
            started = time.time()
            with lock:                            # sesli sorulan onaya pencereden "Evet/Hayır" da cevap olur
                if not text_bot._confirm and bot._confirm and (bot._confirm[0] == "skill" or fold(text) in ("evet", "hayır")):
                    text_bot._confirm, bot._confirm = bot._confirm, None
                r = text_bot.handle(text)
            if not (r.intent == "mira_remove" and r.quit):
                bot.trace.add(raw=text, snapped=text, final=text, source="yazı", intent=r.intent, args={},
                              spoken=r.spoken, ok=r.ok, ms=r.ms_route + r.ms_action)
            win.done(r.ok)
            if report_detail(r):
                win.add("mira", report_detail(r))
            show_extras(text_bot, started, r.ms_route)
            win.state(resting_state)
            log(f"Yazı: {text} → Mira ({r.intent}): {r.spoken}  [{r.ms_route + r.ms_action:.0f} ms]")
            apply_agent(r)
            if r.withdraw:
                if r.intent == "goodnight" and desktop.stop.wait(1.5):
                    return
                desktop.park()
            if r.quit:
                desktop.stop.set()

        desktop.chat, desktop.handle_text, desktop.agent_exit = chat, handle_text, agent_exit
    # ---------- mikrofon, konuşma algılama, uyandırma ----------
    mic = ep = None
    if stt_l is not None:
        mic, check = _start_mic(a)
        report(None, check)
        if mic:
            import numpy as np

            try:
                from audio.vad import Endpointer, SileroVAD

                vad = SileroVAD(a["samplerate"])
                if not vad.probs(np.zeros(a["samplerate"] // 10, dtype=np.int16)):
                    raise RuntimeError("deneme girişine sonuç vermedi")
                ep = Endpointer(vad, a["samplerate"], **cfg["vad"])
            except Exception as e:
                report(None, startup.Check("konuşma algılama", False, str(e)))
    if mic and desktop and desktop.window:
        def mic_switch(off: bool) -> bool:
            log("Mikrofon kapatıldı (düğme)." if off else "Mikrofon açıldı (düğme).")
            return mic.set_off(off)

        desktop.window.on_mic = mic_switch
    wake = listener = None                        # "Hey Mira" + komut yedeği: Vosk küçük, ağır yüklemelerden önce açılır
    wake_cfg = cfg.get("wake", {})
    if ep and wake_cfg.get("enabled", False):
        def confirm(audio):                       # sınırdaki "Hey Mira"yı Whisper doğrular (yüklendiyse)
            stt = stt_l.get() if stt_l.ready else None
            return stt.transcribe_wake(audio)[0] if stt else None
        try:
            wake = WakeListener(ep.vad, config.resolve(wake_cfg["model_path"]), a["samplerate"], confirm, log,
                                config.resolve("data/uyandirma"))
            listener = CommandListener(None, a["samplerate"], model=wake.model)
        except (ImportError, OSError, RuntimeError) as exc:
            report(None, startup.Check("sesli uyandırma", False, f"Vosk açılamadı: {exc}"))
    if wake and wake_cfg.get("barge_in", True):
        from audio.barge import Barge, Watch
        from audio.vad import SileroVAD

        barge_clap = ClapDetector(a["samplerate"], **cfg["clap"]) if cfg["clap"]["enabled"] else None
        from audio.aec import Reference

        played = Reference(a["samplerate"])      # ses motoru yüklenince ona verilir (aşağıda)
        barge["watch"] = Watch(Barge(SileroVAD(a["samplerate"]), wake.model, a["samplerate"], barge_clap), mic, log,
                               reference=played)
        barge["reference"] = played
    # ---------- arka planda yüklenenler ve açılış selamı ----------
    # Ağır yüklemeler hafif parçalardan sonra: aynı anda başlasalar mikrofon/uyandırma onları bekliyordu (7,8 sn)
    def report_voice(tts, checks) -> None:
        report(tts, checks)
        detail = next(c.detail for c in reversed(checks) if c.name == "ses sentezi")
        if tts is None and checks[-1].name == "ses çıkışı":
            detail = f"Etkin ses yok. {detail.removeprefix('Etkin ses: ')} çalınamadı."
        log_voice_status(detail)
        if desktop and desktop.window:
            desktop.window.set_voice_status(detail)

    if desktop and desktop.window:
        def preview_voice(choice: str) -> str:
            with lock:
                return _preview_voice(choice, cfg["tts"], mic)

        desktop.window.on_voice_preview = preview_voice
    voice = Loading(_load_voice, cfg, args.tts_engine, on_done=report_voice)
    if chat is not None:
        Loading(_prepare_chat, chat, on_done=report)
    if not args.autostart:                        # açılışta sessiz: ses yok, selam yalnız pencerede
        def greet() -> None:
            with speaking:
                play_startup(mic, ui.get("startup_sound", ""))
            voice.get()
            if not (greeting_cut.is_set() or (desktop and desktop.stop.is_set())):
                with lock:
                    speak([salutation], extra_stop=greeting_cut.is_set)
        threading.Thread(target=greet, daemon=True, name="selam").start()

    if args.text:
        return text_loop(bot)
    if ep is None:
        if mic:
            mic.stop()
        log("Sesli sohbet kullanılamıyor.")
        if desktop and desktop.window:
            desktop.voice_ready = False
            resting_state = "degraded"
            show("degraded")
            desktop.window.add("mira", "Yazarak devam edebilirsiniz.")
            desktop.stop.wait()
            timers.stop()
            return 0
        timers.stop()
        return 1
    mic.flush()                     # açılış denemesi sırasında biriken sesi kullanma

    # ---------- dinleme döngüsü ----------
    clap = ClapDetector(a["samplerate"], **cfg["clap"]) if cfg["clap"]["enabled"] else None
    follow_timeout = dict(cfg["vad"], start_timeout_s=ui["follow_up_s"])
    ep_follow = Endpointer(ep.vad, a["samplerate"], **follow_timeout)
    wake_help = '"Hey Mira" deyin, iki kez alkışlayın ' if wake else "iki kez alkışlayın "
    early = EarlyText(lambda audio: _transcribe(audio, stt_l.get(), listener))
    log(f"Hazır ({time.perf_counter() - t_boot:.1f} sn). Uyandırmak için " + wake_help
        + ("ya da Enter'a basın. Konuşurken Esc: sus. Çıkış: Ctrl+C" if CONSOLE else "ya da mikrofon düğmesine basın.")
        + f" | RAM {proc.memory_info().rss / 2**20:.0f} MB")

    more_questions = startup.more_questions(address, alternate_address)
    active = None            # dinleyen Endpointer ya da None (beklemede)
    misheard = 0             # art arda anlaşılmayan söz sayısı ("tekrar eder misiniz")
    mic_blocks = mic_peak = 0
    mic_report_at = time.monotonic() + 60
    resting_state = "idle"
    if desktop:
        desktop.voice_ready = True
    show("idle")
    try:
        while not desktop or not desktop.stop.is_set():
            item = mic.read(timeout=0.2)
            if item is not None:
                samples = item[1]
                mic_blocks += 1
                mic_count["n"] += 1
                mic_peak = max(mic_peak, -int(samples.min()), int(samples.max()))
                if active is not None and desktop and desktop.window:    # dinlerken pencerede dalga + küre
                    desktop.window.mic(min(1.0, 4 * float((samples.astype("float32") ** 2).mean()) ** .5 / 32768))
            if time.monotonic() >= mic_report_at:
                log(f"Mikrofon veri: {mic_blocks} blok, ses seviyesi tepe {mic_peak / 32768:.4f}.")
                mic_blocks = mic_peak = 0
                mic_report_at = time.monotonic() + 60
            if desktop and desktop.dismiss.is_set():
                desktop.dismiss.clear()
                desktop.wake.clear()
                active = None
                if clap:
                    clap.reset()
                if wake:
                    wake.reset()
                show("idle")
                continue
            if active is None:
                woke = "enter" in keys() and "Enter"
                if desktop and desktop.wake.is_set():
                    desktop.wake.clear()
                    if mic.off:                       # sesli sohbet düğmesi ya da kısayol: önce mikrofonu aç
                        mic.set_off(False)
                        if desktop.window:
                            desktop.window.mic_off(False)
                    woke = "tepsi"
                if barge_wake.is_set():
                    barge_wake.clear()
                    woke = "Hey Mira (konuşurken)"
                if item and clap and clap.process(item[1]):
                    woke = "çift alkış"
                hit = wake.feed(item[1]) if not woke and item and wake else None
                if hit:
                    woke = "Hey Mira"
                if woke:
                    greeting_cut.set()
                    show("listening")
                    answer = next(voice_welcomes)
                    if desktop and desktop.window:
                        desktop.window.voice_welcome(answer)
                    log(f"Uyandım ({woke}). Dinliyorum...")
                    rest = hit.rest if hit and len(hit.rest) > a["samplerate"] // 4 else None
                    if rest is None:              # "Hey Mira" tek başına: "Evet efendim?" de ve komutu bekle
                        if voice.ready and voice.get():
                            speak([answer])       # konuşurken mikrofon kapalı (yankı komut sanılmasın)
                            show("listening")
                        else:                     # ses henüz yükleniyor: bip
                            winsound.Beep(880, 90)
                            mic.after_cue(a["cue_tail_ms"])
                    active = ep                   # "Hey Mira, sesi aç": komutun başı kaybolmasın, bip yok
                    if wake:
                        wake.reset()
                    active.start(rest)
                continue
            if item is None:
                continue
            u = active.feed(*item)
            if u is None:
                if stt_l.ready and stt_l.get() is not None:
                    early.watch(active)           # sessizlik sayılırken çözmeye başla (bekleme süresi aynı)
                continue
            following, key = active is ep_follow, active.quiet_key(0)
            active = None
            if clap:
                clap.reset()
            if wake:
                wake.reset()
            if u.reason == "konuşma_yok":
                log("Sohbet bitti, beklemeye dönüyorum." if following else "Konuşma duyulmadı, beklemeye dönüyorum.")
                show("idle")
                continue

            show("processing")
            if not stt_l.ready:
                log("Ses tanıma hâlâ yükleniyor, bitince çözeceğim...")
            stt = stt_l.get()
            if stt is None:
                msg = "Ses tanıma çalışmıyor; yazarak devam edebilirsiniz."
                log(f"Ses tanıma hatası: {msg}")
                if desktop:
                    desktop.said("mira", msg, False)
                speak([msg])
                show("idle")
                continue
            text, conf, stt_ms = early.text(key, u.audio)
            t1 = time.perf_counter()
            if listener and listener.last_source == "komut":
                conf = 0.0                        # Vosk listedeki bir komutu güvenle duydu (her kelime ≥ 0,90)
                log(f"Komut katmanı: Whisper anlayamadı, Vosk '{text}' duydu.")
            log(f"Siz: {text or '(boş)'}  [STT {stt_ms:.0f} ms | güven {conf:.2f} | son konuşma→metin "
                f"{1000 * (t1 - u.t_last_speech):.0f} ms]")
            answer = bot._ask and any(ch.isdigit() for ch in text) and conf >= LOW_CONFIDENCE   # "Saat kaça?" → "18.30"
            if unclear(text, conf) and not answer:
                misheard += 1
                if misheard <= 2 and not invented(text) and not (desktop and desktop.dismiss.is_set()):
                    ask = "Tam anlayamadım, tekrar eder misiniz?" if misheard == 1 else \
                        "Yine anlayamadım. Biraz daha yakından ve yavaşça söyler misiniz?"
                    log(f"Anlaşılmadı: {ask}")
                    if desktop:
                        desktop.said("mira", ask)
                    speak([ask])
                    active = ep_follow
                    active.start()
                    show("listening")
                else:
                    misheard = 0
                    show("idle")
                continue
            misheard = 0
            if desktop and (desktop.dismiss.is_set() or desktop.stop.is_set()):
                continue
            if following and bot._ask is None and not understand.addressed(text) \
                    and not understand.candidate(text) and route(text).name == "chat":
                log(f"Başkasına söylendi sanıp sustum: {text}")      # "Mesela", "Windows 11 Pro olanı."
                show("idle")
                continue
            if desktop:
                desktop.said("me", text)
            started = time.time()
            with lock:
                r = bot.handle(text)
            raw = getattr(listener, "last_raw", "") or text
            if not (r.intent == "mira_remove" and r.quit):
                bot.trace.add(raw=raw, snapped=getattr(listener, "last_snapped", "") or raw, final=text,
                              source=getattr(listener, "last_source", "") or "whisper", intent=r.intent, args={},
                              spoken=r.spoken, ok=r.ok, conf=conf, ms=stt_ms)
            if desktop:
                desktop.said("mira", r.spoken, r.ok)
                if report_detail(r):
                    desktop.said("mira", report_detail(r))
                show_extras(bot, started, r.ms_route)
            apply_agent(r)
            log(f"Mira ({r.intent}{'' if r.ok else ', başarısız'}): {r.spoken}  [karar {r.ms_route:.0f} ms | "
                f"eylem+konuşma {r.ms_action:.0f} ms"
                + (f" | model ilk cümle {chat.first_ms:.0f} ms" if r.intent == "chat" and chat and chat.first_ms else "")
                + f" | RAM {proc.memory_info().rss / 2**20:.0f} MB]"
                + (f"  ({r.detail})" if r.detail else ""))
            if r.quit:
                break
            if r.withdraw:
                _wait_silently(mic, desktop, show)
                continue
            ask_more = (ui.get("ask_more", True) and bot.ask_more_today() and not gaming["on"] and r.ok and not r.follow_up
                        and not r.withdraw and r.intent not in ("stop", "empty", "repeat", "agent_enter"))
            if ask_more and not (desktop and desktop.dismiss.is_set()):
                question = next(more_questions)   # görev bitti: çekilme, sor ve dinlemeye devam et
                if desktop:
                    desktop.said("mira", question)
                speak([question])
                r.follow_up = True
            if r.follow_up and not (desktop and desktop.dismiss.is_set()):
                active = ep_follow
                active.start()
                show("listening")
            else:
                show("idle")
    except KeyboardInterrupt:
        log("Kapatılıyor.")
    finally:
        mic.stop()
        if mic.dropped or mic.overflows:
            log(f"Uyarı: {mic.dropped} parça düşürüldü, {mic.overflows} taşma.")
    return 0


# ---------- yardımcı döngüler ----------
def _wait_silently(mic: Mic, desktop, show) -> None:
    mic.flush()
    if desktop:
        desktop.park()
    else:
        show("idle")


def text_loop(bot: Assistant) -> int:
    log("Yazı modu: bir şey yazıp Enter'a basın (boş satır: çıkış).")
    while True:
        try:
            text = input("Siz> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if not text:
            return 0
        r = bot.handle(text)
        if r.intent in ("hardware_report", "machine_settings", "mira_remove", "skill") and r.detail:
            print(r.detail)
        log(f"Mira ({r.intent}): {r.spoken}  [karar {r.ms_route:.0f} ms | eylem+konuşma {r.ms_action:.0f} ms]")
        if r.quit:
            return 0


if __name__ == "__main__":
    sys.exit(main())
