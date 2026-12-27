"""Arka plan işleri (güncellemeler): ne yapıyor, ne bekliyor, ne değişti, nasıl durur. data/bakim_isleri.json'da
kalır; Mira yarıda kapanırsa açılışta "yarıda kaldı" diye işaretlenir, baştan kurulmaz."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class Jobs:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        try:
            self.items: list[dict] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []
        for j in self.items:                              # önceki oturumda yarıda kalanlar
            if j["status"] in ("bekliyor", "kuruluyor"):
                j["status"], j["note"] = "yarıda kaldı", "Mira kapandığında bitmemişti; sürümü yeniden kontrol edin."
        self.items = [j for j in self.items if time.time() - j["at"] < 7 * 86400]
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, pid: str, name: str, old: str, new: str) -> None:
        with self._lock:
            self.items = [j for j in self.items if j["id"] != pid or j["status"] in ("bitti", "olmadı")]
            self.items.append({"id": pid, "name": name, "from": old, "to": new, "status": "bekliyor",
                               "note": "", "at": time.time()})
            self._save()

    def set(self, pid: str, status: str, note: str = "") -> None:
        with self._lock:
            for j in self.items:
                if j["id"] == pid and j["status"] not in ("bitti", "olmadı"):
                    j.update(status=status, note=note, at=time.time())
            self._save()

    def say(self) -> str:
        with self._lock:
            recent = [j for j in self.items if time.time() - j["at"] < 86400]
        if not recent:
            return "Arka planda süren ya da bugün biten bir iş yok."
        running = [j for j in recent if j["status"] == "kuruluyor"]
        waiting = [j for j in recent if j["status"] == "bekliyor"]
        parts = []
        if running:
            parts.append(f"{running[0]['name']} kuruluyor; yönetici onayı bekliyor olabilir, kurulum bitmeden "
                         f"durdurmak güvenli değil")
        if waiting:
            parts.append(f"sırada {len(waiting)} uygulama var: " + ", ".join(j["name"] for j in waiting[:3]))
        done = [j for j in recent if j["status"] in ("bitti", "olmadı", "yarıda kaldı")]
        parts += [j["note"].rstrip(".") or f"{j['name']} {j['status']}" for j in done[-3:]]
        return ". ".join(p[0].upper() + p[1:] for p in parts) + "."
