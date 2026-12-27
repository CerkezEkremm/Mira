"""Arızalar: "oyun dondu, bir bak, düzeltebileceğin bir şey varsa düzelt" ve "bir daha olursa bana sebebini göster".

Teşhis yalnız ölçülen ve kayıtta görülen şeyi söyler. Mira'nın kendi yaptığı tek düzeltme sohbet modelini ekran kartı
belleğinden boşaltmaktır (ölçerek); uygulama kapatma, sürücü güncelleme, yeniden başlatma yalnız önerilir ve onay ister.

İzleme: istenen arıza türü için birkaç saat boyunca 2 sn'de bir hafif ölçüm (işlemci, bellek, disk, ekran kartı, öndeki
uygulama) son 2 dakikalık halkada tutulur. Arıza tekrar edince o ana ait rapor data/ariza_raporlari/ altına yazılır ve
kısaca söylenir. İzleme kalıcıdır (Mira yeniden açılınca süresi bitmediyse sürer).
"""
from __future__ import annotations

import collections
import re
import ctypes
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

from tools import Result

KINDS = {"donma": "donma", "mikrofon": "mikrofon kesilmesi", "wifi": "Wi-Fi kopması",
         "bluetooth": "uykudan sonra Bluetooth kaybı"}
_GAMEISH = ("oyun", "ekran kartı", "uygulama")


def foreground() -> tuple[str, bool, int]:
    """(öndeki uygulamanın adı, yanıt vermiyor mu, pid)."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = psutil.Process(pid.value).name().removesuffix(".exe") if pid.value else ""
        return name, bool(hwnd and user32.IsHungAppWindow(hwnd)), pid.value
    except Exception:
        return "", False, 0


def _wifi_up() -> bool | None:
    try:
        stats = psutil.net_if_stats()
    except OSError:
        return None
    wifi = [v.isup for k, v in stats.items() if "wi-fi" in k.lower() or "kablosuz" in k.lower() or "wlan" in k.lower()]
    return any(wifi) if wifi else None


class Sampler:
    """Hafif ölçüm: ekran kartı her 5 ölçümde bir (nvidia-smi ~0,1 sn)."""

    def __init__(self, gpu: Callable[[], dict | None] | None = None):
        from tools import sysmon
        self._gpu = gpu or sysmon.gpu
        self._disk = psutil.disk_io_counters()
        self._t = time.monotonic()
        self._n = 0
        self._last_gpu: dict | None = None
        psutil.cpu_percent(None)

    def __call__(self) -> dict:
        now = time.monotonic()
        disk = psutil.disk_io_counters()
        dt = max(0.1, now - self._t)
        mb = ((disk.read_bytes + disk.write_bytes) - (self._disk.read_bytes + self._disk.write_bytes)) / dt / 1024**2 \
            if disk and self._disk else 0.0
        self._disk, self._t = disk, now
        if self._n % 5 == 0:
            self._last_gpu = self._gpu()
        self._n += 1
        app, hung, _ = foreground()
        g = self._last_gpu or {}
        return {"t": time.time(), "cpu": psutil.cpu_percent(None), "ram": psutil.virtual_memory().percent,
                "disk_mb": round(mb, 1), "vram": g.get("vram_used"), "vram_total": g.get("vram_total"),
                "gpu": g.get("util"), "gpu_temp": g.get("temp"), "app": app, "hung": hung, "wifi": _wifi_up()}


def _peaks(ring: list[dict]) -> dict:
    def top(key):
        vals = [s[key] for s in ring if s.get(key) is not None]
        return max(vals) if vals else None
    return {k: top(k) for k in ("cpu", "ram", "disk_mb", "vram", "gpu", "gpu_temp")} | {
        "vram_total": next((s["vram_total"] for s in reversed(ring) if s.get("vram_total")), None)}


def _findings(p: dict, app: str = "", hung: bool = False) -> list[str]:
    """Kesin ölçülen dikkat çekici değerler (eşiklerle); hiçbiri yoksa boş."""
    out = []
    if hung and app:
        out.append(f"{app} yanıt vermiyordu")
    if p.get("vram") and p.get("vram_total") and p["vram"] / p["vram_total"] >= 0.9:
        out.append(f"ekran kartı belleği doluydu ({p['vram']:.1f} / {p['vram_total']:.0f} GB)")
    if p.get("ram") and p["ram"] >= 90:
        out.append(f"bellek yüzde {p['ram']:.0f} doluydu")
    if p.get("cpu") and p["cpu"] >= 95:
        out.append(f"işlemci yüzde {p['cpu']:.0f} doluydu")
    if p.get("gpu_temp") and p["gpu_temp"] >= 87:
        out.append(f"ekran kartı {p['gpu_temp']:.0f} dereceydi")
    if p.get("disk_mb") and p["disk_mb"] >= 400:
        out.append(f"disk saniyede {p['disk_mb']:.0f} MB okuyup yazıyordu")
    return out


def _guess(kind: str, p: dict, hung: bool, log_text: str = "") -> str:
    """Tahmini neden: ölçülen bulgulardan çıkarım, kesin değil. Bulgu yoksa 'belirlenemedi'."""
    low = log_text.lower()
    if kind == "mikrofon":
        return "mikrofon başka bir uygulamaya geçmiş, sessize alınmış ya da bağlantısı kopmuş olabilir"
    if kind == "wifi":
        return "modem/erişim noktası bağlantıyı düşürmüş ya da sürücü uykudan sonra toparlanamamış olabilir"
    if kind == "bluetooth":
        return "uykudan dönüşte Bluetooth sürücüsü cihazı yeniden bağlayamamış olabilir"
    if p.get("vram") and p.get("vram_total") and p["vram"] / p["vram_total"] >= 0.9:
        return "ekran kartı belleği yetmedi; oyun dokuları sistem belleğine taşınırken takılmış olabilir"
    if p.get("ram") and p["ram"] >= 90:
        return "bellek yetmedi; Windows diske takas yaparken takılmış olabilir"
    if "sürücü" in low or "driver" in low or "nvlddmkm" in low:
        return "ekran kartı sürücüsü yanıt vermeyi bırakıp yeniden başlamış olabilir"
    if p.get("cpu") and p["cpu"] >= 95:
        return "işlemci tamamen doluydu; arka plandaki bir iş oyunu yavaşlatmış olabilir"
    if p.get("disk_mb") and p["disk_mb"] >= 400:
        return "disk yoğun çalışıyordu (güncelleme, tarama ya da kopyalama) ve oyun dosya beklemiş olabilir"
    if hung:
        return "uygulamanın kendisi takılmış olabilir; ölçümlerde bilgisayar kaynaklı bir darboğaz görünmüyor"
    return "belirlenemedi; ölçümlerde aşırı bir değer yok"


def _measures(p: dict) -> str:
    def f(v, unit):
        return "?" if v is None else f"{v:.0f}{unit}"
    vram = "?" if p.get("vram") is None else f"{p['vram']:.1f}/{p.get('vram_total') or 0:.0f} GB"
    return (f"Tepe değerler: işlemci {f(p.get('cpu'), '%')}, bellek {f(p.get('ram'), '%')}, ekran kartı "
            f"{f(p.get('gpu'), '%')} ve {f(p.get('gpu_temp'), '°C')}, ekran kartı belleği {vram}, disk "
            f"{f(p.get('disk_mb'), ' MB/sn')}")


def _tr(text: str) -> str:
    """Sesli okunacak ondalıklar Türkçe: 7.6 → 7,6 (dosya adlarındaki saatlere dokunmaz)."""
    return re.sub(r"(?<![\d-])(\d+)\.(\d)(?=\s*(GB|°|$|\s|/))", r"\1,\2", text)


def check_freeze(chat=None, events_minutes: int = 15) -> tuple[Result, int]:
    """'Oyun dondu, bir bak': (sonuç, kapatılması önerilen pid ya da 0). Sohbet modeli ekran kartındaysa boşaltır ve ölçer."""
    from tools import events, sysmon
    app, hung, pid = foreground()
    psutil.cpu_percent(None)
    time.sleep(0.5)
    g = sysmon.gpu() or {}
    now = {"cpu": psutil.cpu_percent(None), "ram": psutil.virtual_memory().percent, "vram": g.get("vram_used"),
           "vram_total": g.get("vram_total"), "gpu": g.get("util"), "gpu_temp": g.get("temp"), "disk_mb": None}
    seen = _findings(now, app, hung)
    fixed, detail = [], [f"Şimdi: {_measures(now)}. Öndeki uygulama: {app or '?'}"
                         f"{' (yanıt vermiyor)' if hung else ''}."]
    held = chat.vram() if chat is not None else 0.0
    if held:
        try:
            chat.unload()
            time.sleep(1.5)
            after = (sysmon.gpu() or {}).get("vram_used")
            freed = f"; ekran kartı belleği {now['vram']:.1f} GB'tan {after:.1f} GB'a indi" if after and now["vram"] else ""
            fixed.append(f"sohbet modelim ekran kartında {held:.1f} GB tutuyordu, boşalttım{freed}")
        except Exception as e:
            detail.append(f"Sohbet modeli boşaltılamadı: {e}")
    log = events.explain(events_minutes, "oyun")
    detail.append(log.detail or log.say)
    driver = "sürücü" in log.say or "ekran kartı" in log.say.casefold()
    crashed = [s for s in log.say.split(". ") if "çöktü" in s or "yanıt vermeyi bıraktı" in s]
    parts = []
    if seen:
        parts.append("Kesin gördüğüm: " + ", ".join(seen) + ".")
    if crashed:
        parts.append("Kayıtlarda: " + ". ".join(c.rstrip(".") for c in crashed[:2]) + ".")
    if fixed:
        parts.append(fixed[0][0].upper() + fixed[0][1:] + ".")
    suggest = []
    if driver:
        suggest.append("ekran kartı sürücüsü kayıtlarda geçiyor; sürücüyü kontrol etmemi isterseniz 'ekran kartı "
                       "sürücüm güncel mi' deyin")
    close = pid if hung and app and app.lower() not in ("explorer", "pythonw", "python") else 0
    if close:
        suggest.append(f"{app} yanıt vermiyor; kapatmamı isterseniz evet deyin, kaydedilmemiş ilerleme gidebilir")
    if not parts:
        parts.append("Şu an ölçtüğüm değerler normal, son "
                     f"{events_minutes} dakikada çökme ya da sürücü kaydı da yok; donmanın sebebini kesin göremedim.")
        suggest.append("'bir daha olursa sebebini göster' derseniz izleyip o anı yakalarım")
    say = _tr(" ".join(parts + [s[0].upper() + s[1:] + "." for s in suggest]))
    return Result(True, say, "\n".join(detail)), close


class FaultWatch:
    def __init__(self, path: Path, reports: Path, notify: Callable[[str], None],
                 mic_blocks: Callable[[], int] | None = None, sampler: Callable[[], dict] | None = None,
                 events_check: Callable[[int], tuple[list, list]] | None = None, interval: float = 2.0):
        self.path, self.reports, self.notify = path, reports, notify
        self.mic_blocks = mic_blocks
        self._sampler = sampler
        self._events = events_check
        self.interval = interval
        self.ring: collections.deque[dict] = collections.deque(maxlen=int(120 / interval))
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._state: dict = {}
        try:
            self.watches: dict[str, float] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.watches = {}
        self.watches = {k: v for k, v in self.watches.items() if v > time.time()}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        if self.watches:
            self._start()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.watches), encoding="utf-8")
        except OSError:
            pass

    def watch(self, kind: str, hours: float = 6) -> str:
        with self._lock:
            self.watches[kind] = time.time() + hours * 3600
            self._save()
        self._start()
        until = datetime.fromtimestamp(self.watches[kind])
        return (f"Tamam, {KINDS[kind]} için {hours:g} saat, saat {until:%H.%M}'e kadar izliyorum. Tekrar ederse o "
                f"ana ait kısa bir rapor vereceğim.")

    def stop(self, kind: str = "") -> str:
        with self._lock:
            gone = [k for k in self.watches if not kind or k == kind]
            for k in gone:
                del self.watches[k]
            self._save()
        if not gone:
            return "Şu an izlediğim bir arıza yok."
        return "Arıza izlemeyi bıraktım: " + ", ".join(KINDS[k] for k in gone) + "."

    def status(self) -> str:
        with self._lock:
            w = dict(self.watches)
        if not w:
            return ""
        return "Arıza izliyorum: " + ", ".join(f"{KINDS[k]} (saat {datetime.fromtimestamp(v):%H.%M}'e kadar)"
                                                for k, v in w.items()) + "."

    def _start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="ariza-izleme")
        self._thread.start()

    def _loop(self) -> None:
        sampler = self._sampler or Sampler()
        prev_t, ev_at = time.time(), 0.0
        while not self._stop.is_set():
            with self._lock:
                self.watches = {k: v for k, v in self.watches.items() if v > time.time()}
                active = set(self.watches)
            if not active:
                self._save()
                return
            s = sampler()
            gap = s["t"] - prev_t
            prev_t = s["t"]
            self.ring.append(s)
            fired = self.detect(active, s, gap)
            if "donma" in active and not fired and time.time() - ev_at > 30:
                ev_at = time.time()
                fired = self._new_hang_event()
            if fired:
                self._fire(*fired)
            self._stop.wait(self.interval)

    def detect(self, active: set[str], s: dict, gap: float) -> tuple[str, str] | None:
        """Bir ölçümde tetikleyici var mı: (tür, ne oldu)."""
        st = self._state
        if "donma" in active:
            st["hung"] = st.get("hung", 0) + 1 if s.get("hung") else 0
            if st["hung"] == 3:                                   # ~6 sn yanıt vermiyor
                return "donma", f"{s.get('app') or 'Öndeki uygulama'} yanıt vermeyi bıraktı"
        if "mikrofon" in active and self.mic_blocks is not None:
            n = self.mic_blocks()
            last = st.get("mic")
            st["mic"] = n
            st["mic_still"] = st.get("mic_still", 0) + 1 if last is not None and n == last else 0
            if st["mic_still"] == max(3, int(10 / self.interval)):  # ~10 sn hiç ses bloğu gelmedi
                return "mikrofon", "mikrofondan ses gelmesi durdu"
        if "wifi" in active and s.get("wifi") is not None:
            was = st.get("wifi")
            st["wifi"] = s["wifi"]
            if was and not s["wifi"]:
                return "wifi", "Wi-Fi bağlantısı koptu"
        if "bluetooth" in active and gap > 60:                    # bilgisayar uyudu ve uyandı
            st["resumed_at"] = s["t"]
        if "bluetooth" in active and st.get("resumed_at") and s["t"] - st["resumed_at"] > 20:
            st["resumed_at"] = 0
            from tools import winmaint
            dev = winmaint.device_problem("bluetooth")
            if not dev.ok:
                return "bluetooth", f"uykudan sonra Bluetooth sorunu: {dev.say}"
        return None

    def _new_hang_event(self) -> tuple[str, str] | None:
        from tools import events
        try:
            rows, _ = (self._events or events.recent)(1)
        except Exception:
            return None
        seen = self._state.setdefault("events", set())
        for e in rows:
            key = (e.stamp.isoformat(), e.provider, e.event_id)
            if e.topic in _GAMEISH and e.level <= 3 and key not in seen and \
                    any(w in e.summary for w in ("yanıt vermeyi bıraktı", "çöktü", "sürücü")):
                seen.add(key)
                return "donma", e.summary.rstrip(".")
        return None

    def _fire(self, kind: str, what: str) -> None:
        if time.time() - self._last.get(kind, 0) < 600:          # aynı tür için 10 dk'da bir rapor
            return
        self._last[kind] = time.time()
        ring = list(self.ring)[-30:]                             # son ~1 dakika
        p = _peaks(ring)
        last = ring[-1] if ring else {}
        seen = _findings(p)
        stamp = datetime.now()
        hung = any(s.get("hung") for s in ring)
        log_text = ""
        try:
            from tools import events
            log = events.explain(5, "oyun" if kind == "donma" else kind)
            log_text = log.detail or log.say
        except Exception:
            log = None
        lines = [f"{KINDS[kind].capitalize()} — {stamp:%d.%m.%Y %H:%M:%S}", f"Ne oldu: {what}.",
                 f"Öndeki uygulama: {last.get('app') or '?'}", "",
                 "GÖZLENEN (ölçüldü): " + ("; ".join(seen) if seen else "eşiği aşan bir değer yok") + ".",
                 _measures(p) + " (son 1 dakika).",
                 "TAHMİNİ NEDEN (kesin değil): " + _guess(kind, p, hung, log_text) + ".", "",
                 "Saniye saniye (son 1 dakika):"]
        for s in ring:
            lines.append(f"{datetime.fromtimestamp(s['t']):%H:%M:%S} işlemci %{s['cpu']:.0f} bellek %{s['ram']:.0f} "
                         f"disk {s['disk_mb']} MB/sn ekran kartı belleği {s.get('vram')} GB {s.get('app', '')}"
                         f"{' YANITSIZ' if s.get('hung') else ''}")
        if log is not None:
            lines += ["", "Windows ve Mira kayıtları (son 5 dk):", log_text]
        name = f"{stamp:%Y%m%d-%H%M%S}-{kind}.txt"
        try:
            self.reports.mkdir(parents=True, exist_ok=True)
            (self.reports / name).write_text("\n".join(lines), encoding="utf-8")
        except OSError:
            name = ""
        why = f" O anda {', '.join(seen)}." if seen else " O anki ölçümlerde aşırı bir değer görmedim."
        self.notify(_tr(f"{KINDS[kind].capitalize()} tekrar etti (saat {stamp:%H.%M}): {what}.{why}"
                    + (f" Raporu {name} adıyla arıza raporlarına yazdım." if name else "")))
