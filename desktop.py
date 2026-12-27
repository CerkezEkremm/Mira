"""Masaüstü: tepsi simgesi, çağrılınca beliren sıvı küre (ui/orb.py) ve uygulama penceresi (ui/window.py).

İş parçacıkları:
  ana            → uygulama penceresi (pywebview GUI döngüsü); pencere yoksa yalnız bekler
  "masaüstü"     → tepsi simgesi + küre, kendi Windows mesaj döngüsüyle (40 kare/sn)
  "ses döngüsü"  → main.run: uyandırma, dinleme, cevap
Ses döngüsü bu sınıfla olaylar (wake/dismiss/stop) ve show/said çağrıları üzerinden konuşur.
Sesli konuşma pencere açıksa pencerenin içinde, değilse masaüstündeki kürede gösterilir.
"""
from __future__ import annotations

import ctypes
import queue
import threading
import time

import pywintypes
import win32api
import win32con
import win32gui

import config
from ui.orb import FloatingOrb

ACTIVE = ("listening", "processing", "speaking")


def physical_pixels(context: int = -4) -> int | None:
    """Bu iş parçacığında konum ve boy gerçek pikselle: pencere kütüphanesi süreç ölçeğini sonradan değiştirse de
    küre ve açılış paneli kaymaz, küçülmez. Önceki ayarı döndürür (geri almak için)."""
    try:
        return ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(context))
    except (AttributeError, OSError):
        return None


class Desktop:
    _TRAY_MESSAGE = win32con.WM_APP + 1
    FPS = 40
    SPLASH_FPS = 60

    def __init__(self):
        self.wake = threading.Event()
        self.dismiss = threading.Event()
        self.stop = threading.Event()
        self.window = None                       # ui.window.AppWindow (varsa)
        self.chat = None                         # llm.Chat: "Yeni sohbet" geçmişi siler
        self.voice_ready: bool | None = None    # None: açılış kontrolleri sürüyor
        self.handle_text = None                  # yazılı mesaj işleyici (ses döngüsü yüklenince)
        self._state = "starting"
        self._session = False                    # çağrılmış bir sesli konuşma sürüyor mu
        self._parked = True                      # çağrı yokken küre görünmez (açılışta da); "Hey Mira" ile belirir
        self._states: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.orb: FloatingOrb | None = None
        self.agent_exit = None                   # ses döngüsü kurar: ajan ekranında Esc
        self.want_splash = False                 # açılışta ui/splash.py gösterilsin mi
        self.splash = None

    # ---------- ses döngüsünden ----------
    def show(self, state: str) -> None:
        """Sesli oturum yalnız çağrılınca (dinlemeye geçince) başlar; açılış selamı küreyi ya da sesli modu açmaz."""
        if state == "listening":
            self._session = True
            self._parked = False
        elif state not in ACTIVE:
            if self._session:                    # çağrı bitti (cevap ya da hiç konuşulmadı): ortada nokta kalmasın
                self._parked = True
            self._session = False
        visual = state if self._session or state not in ACTIVE else "idle"
        self._states.put(visual)
        if self.window:
            if visual in ACTIVE:
                self.window.voice(True)
            elif visual == "idle":
                self.window.voice(False)         # konuşma bitti: yazışmaya dön
            self.window.state(visual)

    def said(self, role: str, text: str, ok: bool = True) -> None:
        """Sesli konuşmanın yazısı pencerede de görünsün."""
        if self.window and text:
            self.window.add(role, text, ok)

    def park(self) -> None:
        """Sesli oturumu bitir ve ana pencereyi tepsiye çek."""
        self.dismiss.set()
        self.wake.clear()
        self._parked = True                      # ekranda soluk nokta da kalmasın; "Hey Mira" ve tepsi çalışır
        resting = "starting" if self.voice_ready is None else "idle" if self.voice_ready else "degraded"
        self.show(resting)
        if self.window:
            self.window.hide()

    def step(self, name: str, ok: bool) -> None:
        if self.splash:
            self.splash.step(name, ok)

    def _splash_done(self) -> None:
        self.splash = None
        self._open_window()

    def level(self, value: float) -> None:
        if self.orb:
            self.orb.level = max(self.orb.level, min(1.0, value))

    # ---------- tıklama ve menü (masaüstü iş parçacığı) ----------
    def _orb_click(self) -> None:
        if self.window and self._state in ACTIVE:
            self._open_window()
            return
        (self.wake if self._state in ("idle", "starting") else self.dismiss).set()

    def _window_in_front(self) -> bool:
        if not self.window or not self.window.visible or not self.window.hwnd:
            return False
        foreground = win32gui.GetForegroundWindow()
        try:
            return bool(foreground and win32gui.GetAncestor(foreground, win32con.GA_ROOTOWNER) == self.window.hwnd)
        except win32gui.error:
            return False

    def _sync_orb(self, orb: FloatingOrb) -> None:
        """Ana pencere öndeyken küre gizli (aynı şey iki yerde görünmesin); pencere küçülünce ya da arka plandayken
        küre durumu gösterir: bekleme soluk ve küçük, dinleme/konuşma canlı. Kullanıcı Mira'yı geri çektiyse
        bekleme küresi de gösterilmez (ekranda iz kalmasın); bir sonraki çağrıda yeniden belirir."""
        orb.state = "hidden" if self._window_in_front() or (self._parked and self._state not in ACTIVE) \
            else self._state

    def _open_window(self) -> None:
        if self.window:
            self.window.show()

    def _menu(self, hwnd) -> None:
        menu = win32gui.CreatePopupMenu()
        try:
            busy = self._state != "idle"
            if self.window:
                win32gui.AppendMenu(menu, win32con.MF_STRING, 4, "Mira'yı aç")
            win32gui.AppendMenu(menu, win32con.MF_STRING | (win32con.MF_GRAYED if busy else 0), 1, "Şimdi dinle")
            win32gui.AppendMenu(menu, win32con.MF_STRING, 2, "Geri çekil")
            win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            win32gui.AppendMenu(menu, win32con.MF_STRING, 3, "Mira'yı kapat")
            x, y = win32gui.GetCursorPos()
            win32gui.SetForegroundWindow(hwnd)
            cmd = win32gui.TrackPopupMenu(menu, win32con.TPM_RETURNCMD | win32con.TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
            win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
            if cmd == 4:
                self._open_window()
            elif cmd:
                (self.wake, self.dismiss, self.stop)[cmd - 1].set()
        finally:
            win32gui.DestroyMenu(menu)

    def _tray_event(self, hwnd, message, wparam, lparam):
        if lparam == win32con.WM_LBUTTONUP:
            self._open_window() if self.window else self._orb_click()
        elif lparam == win32con.WM_RBUTTONUP:
            self._menu(hwnd)
        return 0

    def _create_tray(self):
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "MiraTray"
        wc.lpfnWndProc = {self._TRAY_MESSAGE: self._tray_event}
        hwnd = win32gui.CreateWindow(win32gui.RegisterClass(wc), "Mira", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
        icon = win32gui.LoadImage(None, str(config.resolve("assets/mira-orb.ico")), win32con.IMAGE_ICON, 0, 0,
                                  win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
        self._tray_tip(hwnd, icon, "M.I.R.A.")
        return hwnd, icon

    def _tray_tip(self, hwnd, icon, tip: str) -> None:
        """Windows meşgulken (ağır yük, gezgin yeniden başlamış) simge çağrısı E_FAIL verebilir: arayüz durmasın."""
        flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
        for op in (win32gui.NIM_MODIFY, win32gui.NIM_ADD):
            try:
                win32gui.Shell_NotifyIcon(op, (hwnd, 0, flags, self._TRAY_MESSAGE, icon, tip))
                return
            except pywintypes.error:
                continue

    def _ui_loop(self) -> None:
        tips = {"starting": "Mira açılış kontrollerini yapıyor…", "idle": "Mira — hazır",
                "degraded": "Mira — yazılı sohbet", "error": "Mira başlatılamadı"}
        physical_pixels()
        hwnd, icon = self._create_tray()
        self.orb = FloatingOrb(self._orb_click, self._menu, size=98 if self.window else 120)
        import config
        self.orb.hide_fullscreen = config.load()["ui"].get("fullscreen_orb", "göster") == "gizle"
        if self.want_splash:
            try:
                from ui.splash import Splash
                self.splash = Splash(on_done=self._splash_done)
            except Exception as e:
                print(f"Açılış animasyonu açılamadı: {e}")
                self._open_window()
        next_frame = time.perf_counter()
        try:
            while not self.stop.is_set():
                win32gui.PumpWaitingMessages()
                while True:
                    try:
                        self._state = self._states.get_nowait()
                    except queue.Empty:
                        break
                    if self._state in tips:
                        self._tray_tip(hwnd, icon, tips[self._state])
                if self.splash:
                    try:
                        self.splash.tick()
                    except Exception as e:
                        print(f"Açılış animasyonu durdu: {e}")
                        self._splash_done()
                self._sync_orb(self.orb)
                self.orb.tick()
                next_frame += 1 / (self.SPLASH_FPS if self.splash else self.FPS)
                now = time.perf_counter()
                if next_frame > now:
                    time.sleep(next_frame - now)
                else:
                    next_frame = now                 # geç kalındı: kareler birikip art arda çizilmesin
        finally:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 0))
            except pywintypes.error:
                pass
            win32gui.DestroyWindow(hwnd)
            win32gui.DestroyIcon(icon)
            self.orb.close()

    # ---------- başlat ----------
    def run(self, target, window=None) -> int:
        """target: ses döngüsü (main.run). window: AppWindow ya da None. Çıkış kodunu döndürür."""
        self.window = window
        result: list[int] = []

        def voice_loop():
            try:
                result.append(target())
            except Exception:
                import traceback
                traceback.print_exc()
                result.append(1)
            if result[-1] and not self.stop.is_set():          # açılamadı: küre turuncu, tıklayınca kapanır
                self.show("error")
                self.wake = self.dismiss = self.stop
                self.stop.wait()
            self.stop.set()
            if self.window:
                self.window.quit()

        ui = threading.Thread(target=self._ui_loop, name="masaüstü", daemon=True)
        ui.start()
        voice = threading.Thread(target=voice_loop, name="ses döngüsü", daemon=True)
        if window:
            from ui.window import start
            start(window, voice.start)           # pencere kapanana (quit) kadar bloklar
            self.stop.set()
        else:
            voice.start()
            while voice.is_alive():
                voice.join(0.5)
        t = time.perf_counter()
        voice.join(timeout=5)
        t_voice = time.perf_counter()
        ui.join(timeout=2)
        print(f"[{time.strftime('%H:%M:%S')}] Kapanış: pencere kapandı, ses döngüsü {t_voice - t:.1f} sn, "
              f"masaüstü {time.perf_counter() - t_voice:.1f} sn", flush=True)
        return result[-1] if result else 0
