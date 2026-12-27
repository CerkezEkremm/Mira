"""Mira simgesi: saydam zeminde sıvı küre (uygulamadaki çekirdeğin durağan bir karesi).

  python scripts/make_icon.py   → assets/mira-orb.ico (16–256 px), assets/mira-512.png, -32, -16
Not: Windows simgeleri önbelleğe alır; simge değişince dosya adını değiştirip kısayolu yeni dosyaya bağlamak gerekir.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "assets"
COLORS = ["#A78BFA", "#7F77DD", "#E879F9"]          # koyu temadaki çekirdek renkleri
N = 1024


def orb(t: float = 1.3, alpha: float = .62) -> Image.Image:
    R = N * .36
    img = Image.new("RGBA", (N, N))
    for j, col in enumerate(COLORS):
        pts = []
        for i in range(160):
            a = i / 160 * 2 * math.pi
            r = R * (1 + .1 * math.sin(3 * a + t * 1.3 + j * 2) + .06 * math.sin(5 * a - t * .9 + j))
            pts.append((N / 2 + math.cos(a) * r + R * .12 * math.sin(t * .7 + j * 2),
                        N / 2 + math.sin(a) * r + R * .1 * math.cos(t * .8 + j)))
        layer = Image.new("RGBA", (N, N))
        rgb = tuple(int(col[k:k + 2], 16) for k in (1, 3, 5))
        ImageDraw.Draw(layer).polygon(pts, fill=(*rgb, int(255 * alpha)))
        img = Image.alpha_composite(img, layer)
    # kenar boşluğu eşit olsun: kürenin sınırına göre kare kırp
    l, t_, r, b = img.getbbox()
    side = max(r - l, b - t_) + 48
    cx, cy = (l + r) // 2, (t_ + b) // 2
    return img.crop((cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2)).resize((N, N), Image.LANCZOS)


def main() -> None:
    img = orb()
    for size in (512, 32, 16):
        img.resize((size, size), Image.LANCZOS).save(OUT / f"mira-{size}.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    img.save(OUT / "mira-orb.ico", sizes=[(s, s) for s in sizes])
    print(f"Yazıldı: {OUT / 'mira-orb.ico'} ({', '.join(map(str, sizes))} px) ve PNG'ler")


if __name__ == "__main__":
    main()
