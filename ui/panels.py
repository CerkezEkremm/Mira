"""Pencere bölümleri: düğme kataloğu + panellerin canlı bilgisi (yalnız okuma).

Her düğme bir Türkçe komut gönderir; komut yazılan mesajla aynı yoldan (Assistant.handle) geçer. Böylece
onay isteyen işler pencereden de onay ister, yapılan her şey sohbete ve değişiklik defterine yazılır.
`fill` olan düğmeler komutu yazı kutusuna koyar, kullanıcı tamamlar (ör. "… çal").
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import time
from pathlib import Path

SECTIONS = [
    ("chat", "Sohbet"), ("pc", "Bilgisayar"), ("bell", "Hatırlatmalar"), ("file", "Dosyalar ve belgeler"),
    ("music", "Müzik"), ("auto", "Otomasyon"), ("pulse", "Durum ve bakım"), ("mem", "Hafıza"),
]

# (bölüm, grup, etiket, komut, beklenen niyet, seçenekler)  seçenekler: risk = Mira onay ister,
# fill = yazı kutusuna konur (komut burada örnek tamamlanmış hâlidir; kutuya `fill` metni gider)
CATALOG: list[tuple[str, str, str, str, str, dict]] = [
    # Bilgisayar
    # panelde kaydırıcı/anahtar olanlar: yalnız Ctrl+K aramasında (hidden)
    ("pc", "Ses ve ekran", "Sesi artır", "sesi biraz artır", "volume_change", {"hidden": True}),
    ("pc", "Ses ve ekran", "Sesi azalt", "sesi biraz kıs", "volume_change", {"hidden": True}),
    ("pc", "Ses ve ekran", "Parlaklığı artır", "parlaklığı artır", "brightness_change", {"hidden": True}),
    ("pc", "Ses ve ekran", "Parlaklığı azalt", "parlaklığı azalt", "brightness_change", {"hidden": True}),
    ("pc", "Kablosuz", "Wi-Fi'yi aç", "wifiyi aç", "radio", {"hidden": True}),
    ("pc", "Kablosuz", "Wi-Fi'yi kapat", "wifiyi kapat", "radio", {"hidden": True}),
    ("pc", "Kablosuz", "Bluetooth'u aç", "bluetoothu aç", "radio", {"hidden": True}),
    ("pc", "Kablosuz", "Bluetooth'u kapat", "bluetoothu kapat", "radio", {"hidden": True}),
    ("pc", "Kablosuz", "Uçak modunu aç", "uçak modunu aç", "airplane", {"hidden": True}),
    ("pc", "Kablosuz", "Uçak modunu kapat", "uçak modunu kapat", "airplane", {"hidden": True}),
    ("pc", "Ekran", "Gece ışığını aç", "gece ışığını aç", "night_light", {"hidden": True}),
    ("pc", "Ekran", "Gece ışığını kapat", "gece ışığını kapat", "night_light", {"hidden": True}),
    ("pc", "Bildirim", "Rahatsız etmeyi aç", "rahatsız etme modunu aç", "dnd", {"hidden": True}),
    ("pc", "Bildirim", "Rahatsız etmeyi kapat", "rahatsız etme modunu kapat", "dnd", {"hidden": True}),
    ("pc", "Ses ve ekran", "Sesi kapat", "sesi kapat", "mute", {}),
    ("pc", "Ses ve ekran", "Sesi aç", "sesi aç", "unmute", {}),
    ("pc", "Ses ve ekran", "Ses aygıtları", "hangi ses cihazları var", "audio_devices", {}),
    ("pc", "Ses ve ekran", "Kulaklığa geç", "kulaklığa geç", "audio_switch", {}),
    ("pc", "Ses ve ekran", "Hoparlöre geç", "hoparlöre geç", "audio_switch", {}),
    ("pc", "Ses ve ekran", "Koyu Windows teması", "koyu moda geç", "windows_theme", {}),
    ("pc", "Ses ve ekran", "Açık Windows teması", "açık moda geç", "windows_theme", {}),
    ("pc", "Pencereler", "Masaüstünü göster", "masaüstünü göster", "show_desktop", {}),
    ("pc", "Pencereler", "Ekran görüntüsü", "ekran görüntüsü al", "screenshot", {}),
    ("pc", "Pencereler", "Düzeni kaydet", "çalışma düzenimi kaydet", "layout_save", {}),
    ("pc", "Pencereler", "Ekrandakini oku", "ekranı oku", "screen_read", {}),
    ("pc", "Pencereler", "Ekrandaki hata ne?", "ekrandaki hata ne", "screen_ask", {}),
    ("pc", "Uygulamalar", "Uygulama aç…", "hesap makinesini aç", "app_open", {"fill": " aç"}),
    ("pc", "Uygulamalar", "Kurulu uygulamalar", "hangi uygulamalar kurulu", "apps_installed", {}),
    ("pc", "Uygulamalar", "Güncellemeleri denetle", "güncellemeleri kontrol et", "updates_check", {}),
    ("pc", "Uygulamalar", "Hepsini güncelle", "hepsini güncelle", "update_all", {"risk": True}),
    ("pc", "Uygulamalar", "Windows güncellemeleri", "windows güncellemelerini kontrol et", "win_updates", {}),
    ("pc", "Uygulamalar", "Ekran kartı sürücüsü", "ekran kartı sürücüm güncel mi", "gpu_driver", {}),
    ("pc", "Uygulamalar", "BIOS sürümü", "bios sürümü ne", "bios_info", {}),
    ("pc", "Performans", "Ofis modu", "ofis moduna geç", "perf_set", {}),
    ("pc", "Performans", "Dengeli mod", "dengeli moda geç", "perf_set", {}),
    ("pc", "Performans", "Turbo mod", "turbo moda geç", "perf_set", {}),
    ("pc", "Performans", "Özel mod", "özel moda geç", "perf_set", {}),
    ("pc", "Performans", "Şu anki mod", "hangi moddayız", "perf_status", {}),
    ("pc", "Güç", "Kilitle", "bilgisayarı kilitle", "lock", {}),
    ("pc", "Güç", "Uyku", "bilgisayarı uyku moduna al", "power", {"risk": True}),
    ("pc", "Güç", "Yeniden başlat", "bilgisayarı yeniden başlat", "power", {"risk": True}),
    ("pc", "Güç", "Kapat", "bilgisayarı kapat", "power", {"risk": True}),
    ("pc", "Güç", "Kapatmayı iptal et", "kapatmayı iptal et", "power_cancel", {}),
    ("pc", "Güç", "Toplantı modu", "toplantı modunu aç", "meeting_mode", {}),
    # Hatırlatmalar
    ("bell", "Kur", "Hatırlatma…", "yarın dokuzda toplantıyı hatırlat", "reminder_set", {"fill": "yarın 9'da … hatırlat"}),
    ("bell", "Kur", "5 dk zamanlayıcı", "beş dakikalık zamanlayıcı kur", "timer_set", {}),
    ("bell", "Kur", "Alarm…", "yarın sabah yedide alarm kur", "alarm_set", {"fill": "yarın 7'de alarm kur"}),
    ("bell", "Liste", "Zamanlayıcılar neler", "zamanlayıcılar neler", "timers_list", {}),
    ("bell", "Liste", "Hepsini iptal et", "tüm zamanlayıcıları iptal et", "timers_cancel", {}),
    # Dosyalar
    ("file", "Bul ve aç", "Dosya bul…", "fatura pdf bul", "file_find", {"fill": " bul"}),
    ("file", "Bul ve aç", "Son indirileni aç", "son indirdiğim dosyayı aç", "file_find", {}),
    ("file", "Bul ve aç", "İndirilenler", "indirilenler klasörünü aç", "folder_open", {}),
    ("file", "Bul ve aç", "Belgeler", "belgeler klasörünü aç", "folder_open", {}),
    ("file", "Bul ve aç", "Kopya dosyalar", "kopya dosyaları bul", "file_dupes", {}),
    ("file", "Belgeler", "Belgeyi özetle", "bu belgeyi özetle", "doc_summarize", {}),
    ("file", "Belgeler", "İki belgede ne değişti", "son iki belgede ne değişti", "doc_compare", {}),
    ("file", "Belgeler", "Belgelerime sor…", "belgelerime göre garanti ne zaman bitiyor", "doc_answer",
     {"fill": "belgelerime göre "}),
    ("file", "Belgeler", "E-posta taslağı…", "müdüre izin için e-posta taslağı hazırla", "email_draft",
     {"fill": " için e-posta taslağı hazırla"}),
    ("file", "Belgeler", "İş paketi…", "son sunumu bul ve pdf kopyasını hazırla", "errand",
     {"fill": "son sunumu bul, taslakla karşılaştır, PDF kopyasını hazırla", "risk": True}),
    ("file", "Yedek", "Klasörü yedekle…", "belgeler klasörünü yedekle", "task_backup", {"fill": " klasörünü yedekle"}),
    ("file", "Yedek", "Yedekler nerede", "yedekler nerede", "backup_list", {}),
    ("file", "Yedek", "Yedeği kontrol et", "yedeği kontrol et", "backup_verify", {}),
    ("file", "Yedek", "Mira'yı yedekle", "yedek al", "backup_make", {}),
    ("file", "Disk", "Diski ne doldurdu", "diski ne doldurdu", "disk_overview", {}),
    ("file", "Disk", "Eski yükleyiciler", "eski yükleyicileri bul", "disk_installers", {}),
    ("file", "Disk", "Temizlik planı", "diski temizleme planı", "disk_plan", {}),
    # Müzik
    ("music", "Çalma", "Durdur", "şarkıyı durdur", "media_pause", {}),
    ("music", "Çalma", "Devam", "müziği devam ettir", "media_resume", {}),
    ("music", "Çalma", "Sonraki", "sonraki şarkı", "media_next", {}),
    ("music", "Çalma", "Önceki", "önceki şarkı", "media_prev", {}),
    ("music", "Çalma", "Ne çalıyor", "ne çalıyor", "media_what", {}),
    ("music", "Seç", "Şarkı aç…", "sezen aksu çal", "music_play", {"fill": " çal"}),
    ("music", "Seç", "Bana göre öner", "bana sakin bir şarkı aç", "music_suggest", {}),
    ("music", "Seç", "Az önceki şarkı", "az önceki şarkıyı aç", "music_previous", {}),
    ("music", "Seç", "YT Music'i aç", "yt music'i aç", "music_app", {}),
    ("music", "Beğeni", "Sevdim", "bu şarkıyı sevdim", "music_like", {}),
    ("music", "Beğeni", "Sevmedim", "bu şarkıyı sevmedim", "music_dislike", {}),
    ("music", "Beğeni", "Bu sanatçıyı çalma", "bu sanatçıyı bir daha çalma", "music_block", {}),
    # Otomasyon
    ("auto", "İşler", "İşler ne durumda", "çalışan işler ne durumda", "jobs_status", {}),
    ("auto", "İşler", "Ağır işleri beklet", "ağır işleri beklet", "tasks_pause", {}),
    ("auto", "İşler", "İşlere devam", "işlere devam et", "tasks_resume", {}),
    ("auto", "İşler", "Hepsini durdur", "tüm işleri durdur", "tasks_stop", {}),
    ("auto", "Rutin ve beceri", "Rutinlerim", "rutinlerimi göster", "routine_list", {}),
    ("auto", "Rutin ve beceri", "Dünkü çalışmama dön", "dünkü çalışmama dön", "workspace_restore", {"risk": True}),
    ("auto", "Rutin ve beceri", "Klasörü izle…", "masaüstünü izle", "watch_add", {"fill": " klasörünü izle"}),
    ("auto", "Rutin ve beceri", "İzlemeler", "klasör izlemeleri neler", "watch_status", {}),
    ("auto", "Rutin ve beceri", "Donarsa sebebini göster", "oyun donarsa sebebini göster", "fault_watch", {}),
    # Durum ve bakım
    ("pulse", "Durum", "İşlemci", "işlemci kullanımı", "cpu", {}),
    ("pulse", "Durum", "Ekran kartı", "ekran kartı ne durumda", "gpu", {}),
    ("pulse", "Durum", "En çok bellek", "en çok bellek kullanan program hangisi", "top_memory", {}),
    ("pulse", "Durum", "Ağ", "ağ durumu", "net_status", {}),
    ("pulse", "Durum", "Sıcaklık", "sıcaklık kaç", "temp", {}),
    ("pulse", "Durum", "Ne zamandır açık", "bilgisayar ne zamandır açık", "uptime", {}),
    ("pulse", "Durum", "Bu bilgisayarda neler çalışıyor", "bu bilgisayarda neler çalışıyor", "hardware_report", {}),
    ("pulse", "Durum", "Mira yük bindiriyor mu", "mira çok yük bindiriyor mu", "selfload", {}),
    ("pulse", "Sorun", "Neden yavaş", "bilgisayar neden yavaş", "diag_slow", {}),
    ("pulse", "Sorun", "Oyun dondu, bak", "oyun dondu bir bak", "freeze_check", {}),
    ("pulse", "Sorun", "Az önce ne oldu", "az önce ne oldu", "what_happened", {}),
    ("pulse", "Sorun", "Hey Mira neden çalışmadı", "neden uyanmadın", "diag_wake", {}),
    ("pulse", "Değişiklikler", "Son değişiklikler", "son değişiklikleri göster", "changes", {}),
    ("pulse", "Değişiklikler", "Sonuncuyu geri al", "son değişikliği geri al", "change_undo", {}),
    ("pulse", "Mira", "Son konuşmamıza bak", "son konuşmamıza bak", "dialog_review", {}),
    ("pulse", "Mira", "Kalibrasyon", "kalibrasyon yap", "mic_calibrate", {"risk": True}),
    ("pulse", "Mira", "Bu bilgisayarın ayarları", "bu bilgisayarın ayarları", "machine_settings", {}),
    ("pulse", "Mira", "Mira'yı kapat", "mira'yı kapat", "quit", {"risk": True}),
    # Hafıza
    ("mem", "Hafıza", "Neler hatırlıyorsun", "hafızanda ne var", "recall", {}),
    ("mem", "Hafıza", "Bir şey öğret…", "şunu hatırla kahveyi şekersiz içerim", "remember", {"fill": "şunu hatırla: "}),
    ("mem", "Hafıza", "Unut…", "kahve bilgisini unut", "forget", {"fill": " bilgisini unut"}),
    # Sohbet: hızlı sorular
    ("chat", "Hızlı", "Saat kaç", "saat kaç", "time", {}),
    ("chat", "Hızlı", "Hava nasıl", "hava nasıl", "weather", {}),
    ("chat", "Hızlı", "İnternette ara…", "internette en iyi laptop ara", "research", {"fill": "internette  ara"}),
]


def catalog() -> list[dict]:
    names = dict(SECTIONS)
    return [{"sec": s, "secName": names[s], "group": g, "label": label, "cmd": cmd,
             "risk": bool(o.get("risk")), "fill": o.get("fill", ""), "hidden": bool(o.get("hidden"))}
            for s, g, label, cmd, _intent, o in CATALOG]


# ---------- canlı bilgi (her okuma ayrı korunur: biri bozulursa panel yine açılır) ----------
def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def _clock(at: float) -> str:
    when = dt.datetime.fromtimestamp(at)
    today = dt.date.today()
    day = "" if when.date() == today else "yarın " if when.date() == today + dt.timedelta(days=1) else \
        f"{when:%d.%m} "
    return f"{day}{when:%H:%M}"


def pc() -> dict:
    from tools import device, volume
    radios = _safe(device._radios, {}) or {}
    return {"volume": _safe(volume.get), "brightness": _safe(device.brightness),
            "wifi": radios.get("WiFi"), "bluetooth": radios.get("Bluetooth")}


def reminders(timers, skills) -> dict:
    names = {"alarm": "Alarm", "timer": "Zamanlayıcı", "task": "Hatırlatma"}
    items = []
    for i in sorted(_safe(timers.pending, []) or [], key=lambda i: i["at"]):
        items.append({"id": i.get("id"), "when": _clock(i["at"]), "label": i.get("label") or names.get(i["kind"], ""),
                      "kind": names.get(i["kind"], ""), "repeat": i.get("repeat", "")})
    skill_items = [{"when": _clock(i["at"]), "label": i.get("label", ""), "kind": "Beceri"}
                   for i in (_safe(skills.timers, []) or []) if i.get("at")]
    return {"items": items, "skills": skill_items}


def _recent_files(limit: int = 6) -> list[dict]:
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    links = sorted(folder.glob("*.lnk"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]
    out, shell = [], None
    for link in links:
        if shell is None:
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
        target = Path(shell.CreateShortCut(str(link)).Targetpath or "")
        if target.suffix and target.is_file():
            out.append({"name": target.name, "path": str(target), "when": _ago(link.stat().st_mtime)})
        if len(out) >= limit:
            break
    return out


def _ago(at: float) -> str:
    days = (dt.date.today() - dt.date.fromtimestamp(at)).days
    return "bugün" if days == 0 else "dün" if days == 1 else f"{days} gün"


def files(skills) -> dict:
    watches = [w.get("folder") or w.get("label") or "" for w in (_safe(skills.watches, []) or [])]
    return {"recent": _safe(_recent_files, []), "watches": [w for w in watches if w]}


def music() -> dict:
    from tools import media
    from tools import music as m
    now = _safe(media.now_playing)
    blocks = _safe(m.blocks, {}) or {}
    return {"now": _now_dict(now), "blocked": [*blocks.get("artists", []), *blocks.get("words", [])][:8]}


def _now_dict(now) -> dict | None:
    if not now:
        return None
    return {"title": now.title, "artist": now.artist, "playing": now.playing,
            "pos": getattr(now, "pos", None), "dur": getattr(now, "dur", None)}


# yazı kutusu üstündeki öneriler: (etiket, komut, beklenen niyet)
SUGGEST = [("Saat kaç?", "saat kaç", "time"), ("Hava nasıl?", "hava nasıl", "weather"),
           ("5 dk zamanlayıcı", "beş dakikalık zamanlayıcı kur", "timer_set"),
           ("Bana şarkı öner", "bana sakin bir şarkı aç", "music_suggest"),
           ("Bilgisayar neden yavaş?", "bilgisayar neden yavaş", "diag_slow")]


class Live:
    """Sağ canlı sütun. nvidia-smi en çok 15 sn'de bir çağrılır."""

    GPU_EVERY = 15.0

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._gpu_at = -1e9
        self._gpu = None
        _safe(lambda: __import__("psutil").cpu_percent(None))

    def __call__(self) -> dict:
        import psutil
        from tools import media, volume
        started = time.perf_counter()
        if self._clock() - self._gpu_at >= self.GPU_EVERY:
            from tools.sysmon import gpu
            g = _safe(gpu)
            self._gpu = {"used": g["vram_used"], "total": g["vram_total"]} if g and g.get("vram_total") else None
            self._gpu_at = self._clock()
        return {"now": _now_dict(_safe(media.now_playing)),
                "cpu": _safe(lambda: psutil.cpu_percent(None)),
                "mem": _safe(lambda: {"pct": psutil.virtual_memory().percent,
                                      "used": round(psutil.virtual_memory().used / 2**30, 1),
                                      "total": round(psutil.virtual_memory().total / 2**30)}),
                "gpu": self._gpu, "volume": _safe(volume.get),
                "ms": round(1000 * (time.perf_counter() - started))}


def automation(tasks, routines_store, skills) -> dict:
    jobs = []
    for j in (_safe(tasks.pending, []) if tasks else []) or []:
        total = j.get("total") or 0
        jobs.append({"label": j.get("label", ""), "status": j.get("status", ""),
                     "pct": int(100 * j.get("done", 0) / total) if total else 0})
    import skills as sk
    routines = [{"name": k, "steps": len(v.get("steps", [])) if isinstance(v, dict) else 0}
                for k, v in (_safe(routines_store.read, {}) or {}).items()]
    skill_rows = [{"name": k, "about": _safe(lambda v=v: sk.describe(v), "")}
                  for k, v in (_safe(skills.read, {}) or {}).items()]
    return {"jobs": jobs, "paused": getattr(tasks, "paused_for", "") if tasks else "",
            "routines": routines, "skills": skill_rows}


def health(changes) -> dict:
    import psutil
    from tools.sysmon import gpu
    g = _safe(gpu)
    d = _safe(lambda: shutil.disk_usage("C:\\"))
    b = _safe(psutil.sensors_battery)
    rows = (_safe(lambda: changes.rows(86400), []) or [])[-5:] if changes else []
    return {"cpu": _safe(lambda: psutil.cpu_percent(interval=0.2)),
            "mem": _safe(lambda: psutil.virtual_memory().percent),
            "gpu": {"used": g["vram_used"], "total": g["vram_total"]} if g and g.get("vram_total") else None,
            "disk": {"free": round(d.free / 2**30), "pct": round(100 * d.used / d.total)} if d else None,
            "battery": {"pct": round(b.percent), "plugged": b.power_plugged} if b else None,
            "changes": [{"when": r.get("t", "")[11:16], "what": r.get("ne", ""), "undo": r.get("geri", "")}
                        for r in reversed(rows)]}


def memory_facts() -> dict:
    from memory import Memory
    snap = Memory().snapshot()
    return {"profile": snap.get("profile", {}), "facts": snap.get("facts", [])}


class Source:
    """Pencerenin panel(section) çağrısı: Mira'nın parçalarına salt okunur bakış."""

    def __init__(self, bot=None, timers=None):
        self.bot, self.timers = bot, timers

    def __call__(self, section: str) -> dict:
        b = self.bot
        started = time.perf_counter()
        if section == "pc":
            out = pc()
        elif section == "bell":
            out = reminders(self.timers, b.skills) if b and self.timers else {"items": [], "skills": []}
        elif section == "file":
            out = files(b.skills) if b else {"recent": [], "watches": []}
        elif section == "music":
            out = music()
        elif section == "auto":
            out = automation(getattr(b, "tasks", None), b.routines, b.skills) if b else {}
        elif section == "pulse":
            out = health(getattr(b, "changes", None))
        elif section == "mem":
            out = memory_facts()
        else:
            out = {}
        out["ms"] = round(1000 * (time.perf_counter() - started))
        return out
