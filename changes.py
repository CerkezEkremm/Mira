"""Değişiklik defteri: Mira'nın bilgisayarda değiştirdiği her şey saatiyle (data/degisiklikler.jsonl).

Yalnız gerçekten yapılmış değişiklikler yazılır: ayar, dosya işlemi, uygulama kurma/güncelleme/kaldırma, açılış
uygulaması, oyun modunda bellek boşaltma. Her satır geri alınıp alınamayacağını ve nasıl alınacağını taşır.
"Son bir saatte neler değiştirdin" → liste; "son değişikliği geri al" → yalnız geri alınabilen son işi geri alır.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from textutil import fold

# komut adı → defter kaydı; geri alma komutu yapılmadan önce temp.revert_command ile okunur
SETTINGS = {"volume_change", "volume_set", "mute", "unmute", "media_volume", "dnd", "night_light",
            "brightness_set", "brightness_change"}
OTHER = {"airplane", "audio_switch", "app_pin", "meeting_mode", "oc_set", "perf_set", "windows_theme"}

_NUM = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "on": 10, "on beş": 15, "yirmi": 20, "otuz": 30,
        "kırk beş": 45, "yarım": 0.5}
_ASK = re.compile(r"\b(ne(ler|yi|leri)? değiştirdin|neyi değiştirdin|değişiklik geçmiş\w*|"
                  r"(yaptığın|son) değişiklikler\w*|bilgisayarda ne(ler)? değişti)\b")
_UNDO = re.compile(r"(son )?değişikliği geri al|(son )?yaptığın değişikliği geri al|son ayarı geri al")


def parse(text: str) -> dict | None:
    """'son bir saatte neler değiştirdin' → {'seconds': 3600, 'label': 'son bir saatte'}; 'son değişikliği geri al' →
    {'undo': True}. Konu değilse None."""
    t = fold(text).strip(" .?!")
    if _UNDO.fullmatch(t):
        return {"undo": True}
    if not _ASK.search(t):
        return None
    if re.search(r"\bbugün", t):
        return {"seconds": _since_midnight(), "label": "bugün"}
    m = re.search(r"son (\d+|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")? ?(dakika|saat|gün)\w*", t)
    if m:
        n = float(m[1]) if m[1] and m[1].isdigit() else _NUM.get(m[1] or "bir", 1)
        unit = {"dakika": 60, "saat": 3600, "gün": 86400}[m[2]]
        span = f"{m[1] or 'bir'} {m[2]}"
        return {"seconds": int(n * unit), "label": f"son {span}{'te' if m[2] == 'saat' else 'da'}"}
    return {"seconds": 86400, "label": "son bir günde"}


def _since_midnight() -> int:
    lt = time.localtime()
    return lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + 1


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def add(self, what: str, undo: str = "", note: str = "") -> None:
        """what: ne yapıldı; undo: geri getirecek Mira komutu (boşsa geri alınamaz); note: geri alma açıklaması."""
        what = what.strip().rstrip(".")
        if not what:
            return
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "at": time.time(), "ne": what, "geri": undo, "not": note}
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def rows(self, seconds: float) -> list[dict]:
        since = time.time() - seconds
        out = []
        with self._lock:
            try:
                lines = self.path.read_text(encoding="utf-8").splitlines()
            except OSError:
                return []
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("at", 0) >= since:
                out.append(r)
        return out

    def report(self, seconds: float, label: str) -> tuple[str, str]:
        """(sesli özet, pencereye yazılacak saatli liste)."""
        rows = self.rows(seconds)
        if not rows:
            return f"{label.capitalize()} bilgisayarda bir şey değiştirmedim.", ""
        detail = "\n".join(f"{r['t'][11:16]} — {r['ne']}." + (f" {_how(r)}" if _how(r) else "") for r in rows)
        last = "; ".join(r["ne"] for r in rows[-3:])
        head = f"{label.capitalize()} {len(rows)} değişiklik yaptım"
        return (f"{head}. Sonuncusu: {rows[-1]['ne']}." if len(rows) == 1 else
                f"{head}. Son {min(3, len(rows))} tanesi: {last}. Tam listeyi pencereye yazdım."), detail

    def last(self, within: float = 86400) -> dict | None:
        rows = [r for r in self.rows(within) if not r.get("geri_alindi")]
        return rows[-1] if rows else None

    def mark_undone(self, row: dict) -> None:
        """Geri alınan satırı işaretle (bir daha geri alınmasın)."""
        with self._lock:
            try:
                lines = self.path.read_text(encoding="utf-8").splitlines()
                out = []
                for line in lines:
                    r = json.loads(line)
                    if r.get("at") == row.get("at") and r.get("ne") == row.get("ne"):
                        r["geri_alindi"] = True
                    out.append(json.dumps(r, ensure_ascii=False))
                self.path.write_text("\n".join(out) + "\n", encoding="utf-8")
            except (OSError, ValueError):
                pass


def _how(r: dict) -> str:
    if r.get("geri_alindi"):
        return "Geri alındı."
    if r.get("geri"):
        return f"Geri alınabilir: \"{r['geri']}\"."
    return r.get("not", "")
