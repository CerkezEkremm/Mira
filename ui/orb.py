"""Masaüstünde yüzen sıvı küre: kenarsız, saydam, her zaman üstte (Windows katmanlı pencere).

Çizim PIL ile 3x örneklenip küçültülür (yumuşak kenar), UpdateLayeredWindow ile piksel başına saydamlıkla basılır.
Pencere mesajları, aynı iş parçacığındaki tk döngüsünce işlenir; tick() her karede çağrılır.
"""
from __future__ import annotations

import ctypes
import math
import time
import winreg
from ctypes import wintypes

import numpy as np
import win32api
import win32con
import win32gui
from PIL import Image, ImageDraw, ImageFilter

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

PALETTE = {  # app.html ile aynı renkler
    "dark": ["#A78BFA", "#7F77DD", "#E879F9"],
    "light": ["#7F77DD", "#85B7EB", "#ED93B1"],
    "error": ["#F0997B", "#D85A30", "#FAC775"],
}
# durum → (boy, akış hızı, dalgalanma, saydamlık). Beklerken küçük ve soluk görünür (tıklanınca dinler);
# ana pencere öndeyken ya da açılırken gizli ("hidden"); çağrılınca büyüyerek canlanır
MOTION = {
    "starting": (.3, .6, .6, 0), "hidden": (.3, .6, .6, 0), "idle": (.42, .35, .4, .55), "degraded": (.42, .35, .4, .4),
    "listening": (1, 1, 1, 1),
    "processing": (.92, 2.6, .6, 1), "speaking": (1, 1.2, 1.6, 1), "error": (.7, .4, .4, 1),
}
SS = 3                                                    # süper örnekleme
IDLE_STATES, IDLE_FPS = ("idle", "degraded"), 8           # bekleme: çizim 2,8 ms; 40 kare/sn bir çekirdeğin %11'i


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_byte)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("comp", wintypes.DWORD), ("img", wintypes.DWORD), ("xppm", wintypes.LONG),
                ("yppm", wintypes.LONG), ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]


def light_theme() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 1
    except OSError:
        return False


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


class FloatingOrb:
    def __init__(self, on_click, on_menu, size: int = 120):
        self.on_click, self.on_menu = on_click, on_menu
        scale = user32.GetDpiForSystem() / 96 if hasattr(user32, "GetDpiForSystem") else 1
        self.size = int(size * scale)
        self.state, self.level = "starting", 0.0
        self._m = list(MOTION["starting"])
        self._t0 = self._last = time.perf_counter()
        self._drawn = 0.0
        self._flow = 0.0
        self._drag = None                                  # (fare_x, fare_y, pencere_x, pencere_y, taşındı_mı)
        self._light, self._theme_check = light_theme(), 0.0
        self.hide_fullscreen = False                       # ayar: tam ekran uygulama öndeyken küreyi gösterme
        self._full, self._full_check = False, 0.0

        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "MiraOrb"
        wc.hCursor = win32gui.LoadCursor(0, win32con.IDC_HAND)
        wc.lpfnWndProc = {win32con.WM_LBUTTONDOWN: self._down, win32con.WM_MOUSEMOVE: self._move,
                          win32con.WM_LBUTTONUP: self._up, win32con.WM_RBUTTONUP: self._right}
        atom = win32gui.RegisterClass(wc)
        ex = win32con.WS_EX_LAYERED | win32con.WS_EX_TOPMOST | win32con.WS_EX_TOOLWINDOW | 0x08000000  # NOACTIVATE
        left, top, right, bottom = win32api.GetMonitorInfo(
            win32api.MonitorFromPoint((0, 0)))["Work"]
        self.x, self.y = right - self.size - 24, bottom - self.size - 24
        self.hwnd = win32gui.CreateWindowEx(ex, atom, "Mira", win32con.WS_POPUP, self.x, self.y,
                                            self.size, self.size, 0, 0, wc.hInstance, None)
        self._init_surface()
        self._visible = False

    # ---------- çizim ----------
    def _init_surface(self) -> None:
        self._screen = user32.GetDC(0)
        self._mem = gdi32.CreateCompatibleDC(self._screen)
        bi = _BitmapInfo(ctypes.sizeof(_BitmapInfo), self.size, -self.size, 1, 32, 0, 0, 0, 0, 0, 0)
        self._bits = ctypes.c_void_p()
        self._bmp = gdi32.CreateDIBSection(self._mem, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0)
        gdi32.SelectObject(self._mem, self._bmp)

    def _render(self, t: float) -> Image.Image:
        n = self.size * SS
        size, flow, wob, alpha = self._m
        colors = PALETTE["error" if self.state == "error" else "light" if self._light else "dark"]
        br = size * (1 + .04 * math.sin(t * 2.6) + .08 * self.level)
        R = n * .30 * br
        wob *= 1 + 2.5 * self.level
        img = Image.new("RGBA", (n, n))
        shape = Image.new("L", (n, n))
        sd = ImageDraw.Draw(shape)
        for j, col in enumerate(colors):
            pts = []
            for i in range(72):
                a = i / 72 * 2 * math.pi
                r = R * (1 + .1 * wob * math.sin(3 * a + self._flow * 1.3 + j * 2) + .06 * wob * math.sin(5 * a - t * .9 + j))
                pts.append((n / 2 + math.cos(a) * r + n * .035 * br * math.sin(t * .7 + j * 2),
                            n / 2 + math.sin(a) * r + n * .03 * br * math.cos(t * .8 + j)))
            layer = Image.new("RGBA", (n, n))
            ImageDraw.Draw(layer).polygon(pts, fill=(*_rgb(col), int(255 * .55 * alpha)))
            img = Image.alpha_composite(img, layer)
            sd.polygon(pts, fill=255)
        # her duvar kağıdında seçilsin diye yumuşak hale
        glow = Image.new("RGBA", (n, n), (*_rgb(colors[0]), 0))
        glow.putalpha(shape.filter(ImageFilter.GaussianBlur(n * .05)).point(lambda v: int(v * .35 * alpha)))
        return Image.alpha_composite(glow, img).resize((self.size, self.size), Image.LANCZOS)

    def _blit(self, img: Image.Image) -> None:
        a = np.asarray(img, dtype=np.uint16)
        pm = (a[..., :3] * a[..., 3:4] // 255).astype(np.uint8)            # önceden çarpılmış alfa
        bgra = np.dstack([pm[..., 2], pm[..., 1], pm[..., 0], a[..., 3].astype(np.uint8)])
        ctypes.memmove(self._bits, np.ascontiguousarray(bgra).ctypes.data, bgra.nbytes)
        blend = _Blend(0, 0, 255, 1)                                          # AC_SRC_OVER, AC_SRC_ALPHA
        user32.UpdateLayeredWindow(self.hwnd, self._screen, ctypes.byref(wintypes.POINT(self.x, self.y)),
                                   ctypes.byref(wintypes.SIZE(self.size, self.size)), self._mem,
                                   ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2)

    def tick(self) -> None:
        now = time.perf_counter()
        dt, t = min(.05, now - self._last), now - self._t0
        self._last = now
        target = MOTION.get(self.state, MOTION["idle"])
        for i in range(4):
            self._m[i] += (target[i] - self._m[i]) * min(1.0, dt * 5)
        self._flow += dt * self._m[1]
        self.level *= math.exp(-8 * dt)
        if self.hide_fullscreen and now - self._full_check > 1:               # oyun / film tam ekranda mı
            self._full, self._full_check = self._other_fullscreen(), now
        if (self._m[3] < .01 and target[3] == 0) or (self.hide_fullscreen and self._full):   # söndü: gizle
            if self._visible:
                win32gui.ShowWindow(self.hwnd, win32con.SW_HIDE)
                self._visible = False
            return
        if not self._visible:
            self._blit(self._render(t))
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOWNOACTIVATE)
            self._visible = True
        if now - self._theme_check > 2:                                       # tema değişirse renk de değişsin
            self._light, self._theme_check = light_theme(), now
        settled = abs(self._m[0] - target[0]) < .01 and self.level < .01
        if self.state in IDLE_STATES and settled and now - self._drawn < 1 / IDLE_FPS:
            return                                                            # beklerken saniyede 8 kare yeter
        self._drawn = now
        self._blit(self._render(t))

    def _other_fullscreen(self) -> bool:
        """Öndeki pencere başka bir uygulamanın tam ekran penceresi mi (Mira'nın kendi pencereleri sayılmaz)."""
        import os
        from tools.gamewatch import _foreground, _fullscreen
        hwnd, pid = _foreground()
        return pid != os.getpid() and _fullscreen(hwnd) and win32gui.GetClassName(hwnd) not in ("Progman", "WorkerW")

    # ---------- fare: tıkla = dinle, sürükle = taşı, sağ tık = menü ----------
    def _down(self, hwnd, msg, wp, lp):
        cx, cy = win32api.GetCursorPos()
        self._drag = [cx, cy, self.x, self.y, False]
        win32gui.SetCapture(hwnd)
        return 0

    def _move(self, hwnd, msg, wp, lp):
        if self._drag:
            cx, cy = win32api.GetCursorPos()
            dx, dy = cx - self._drag[0], cy - self._drag[1]
            if self._drag[4] or abs(dx) + abs(dy) > 4:
                self._drag[4] = True
                self.x, self.y = self._drag[2] + dx, self._drag[3] + dy
        return 0

    def _up(self, hwnd, msg, wp, lp):
        win32gui.ReleaseCapture()
        moved = self._drag and self._drag[4]
        self._drag = None
        if not moved:
            self.on_click()
        return 0

    def _right(self, hwnd, msg, wp, lp):
        self.on_menu(hwnd)
        return 0

    def close(self) -> None:
        win32gui.DestroyWindow(self.hwnd)
        gdi32.DeleteObject(self._bmp)
        gdi32.DeleteDC(self._mem)
        user32.ReleaseDC(0, self._screen)
