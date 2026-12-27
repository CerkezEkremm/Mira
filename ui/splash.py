"""Açılış: Mira simgesi tıklanan yerden büyüyerek ekran ortasına gelir, altında gerçek açılış adımlarını gösteren
yükleme paneli açılır. Tıklamaları geçiren katmanlı pencere; tick() masaüstü iş parçacığında her karede çağrılır."""
from __future__ import annotations

import ctypes
import math
import time
from ctypes import wintypes

import numpy as np
import win32api
import win32con
import win32gui
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import config
from ui.orb import PALETTE, _BitmapInfo, _Blend, _rgb, light_theme

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

STEPS = [("mikrofon", "Mikrofon"), ("sohbet modeli", "Sohbet modeli"), ("ses tanıma", "Ses tanıma"),
         ("ses sentezi", "Mira'nın sesi")]
BACKGROUND = {"sohbet modeli"}               # beklenmez: panel kapanınca arka planda yüklenmeye devam eder
FLY, FADE_IN, HOLD, FADE_OUT, LIMIT = 0.9, 0.35, 0.8, 0.4, 90.0
W, H, ICON, ICON_FROM, ICON_TOP = 360, 316, 112, 40, 22
PULSE_S, PULSE_FRAMES, SPIN_S, SPIN_FRAMES = 2.1, 32, 0.9, 30


_atom = None
_PER_MONITOR = ctypes.c_void_p(-4)


class _Physical:
    """Bu iş parçacığında gerçek piksel: süreç ölçeği sonradan değişse de konum ve boy doğru kalır."""
    def __enter__(self):
        self.old = user32.SetThreadDpiAwarenessContext(_PER_MONITOR) if hasattr(user32, "SetThreadDpiAwarenessContext") else None

    def __exit__(self, *_):
        if self.old:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(self.old))


def _monitor_scale(hmon) -> float:
    x, y = ctypes.c_uint(96), ctypes.c_uint(96)
    try:
        ctypes.windll.shcore.GetDpiForMonitor(int(hmon), 0, ctypes.byref(x), ctypes.byref(y))
    except (AttributeError, OSError):
        pass
    return x.value / 96


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _font(size: int, bold: bool = False):
    for name in (("segoeuisb.ttf", "segoeui.ttf") if bold else ("segoeui.ttf",)):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class Splash:
    def __init__(self, start: tuple[int, int] | None = None, on_done=lambda: None, clock=time.perf_counter):
        with _Physical():
            self._init(start, on_done, clock)

    def _init(self, start, on_done, clock):
        self.on_done, self._clock = on_done, clock
        start = tuple(start or win32api.GetCursorPos())
        hmon = win32api.MonitorFromPoint(start, 2)
        self.s = _monitor_scale(hmon)
        self.steps: dict[str, tuple[str, float | None]] = {k: ("loading", None) for k, _ in STEPS}
        self._t0 = clock()
        self._finished_at: float | None = None
        self.done = False
        left, top, right, bottom = win32api.GetMonitorInfo(hmon)["Work"]
        self.w, self.h = int(W * self.s), int(H * self.s)
        self.px, self.py = (left + right - self.w) // 2, (top + bottom - self.h) // 2
        self.start = start
        self.target = (self.px + self.w // 2, self.py + int((ICON_TOP + ICON / 2) * self.s))
        self._light = light_theme()
        self._icon = Image.open(config.resolve("ui/mira-512.png")).convert("RGBA")
        self._f_title, self._f_row = _font(int(17 * self.s), True), _font(int(13 * self.s))

        global _atom
        if _atom is None:
            wc = win32gui.WNDCLASS()
            wc.hInstance = win32api.GetModuleHandle(None)
            wc.lpszClassName = "MiraSplash"
            wc.lpfnWndProc = {}
            _atom = win32gui.RegisterClass(wc)
        ex = (win32con.WS_EX_LAYERED | win32con.WS_EX_TOPMOST | win32con.WS_EX_TOOLWINDOW
              | win32con.WS_EX_TRANSPARENT | 0x08000000)
        self.hwnd = win32gui.CreateWindowEx(ex, _atom, "Mira", win32con.WS_POPUP,
                                            0, 0, 1, 1, 0, 0, win32api.GetModuleHandle(None), None)
        self._screen = user32.GetDC(0)
        self._mem = gdi32.CreateCompatibleDC(self._screen)
        self._bmp, self._bits, self._size = None, ctypes.c_void_p(), (0, 0)
        self._shown = False
        self.alpha = 1.0
        self._glow, self._marks, self._card_cache = {}, {}, None

    def step(self, name: str, ok: bool) -> None:
        if name in self.steps and self.steps[name][0] == "loading":
            self.steps[name] = ("ok" if ok else "fail", self._clock() - self._t0)

    def _all_done(self) -> bool:
        return all(state != "loading" for key, (state, _) in self.steps.items() if key not in BACKGROUND)

    def frame(self, now: float | None = None) -> tuple[Image.Image, int, int] | None:
        """(resim, x, y) ya da None (bitti). Kararma resme değil pencereye uygulanır (self.alpha)."""
        t = (now if now is not None else self._clock()) - self._t0
        if self._finished_at is None and t > FLY and (self._all_done() or t > LIMIT):
            self._finished_at = t
        if self._finished_at is not None and t > self._finished_at + HOLD + FADE_OUT:
            return None
        self.alpha = 1.0
        if t < FLY:
            return self._flying(_ease(t / FLY), t)
        if self._finished_at is not None and t > self._finished_at + HOLD:
            self.alpha = max(0.0, 1 - (t - self._finished_at - HOLD) / FADE_OUT)
        return self._panel(min(1.0, (t - FLY) / FADE_IN), t), self.px, self.py

    # ---------- parlayan simge (önbellekli) ----------
    def _glow_icon(self, t: float) -> Image.Image:
        k = int(t * PULSE_FRAMES / PULSE_S) % PULSE_FRAMES
        img = self._glow.get(k)
        if img is None:
            size = int(ICON * self.s)
            pad = size // 4
            img = Image.new("RGBA", (size + 2 * pad, size + 2 * pad))
            glow = Image.new("L", img.size)
            r = size / 2 * (1.08 + .04 * math.sin(k / PULSE_FRAMES * 2 * math.pi))
            c = img.size[0] / 2
            ImageDraw.Draw(glow).ellipse((c - r, c - r, c + r, c + r), fill=110)
            layer = Image.new("RGBA", img.size, (*_rgb(PALETTE["dark"][0]), 0))
            layer.putalpha(glow.filter(ImageFilter.GaussianBlur(pad / 2)))
            img = Image.alpha_composite(img, layer)
            img.alpha_composite(self._icon.resize((size, size), Image.LANCZOS), (pad, pad))
            self._glow[k] = img
        return img

    def _flying(self, p: float, t: float) -> tuple[Image.Image, int, int]:
        full = self._glow_icon(t)
        size = max(8, int(full.size[0] * (ICON_FROM + (ICON - ICON_FROM) * p) / ICON))
        x = self.start[0] + (self.target[0] - self.start[0]) * p
        y = self.start[1] + (self.target[1] - self.start[1]) * p - math.sin(p * math.pi) * 40 * self.s
        img = full.resize((size, size), Image.BILINEAR)
        if p < .25:
            self.alpha = p / .25
        return img, int(x - size / 2), int(y - size / 2)

    # ---------- durum simgeleri: dönen halka, onay, uyarı (4 kat çizilip küçültülür) ----------
    def _mark(self, kind: str, k: int = 0) -> Image.Image:
        key = (kind, k)
        img = self._marks.get(key)
        if img is None:
            n = int(16 * self.s)
            big, q = Image.new("RGBA", (n * 4, n * 4)), n * 4
            d = ImageDraw.Draw(big)
            accent, w = _rgb(PALETTE["dark"][1]), max(4, int(1.8 * self.s * 4))
            box = (w, w, q - w, q - w)
            if kind == "spin":
                d.ellipse(box, outline=(*accent, 55), width=w)
                start = k * 360 / SPIN_FRAMES
                d.arc(box, start, start + 110, fill=(*accent, 255), width=w)
            else:
                col = accent if kind == "ok" else (232, 120, 80)
                d.ellipse((0, 0, q - 1, q - 1), fill=(*col, 50))
                if kind == "ok":
                    d.line([(q * .30, q * .52), (q * .44, q * .66), (q * .71, q * .37)], fill=(*col, 255),
                           width=w, joint="curve")
                else:
                    d.line([(q * .5, q * .28), (q * .5, q * .56)], fill=(*col, 255), width=w)
                    d.ellipse((q * .5 - w * .7, q * .7 - w * .7, q * .5 + w * .7, q * .7 + w * .7), fill=(*col, 255))
            img = big.resize((n, n), Image.LANCZOS)
            self._marks[key] = img
        return img

    # ---------- yükleme paneli: sabit kısım yalnız bir adım değişince yeniden çizilir ----------
    def _card(self) -> tuple[Image.Image, list[tuple[int, int]]]:
        title = "M.I.R.A. hazır" if self._finished_at is not None and self._all_done() else "M.I.R.A. açılıyor"
        key = (title, tuple(self.steps.values()), self._finished_at is not None)
        if self._card_cache and self._card_cache[0] == key:
            return self._card_cache[1], self._card_cache[2]
        s, w, h = self.s, self.w, self.h
        bg, fg, sub = ((250, 250, 253), (30, 28, 45), (110, 106, 130)) if self._light else \
            ((22, 20, 34), (240, 238, 250), (160, 155, 185))
        card = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(card)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(22 * s), fill=(*bg, 238),
                            outline=(*_rgb(PALETTE["dark"][1]), 90), width=max(1, int(s)))
        top = int(ICON_TOP * s)
        y = top + int((ICON + 16) * s)
        tw = d.textlength(title, font=self._f_title)
        d.text(((w - tw) / 2, y), title, font=self._f_title, fill=fg)
        y += int(34 * s)
        x0, x1 = int(40 * s), w - int(40 * s)
        spinners = []
        for key_, label in STEPS:
            state, at = self.steps[key_]
            m = int(16 * s)
            mx, my = x0 - m // 2, y + int(9 * s) - m // 2
            if state == "loading":
                spinners.append((mx, my))
                right = "arka planda" if self._finished_at is not None and key_ in BACKGROUND else "yükleniyor"
            else:
                card.alpha_composite(self._mark(state), (mx, my))
                right = f"{at:.1f} sn".replace(".", ",") if state == "ok" else "çalışmıyor"
            d.text((x0 + int(16 * s), y), label, font=self._f_row, fill=fg)
            rw = d.textlength(right, font=self._f_row)
            d.text((x1 - rw, y), right, font=self._f_row, fill=sub)
            y += int(24 * s)
        done = sum(st != "loading" for st, _ in self.steps.values()) / len(STEPS)
        by = h - int(26 * s)
        d.rounded_rectangle((x0, by, x1, by + int(4 * s)), radius=int(2 * s), fill=(*sub, 60))
        if done:
            bar = Image.new("RGBA", (max(1, int((x1 - x0) * done)), max(1, int(4 * s))))
            grad = np.linspace(0, 1, bar.size[0])[None, :, None]
            a, b = np.array(_rgb(PALETTE["light"][0])), np.array(_rgb(PALETTE["light"][2]))
            rgb = (a + (b - a) * grad).repeat(bar.size[1], 0).astype(np.uint8)
            bar = Image.fromarray(np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)]), "RGBA")
            mask = Image.new("L", bar.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, bar.size[0] - 1, bar.size[1] - 1), radius=int(2 * s), fill=255)
            card.paste(bar, (x0, by), mask)
        self._card_cache = (key, card, spinners)
        return card, spinners

    def _panel(self, appear: float, t: float) -> Image.Image:
        card, spinners = self._card()
        img = card.copy()
        k = int(t * SPIN_FRAMES / SPIN_S) % SPIN_FRAMES
        for xy in spinners:
            img.alpha_composite(self._mark("spin", k), xy)
        if appear < 1:
            img.putalpha(img.getchannel("A").point(lambda v: int(v * appear)))
        icon = self._glow_icon(t)
        top = int(ICON_TOP * self.s)
        img.alpha_composite(icon, ((self.w - icon.size[0]) // 2, top + int(ICON * self.s / 2) - icon.size[1] // 2))
        return img

    def _blit(self, img: Image.Image, x: int, y: int) -> None:
        if img.size != self._size:
            if self._bmp:
                gdi32.DeleteObject(self._bmp)
            bi = _BitmapInfo(ctypes.sizeof(_BitmapInfo), img.size[0], -img.size[1], 1, 32, 0, 0, 0, 0, 0, 0)
            self._bmp = gdi32.CreateDIBSection(self._mem, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0)
            gdi32.SelectObject(self._mem, self._bmp)
            self._size = img.size
        data = img.convert("RGBa").tobytes("raw", "BGRa")
        ctypes.memmove(self._bits, data, len(data))
        alpha = int(255 * getattr(self, "alpha", 1.0))
        user32.UpdateLayeredWindow(self.hwnd, self._screen, ctypes.byref(wintypes.POINT(x, y)),
                                   ctypes.byref(wintypes.SIZE(*img.size)), self._mem,
                                   ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(_Blend(0, 0, alpha, 1)), 2)

    def tick(self) -> None:
        if self.done:
            return
        with _Physical():
            self._tick()

    def _tick(self) -> None:
        f = self.frame()
        if f is None:
            self.done = True
            win32gui.ShowWindow(self.hwnd, win32con.SW_HIDE)
            self.close()
            self.on_done()
            return
        self._blit(*f)
        if not self._shown:
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOWNOACTIVATE)
            self._shown = True

    def close(self) -> None:
        win32gui.DestroyWindow(self.hwnd)
        if self._bmp:
            gdi32.DeleteObject(self._bmp)
        gdi32.DeleteDC(self._mem)
        user32.ReleaseDC(0, self._screen)
