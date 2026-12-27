"""Mira'nın arayüz sesleri: tamamen sentez (örnek ses yok, lisans temiz). 44.1 kHz, stereo, 16 bit.

  python scripts/make_sounds.py   → assets/startup.wav, agent_on.wav, agent_off.wav, alarm.wav

startup   : sistem uyanıyor — sessizlikten yumuşak açılan alçak ton, parlayan arpej, hafif alt vuruş, üst ton
agent_on  : güç yükleniyor — derinden yumuşak yükselen sinyal, alt vuruş, veri sinyalleri, metalik kilit
Hışırtı (gürültü) kullanılmaz; her ses sessizlikten yavaşça açılır (FADE_IN).
agent_off : güç iniyor — agent_on'un ters yönlüsü, kısa ve sakin
alarm     : alarm / zamanlayıcı / hatırlatma — yumuşak üç notalı çan, iki kez
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
ROOT = Path(__file__).resolve().parents[1]
FADE_IN = 0.35                                  # sn: ses bir anda başlamasın


def timeline(dur: float) -> np.ndarray:
    return np.arange(int(SR * dur)) / SR


def env(t, start, attack, decay):
    x = t - start
    a = np.sin(0.5 * np.pi * np.clip(x / attack, 0, 1))
    return a * np.exp(-np.clip(x - attack, 0, None) / decay) * (x >= 0)


def pan(mono, p):
    ang = (p + 1) * np.pi / 4
    return np.stack([mono * np.cos(ang), mono * np.sin(ang)], axis=1)


def sweep(t, f0, f1, start, dur):
    """f0 → f1 üstel kayan sinüs (faz birikimli)."""
    x = np.clip((t - start) / dur, 0, 1)
    f = f0 * (f1 / f0) ** x
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


def tone(t, freq, start, gain, decay, p=0.0, harm=((1, 1), (2, .2), (3.01, .06))):
    out = sum(g * np.sin(2 * np.pi * freq * m * t) for m, g in harm) * env(t, start, 0.006, decay)
    return pan(out * gain, p)


def reverb(mix, amount=0.45):
    wet = np.zeros_like(mix)
    for ms, g in ((37, .32), (61, .26), (97, .2), (149, .14), (223, .09), (331, .05)):
        n = int(SR * ms / 1000)
        wet[n:, 0] += mix[:-n, 1] * g
        wet[n:, 1] += mix[:-n, 0] * g
    return mix + amount * wet


def finish(mix, t, fade, peak_db=-3.0):
    dur = t[-1]
    mix *= np.clip((dur - t) / fade, 0, 1)[:, None]
    mix *= (np.sin(0.5 * np.pi * np.clip(t / FADE_IN, 0, 1)) ** 2)[:, None]
    return mix / (np.abs(mix).max() / 10 ** (peak_db / 20))


def startup() -> np.ndarray:
    t = timeline(2.2)
    mix = np.zeros((len(t), 2))
    # alttan yumuşak yükselen ton (iki ses, hafif akortsuz: geniş ve sıcak)
    for det, p in ((0.997, -.5), (1.003, .5)):
        mix += pan(sweep(t, 110 * det, 220 * det, 0.0, 0.9) * env(t, 0.0, 0.85, 0.5) * 0.14, p)
    # parlayan arpej: A4 C#5 E5 A5 (A majör), sağ-sol gezinerek
    for i, (f, p) in enumerate(((440, -.5), (554.37, .5), (659.25, -.3), (880, .3))):
        mix += tone(t, f, 0.55 + i * 0.075, 0.16, 0.5, p)
    # hafif alt vuruş
    mix += pan(sweep(t, 110, 50, 0.86, 0.25) * env(t, 0.86, 0.03, 0.28) * 0.35, 0)
    # kilitlenen üst ton (E6) + hafif titreşim
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t)
    mix += pan(np.sin(2 * np.pi * 1318.5 * np.cumsum(vib) / SR) * env(t, 0.95, 0.05, 0.7) * 0.07, 0)
    return finish(reverb(mix), t, 0.5)


def agent_on() -> np.ndarray:
    t = timeline(2.0)
    mix = np.zeros((len(t), 2))
    # derinden yükselen sinyal (iki ses, hafif akortsuz: geniş)
    rise = np.clip(t / 0.95, 0, 1) ** 2 * (t < 1.0)          # sessizlikten büyüyerek
    for det, p in ((0.995, -.6), (1.005, .6)):
        mix += pan(sweep(t, 60 * det, 320 * det, 0.0, 0.95) * rise * 0.22, p)
    # alt vuruş
    mix += pan(sweep(t, 130, 40, 0.95, 0.35) * env(t, 0.95, 0.02, 0.4) * 0.6, 0)
    # veri sinyalleri: hızlı kısa bip'ler
    for i, f in enumerate((1760, 2093, 1568, 2349, 1976)):
        mix += tone(t, f, 1.0 + i * 0.045, 0.05, 0.05, (-1) ** i * 0.7, ((1, 1),))
    # metalik kilit: iki ton + uyumsuz kısmi sesler
    for f, p in ((587.33, -.2), (880, .2)):
        mix += tone(t, f, 1.25, 0.14, 0.6, p, ((1, 1), (2.76, .25), (5.4, .08)))
    return finish(reverb(mix, 0.5), t, 0.45)


def agent_off() -> np.ndarray:
    t = timeline(1.3)
    mix = np.zeros((len(t), 2))
    fall = env(t, 0.0, 0.03, 0.6)
    for det, p in ((0.995, -.5), (1.005, .5)):
        mix += pan(sweep(t, 300 * det, 45 * det, 0.0, 0.8) * fall * 0.22, p)
    for f, p in ((880, .2), (587.33, -.2)):
        mix += tone(t, f, 0.0, 0.10, 0.35, p, ((1, 1), (2.76, .2)))
    mix += pan(sweep(t, 90, 35, 0.6, 0.3) * env(t, 0.6, 0.01, 0.3) * 0.5, 0)
    return finish(reverb(mix, 0.4), t, 0.4, -5.0)


def alarm() -> np.ndarray:
    """Alarm/hatırlatma: yumuşak üç notalı çan, iki kez (yükselen: A5 C#6 E6)."""
    t = timeline(2.6)
    mix = np.zeros((len(t), 2))
    for rep in (0.0, 1.2):
        for i, (f, p) in enumerate(((880, -.3), (1108.73, 0), (1318.51, .3))):
            mix += tone(t, f, rep + i * 0.16, 0.22, 0.55, p, ((1, 1), (2, .15), (3.01, .05)))
    return finish(reverb(mix, 0.4), t, 0.4, -4.0)


def write(name: str, mix: np.ndarray) -> None:
    out = ROOT / "assets" / f"{name}.wav"
    out.parent.mkdir(exist_ok=True)
    pcm = (np.clip(mix, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"Yazıldı: {out} ({len(mix) / SR:.1f} sn)")


if __name__ == "__main__":
    write("startup", startup())
    write("agent_on", agent_on())
    write("agent_off", agent_off())
    write("alarm", alarm())
