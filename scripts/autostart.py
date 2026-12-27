"""Mira'yı Windows açılışına ekle / çıkar: Başlangıç klasörüne "Mira.lnk" (pythonw main.py --autostart).

Kullanım:  python scripts/autostart.py ekle | kaldir | durum
--autostart: açılış sesi ve sesli selam yok, pencere gizli; Mira tepside sessizce uyandırılmayı bekler.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/Mira.lnk"


def add() -> None:
    import win32com.client

    s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(LINK))
    s.TargetPath = str(ROOT / ".venv/Scripts/pythonw.exe")
    s.Arguments = "main.py --autostart"
    s.WorkingDirectory = str(ROOT)
    s.IconLocation = str(ROOT / "assets/mira-orb.ico") + ",0"
    s.Description = "Mira sesli asistan (sessiz başlangıç)"
    s.Save()
    print(f"Eklendi: {LINK}")


def remove() -> None:
    if LINK.exists():
        LINK.unlink()
        print("Kaldırıldı.")
    else:
        print("Zaten yok.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if cmd == "ekle":
        add()
    elif cmd == "kaldir":
        remove()
    else:
        print("Açılışta başlıyor." if LINK.exists() else "Açılışta başlamıyor.")
