"""Mira uygulama penceresi (pywebview + Edge WebView2): ui/app.html'i kenarsız, yuvarlak köşeli pencerede açar.

Python → sayfa: window.mira.* (add, stream, done, state, voice, history)
Sayfa → Python: Api metotları (send, listen, voice, new_chat, ...)
Kapat düğmesi pencereyi gizler; Mira tepside çalışmaya devam eder.
"""
from __future__ import annotations

import ctypes
import json
import threading
from typing import Callable

import config


class Api:
    """Sayfadaki düğmelerin çağırdığı metotlar (pywebview js_api). Uzun işler arka planda çalışır."""

    def __init__(self, win: "AppWindow"):
        self._w = win

    def send(self, text: str) -> None:
        threading.Thread(target=self._w.on_text, args=(text,), daemon=True, name="yazılı mesaj").start()

    def listen(self) -> None:
        self._w.on_listen()

    def mic(self, off: bool) -> bool:            # mesaj kutusundaki mikrofon düğmesi
        return bool(self._w.on_mic(bool(off)))

    def prefs_get(self) -> dict:                 # Ayarlar → Genel
        s = config.load()
        prefs = {f"{sec}.{key}": s[sec][key] for sec, key in config.EDITABLE if sec != "tts"}
        prefs["tts.selection"] = config.voice_choice(s["tts"])
        prefs["voice_options"] = list(config.VOICE_OPTIONS.items())
        prefs["voice_status"] = self._w.voice_status
        return prefs

    def voice_preview(self, choice: str) -> str:
        return self._w.on_voice_preview(choice)

    def prefs_save(self, values: dict) -> str:
        try:
            choice = values.pop("tts.selection", None)
            if choice is not None:
                values.update(config.voice_values(choice))
            changed = config.save_values(values)
        except (ValueError, OSError) as e:
            return f"Kaydedilemedi: {e}"
        return ("Kaydedildi. Değişiklikler Mira yeniden açılınca geçerli olur." if changed else "Değişiklik yok.")

    def upcoming(self) -> list:                  # yaklaşan alarm / hatırlatma / zamanlayıcılar
        try:
            return self._w.upcoming_source()
        except Exception:
            return []

    # ---------- bölümler (ui/panels.js) ----------
    def catalog(self) -> list:
        from ui import panels
        return panels.catalog()

    def panel(self, section: str) -> dict:
        try:
            out = self._w.panel_source(section)
        except Exception as e:                   # panel açık kalsın, hata yazılsın
            return {"error": str(e)}
        if section == "file":
            self._w.recent = [f["path"] for f in out.get("recent", [])]
        return out

    def live(self) -> dict:
        if not self._w.visible:
            return {}
        try:
            return self._w.live_source()
        except Exception as e:
            return {"error": str(e)}

    def suggestions(self) -> list:
        from ui import panels
        return [{"label": label, "cmd": cmd} for label, cmd, _intent in panels.SUGGEST]

    def timer_remove(self, item_id: int) -> bool:
        return bool(self._w.timer_remove(int(item_id)))

    def open_recent(self, index: int) -> None:   # yalnız panelde gösterilen son dosyalardan biri açılır
        import os
        paths = self._w.recent
        if 0 <= int(index) < len(paths):
            os.startfile(paths[int(index)])

    def voice(self, on: bool) -> None:
        if not on:
            self._w.on_dismiss()

    def new_chat(self) -> None:
        self._w.on_new_chat()

    def agent_exit(self) -> None:                # ajan ekranında Esc
        threading.Thread(target=self._w.on_agent_exit, daemon=True, name="ajan çıkış").start()

    def open_chat(self, _id) -> None:            # sohbet geçmişi henüz kaydedilmiyor
        pass


    # ---------- Ayarlar → Hafıza ----------
    def memory_get(self) -> dict:
        from memory import Memory
        return Memory().snapshot()

    def memory_save(self, profile: dict) -> dict:
        from memory import Memory
        m = Memory()
        m.set_profile(profile)
        return m.snapshot()

    def memory_add(self, fact: str) -> dict:
        from memory import Memory
        m = Memory()
        m.add(fact)
        return m.snapshot()

    def memory_remove(self, fact: str) -> dict:
        from memory import Memory
        m = Memory()
        m.remove(fact)
        return m.snapshot()

    def learn(self, items: list) -> str:
        """Sohbeti data/ogrenme.jsonl'e ekle; Claude sonraki geliştirme oturumunda okuyup Mira'yı iyileştirir."""
        import time
        path = config.resolve("data/ogrenme.jsonl")
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"zaman": time.strftime("%Y-%m-%d %H:%M"), "sohbet": items}, ensure_ascii=False) + "\n")
        return "Öğrenme notu kaydedildi. Claude bir sonraki oturumda inceleyecek."

    def minimize(self) -> None:
        self._w.win.minimize()

    def toggle_maximize(self) -> None:
        self._w.toggle_maximize()

    def hide(self) -> None:
        self._w.hide()


class AppWindow:
    def __init__(self, on_text: Callable[[str], None], on_listen: Callable[[], None],
                 on_dismiss: Callable[[], None], on_new_chat: Callable[[], None],
                 on_agent_exit: Callable[[], None] = lambda: None, hidden: bool = False):
        import webview
        self.on_text, self.on_listen, self.on_dismiss, self.on_new_chat = on_text, on_listen, on_dismiss, on_new_chat
        self.on_agent_exit = on_agent_exit
        self.voice_status = "Ses yükleniyor."
        self.on_voice_preview: Callable[[str], str] = lambda _: "Ses yükleniyor."
        self.upcoming_source: Callable[[], list] = lambda: []
        self.panel_source: Callable[[str], dict] = lambda _section: {}
        self.live_source: Callable[[], dict] = lambda: {}
        self.timer_remove: Callable[[int], bool] = lambda _id: False
        self.on_mic: Callable[[bool], bool] = lambda _off: False
        self.recent: list[str] = []
        self._mic_at = 0.0
        self._fullscreen = False
        self.visible = not hidden
        self._maximized = False
        self._quitting = False
        self._pending: list[str] = []            # sayfa hazır olmadan gelen çağrılar
        self._ready = False
        self._placed = not hidden                # gizli başlayan pencere ilk gösterilişte ortalanır
        self.hwnd = None
        self.win = webview.create_window(
            "M.I.R.A.", str(config.resolve("ui/app.html")), js_api=Api(self), width=1120, height=760,
            min_size=(760, 540), frameless=True, easy_drag=False, background_color="#F6F5FB", hidden=hidden)
        ev = self.win.events
        ev.loaded += self._loaded
        ev.shown += self._round_corners
        ev.shown += self._set_icon
        ev.closing += self._closing
        ev.minimized += lambda: setattr(self, "visible", False)
        ev.restored += lambda: setattr(self, "visible", True)

    # ---------- pencere ----------
    def _loaded(self) -> None:
        self._ready = True
        for code in self._pending:
            self.win.evaluate_js(code)
        self._pending.clear()

    def _round_corners(self) -> None:
        """Windows 11: kenarsız pencereye de yuvarlak köşe (DWMWA_WINDOW_CORNER_PREFERENCE = ROUND)."""
        try:
            hwnd = int(self.win.native.Handle.ToInt64())
            self.hwnd = hwnd
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def _set_icon(self) -> None:
        """Başlık ve görev çubuğunda Python yerine Mira küresi (WM_SETICON, büyük + küçük)."""
        try:
            import win32con
            import win32gui

            hwnd = int(self.win.native.Handle.ToInt64())
            path = str(config.resolve("assets/mira-orb.ico"))
            for kind, size in ((win32con.ICON_BIG, 256), (win32con.ICON_SMALL, 32)):
                icon = win32gui.LoadImage(None, path, win32con.IMAGE_ICON, size, size, win32con.LR_LOADFROMFILE)
                win32gui.SendMessage(hwnd, win32con.WM_SETICON, kind, icon)
        except Exception:
            pass

    def _closing(self):
        if self._quitting:
            return True
        self.hide()                              # kapatma = tepsiye çekil
        return False

    def hide(self) -> None:
        self.visible = False
        self.win.hide()

    def show(self) -> None:
        if not self._placed:
            self._placed = True
            self._center()
        self.visible = True
        self.win.show()
        self.win.restore()

    def _center(self) -> None:
        """Fare hangi ekrandaysa onun çalışma alanının ortasına (gerçek piksel)."""
        try:
            import win32api
            import win32con
            import win32gui
            from desktop import physical_pixels
            old = physical_pixels()
            hwnd = int(self.win.native.Handle.ToInt64())
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            w, h = right - left, bottom - top
            wl, wt, wr, wb = win32api.GetMonitorInfo(win32api.MonitorFromPoint(win32api.GetCursorPos(), 2))["Work"]
            win32gui.SetWindowPos(hwnd, 0, wl + max(0, (wr - wl - w) // 2), wt + max(0, (wb - wt - h) // 2), 0, 0,
                                  win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
            if old:
                physical_pixels(old)
        except Exception:
            pass

    def toggle_maximize(self) -> None:
        self._maximized = not self._maximized
        (self.win.maximize if self._maximized else self.win.restore)()

    def quit(self) -> None:
        self._quitting = True
        self.win.destroy()

    # ---------- sayfaya ----------
    def js(self, code: str) -> None:
        if not self._ready:
            self._pending.append(code)
            return
        try:
            self.win.evaluate_js(code)
        except Exception:                        # pencere kapanırken
            pass

    def add(self, role: str, text: str, ok: bool = True) -> None:
        self.js(f"mira.add({json.dumps(role)}, {json.dumps(text)}, {json.dumps(ok)})")

    def stream(self, sentence: str) -> None:
        self.js(f"mira.stream({json.dumps(sentence)})")

    def done(self, ok: bool = True) -> None:
        self.js(f"mira.done({json.dumps(ok)})")

    def state(self, s: str) -> None:
        self.js(f"mira.state({json.dumps(s)})")

    def voice(self, on: bool) -> None:
        self.js(f"mira.voice({json.dumps(on)})")

    def mic_off(self, off: bool) -> None:
        self.js(f"mira.micOff({json.dumps(off)})")

    def ask(self, options: list[str]) -> None:
        """Bekleyen onay: son Mira mesajının altına düğmeler (ör. Evet / Hayır)."""
        self.js(f"mira.ask({json.dumps(options, ensure_ascii=False)})")

    def chips(self, items: list[dict]) -> None:
        """Yapılanlar ve geri alma: [{"text": ...}, {"text": ..., "undo": komut}]"""
        if items:
            self.js(f"mira.chips({json.dumps(items, ensure_ascii=False)})")

    def meta(self, ms: float) -> None:
        import time
        self.js(f"mira.meta && mira.meta({json.dumps(time.strftime('%H:%M'))}, {round(ms)})")

    def mic(self, level: float) -> None:
        """Dinlerken mikrofon seviyesi (0–1); saniyede en çok 20 kez."""
        import time
        now = time.monotonic()
        if self.visible and now - self._mic_at >= 0.05:
            self._mic_at = now
            self.js(f"mira.mic && mira.mic({level:.3f})")

    def set_voice_status(self, text: str) -> None:
        self.voice_status = text
        self.js(f"miraSettings.voiceStatus({json.dumps(text)})")

    def welcome(self, text: str) -> None:
        self.js(f"mira.welcome({json.dumps(text)})")

    def voice_welcome(self, text: str) -> None:
        self.js(f"mira.voiceWelcome({json.dumps(text)})")

    def agent(self, on: bool) -> None:
        """Ajan modu: tam ekran parçacık arayüzü."""
        if on:
            self.show()
        if on != self._fullscreen:
            self._fullscreen = on
            self.win.toggle_fullscreen()
        self.js(f"mira.agent({json.dumps(on)})")

    def agent_stats(self, snap: dict) -> None:
        self.js(f"mira.agentStats({json.dumps(snap, ensure_ascii=False)})")


def start(window: AppWindow, on_started: Callable[[], None]) -> None:
    """GUI döngüsü (ana iş parçacığında, pencere yok edilene kadar bloklar)."""
    import shutil
    import webview
    storage = config.resolve("data/webview")
    # sunucu Last-Modified veriyor, WebView2 eski app.html/css'i günlerce önbellekten okuyordu: arayüz değişikliği görünmüyordu
    shutil.rmtree(storage / "EBWebView" / "Default" / "Cache", ignore_errors=True)
    webview.start(on_started, gui="edgechromium", debug=False, private_mode=False, storage_path=str(storage))
