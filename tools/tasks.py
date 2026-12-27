"""Uzun arka plan işleri: klasör yedekleme ve video dönüştürme, sırayla, ilerlemesiyle.

- Kuyruk data/arka_plan_isleri.json'da kalır. Mira ya da bilgisayar yeniden başlarsa biten adımlar (kopyalanmış dosya,
  dönüştürülmüş video) tekrar yapılmaz, kalan yerden sürer.
- "Ağır işleri beklet" ya da oyun modu: işler güvenli noktada (dosya ya da kare arasında) bekler, sonra sürer.
- "Her şeyi durdur": video hemen durur (yarım çıktı silinir), yedekleme o anki dosyayı bitirip durur.
- Kaynak dosyalara dokunulmaz: yedek ayrı klasöre kopyalanır, video yeni bir dosyaya yazılır.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v", ".flv", ".mpg", ".mpeg", ".ts"}
_ACTIVE = ("bekliyor", "çalışıyor")


class Stopped(Exception):
    pass


def backup_root() -> Path:
    from tools.apps import _known_folder
    return _known_folder("Documents") / "Mira Yedekleri" / "Klasörler"


def videos_in(folder: Path, n: int | None) -> list[Path]:
    """Klasördeki videolar, en yeni önce (n: kaç tane; None: hepsi, en çok 20)."""
    try:
        found = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT
                 and not p.stem.endswith(" (Mira)")]
    except OSError:
        return []
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[: n or 20]


def explorer_folder() -> Path | None:
    """Önde (en üstte) açık olan Dosya Gezgini penceresinin klasörü ("bu klasörü yedekle")."""
    try:
        import win32com.client
        import win32gui
        paths = {}
        for w in win32com.client.Dispatch("Shell.Application").Windows():
            try:
                path = w.Document.Folder.Self.Path
                if path and os.path.isdir(path):
                    paths[int(w.HWND)] = Path(path)
            except Exception:
                continue
        if not paths:
            return None
        h = win32gui.GetTopWindow(0)                  # z sırasıyla en üstteki Gezgin penceresi
        while h:
            if h in paths:
                return paths[h]
            h = win32gui.GetWindow(h, 2)              # GW_HWNDNEXT
        return next(iter(paths.values()))
    except Exception:
        return None


class Queue:
    def __init__(self, path: Path, notify: Callable[[str], None], record: Callable[[str, str], None] | None = None):
        self.path = path
        self.notify = notify
        self.record = record or (lambda what, note: None)
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._thread: threading.Thread | None = None
        self.paused_for = ""                              # "" | "oyun" | "kullanıcı"
        self._stop = False
        try:
            self.items: list[dict] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []
        self.items = [j for j in self.items if j["status"] in _ACTIVE or time.time() - j["at"] < 86400]
        for j in self.items:
            if j["status"] == "çalışıyor":
                j["status"], j["resumed"] = "bekliyor", True

    # --- kayıt
    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def pending(self) -> list[dict]:
        return [j for j in self.items if j["status"] in _ACTIVE]

    # --- ekleme
    def add_backup(self, src: Path) -> dict:
        dest = backup_root() / src.name
        return self._add("backup", f"{src.name} klasörünün yedeği", {"src": str(src), "dest": str(dest)})

    def add_convert(self, files: list[Path]) -> dict:
        label = f"{files[0].name} dönüştürme" if len(files) == 1 else f"{len(files)} video dönüştürme"
        return self._add("convert", label, {"files": [str(f) for f in files], "done_files": []})

    def _add(self, kind: str, label: str, args: dict) -> dict:
        with self._lock:
            j = {"id": int(time.time() * 1000) % 10**9, "kind": kind, "label": label, "args": args,
                 "status": "bekliyor", "done": 0, "total": 0, "unit": "", "note": "", "at": time.time(),
                 "started": 0.0}
            self.items.append(j)
            self._stop = False
            self._save()
        self.start()
        return j

    def start(self) -> bool:
        """Bekleyen iş varsa çalıştırıcıyı başlat (açılışta yarıda kalanlar için de)."""
        with self._lock:
            if self._thread and self._thread.is_alive() or not self.pending():
                return False
            self._thread = threading.Thread(target=self._run, daemon=True, name="arka-plan-isleri")
            self._thread.start()
            return True

    # --- denetim
    def pause(self, reason: str = "kullanıcı") -> str:
        with self._lock:
            active = self.pending()
            if not active:
                return "Bekletilecek ağır bir iş yok."
            self.paused_for = reason
            running = next((j for j in active if j["status"] == "çalışıyor"), active[0])
        how = "o anki dosyayı bitirip" if running["kind"] == "backup" else "o anki karede"
        return f"{running['label'].capitalize()} {how} bekliyor; siz söyleyince ya da oyun bitince devam edeceğim."

    def resume(self, reason: str = "") -> str:
        with self._lock:
            if not self.paused_for or reason and self.paused_for != reason:
                return ""
            self.paused_for = ""
            self._wake.notify_all()
            n = len(self.pending())
        return f"Bekleyen {n} işe devam ediyorum." if n else ""

    def stop_all(self) -> str:
        with self._lock:
            active = self.pending()
            if not active:
                return ""
            self._stop = True
            self.paused_for = ""
            self._wake.notify_all()
            parts = []
            for j in active:
                if j["status"] == "çalışıyor":
                    parts.append(f"{j['label']} o anki dosyayı bitirip duracak" if j["kind"] == "backup"
                                 else f"{j['label']} hemen durdu, yarım kalan video silindi; bitenler duruyor")
                else:
                    j["status"], j["note"] = "durduruldu", "Siz durdurdunuz."
            waiting = [j for j in active if j["status"] == "durduruldu"]
            if waiting:
                parts.append(f"sıradaki {len(waiting)} iş iptal edildi")
            self._save()
        return "; ".join(parts)

    def _gate(self) -> None:
        """Güvenli nokta: durdurulduysa çık, bekletildiyse bekle."""
        with self._lock:
            while self.paused_for and not self._stop:
                self._wake.wait(1)
            if self._stop:
                raise Stopped

    # --- durum
    def status(self) -> str:
        with self._lock:
            active = self.pending()
            recent = [j for j in self.items if j["status"] not in _ACTIVE and time.time() - j["at"] < 3600]
        if not active and not recent:
            return ""
        parts = []
        for j in active:
            if j["status"] == "çalışıyor":
                s = f"{j['label']} sürüyor"
                if j["total"]:
                    pct = int(100 * j["done"] / j["total"])
                    s += f", yüzde {pct}"
                    eta = _eta(j)
                    if eta:
                        s += f", tahmini {eta} kaldı"
                if self.paused_for:
                    s += " (bekletiliyor)"
                parts.append(s)
        waiting = [j["label"] for j in active if j["status"] == "bekliyor"]
        if waiting:
            parts.append("sırada: " + ", ".join(waiting))
        parts += [j["note"].rstrip(".") for j in recent[-2:] if j["note"]]
        return ". ".join(p[0].upper() + p[1:] for p in parts) + "."

    # --- çalıştırıcı
    def _run(self) -> None:
        while True:
            with self._lock:
                j = next((x for x in self.items if x["status"] == "bekliyor"), None)
                if j is None:
                    self._stop = False
                    return
                j["status"], j["started"] = "çalışıyor", time.time()
                self._save()
            try:
                self._gate()
                say = (self._backup if j["kind"] == "backup" else self._convert)(j)
                status, note = "bitti", say
            except Stopped:
                status, note = "durduruldu", f"{j['label'].capitalize()} durduruldu."
            except Exception as e:                         # disk dolu, okunamayan video…
                status, note = "olmadı", f"{j['label'].capitalize()} olmadı: {e}"
            with self._lock:
                j.update(status=status, note=note, at=time.time())
                self._save()
                last = not self.pending()
            if status != "durduruldu":
                self.notify(note + (" Bütün işler bitti." if last and status == "bitti" else ""))
                if status == "bitti":
                    self.record(note.split(";")[0], j.get("undo_note", ""))

    def _progress(self, j: dict, done: float, total: float, unit: str, force: bool = False) -> None:
        j["done"], j["total"], j["unit"] = done, total, unit
        now = time.monotonic()
        if force or now - j.get("_saved", 0) > 2:
            j["_saved"] = now
            with self._lock:
                self._save()

    def _backup(self, j: dict) -> str:
        """Klasörü yedek klasörüne aynala: aynı boyut ve tarihteki dosya atlanır (kaldığı yerden sürer)."""
        src, dest = Path(j["args"]["src"]), Path(j["args"]["dest"])
        if not src.is_dir():
            raise ValueError(f"{src} bulunamadı")
        if dest == src or src in dest.parents:
            raise ValueError("yedek klasörü kaynağın içinde olamaz")
        files = [p for p in src.rglob("*") if p.is_file() and not p.is_symlink()]
        total = sum(p.stat().st_size for p in files) or 1
        done = copied = 0
        for p in files:
            self._gate()
            size = p.stat().st_size
            target = dest / p.relative_to(src)
            if not (target.exists() and target.stat().st_size == size
                    and target.stat().st_mtime >= p.stat().st_mtime - 2):
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".mira-kopya")
                shutil.copy2(p, part)
                os.replace(part, target)
                copied += 1
            done += size
            self._progress(j, done, total, "bayt")
        self._progress(j, total, total, "bayt", force=True)
        j["undo_note"] = f"Yedek {dest} klasöründe; kaynak dosyalara dokunulmadı."
        gb = total / 1024**3
        size = f"{gb:.1f} GB".replace(".", ",") if gb >= 0.1 else f"{max(1, total // 1024**2)} MB"
        return (f"{src.name} klasörünün yedeği bitti; {len(files)} dosya, {size}"
                f"{f', {copied} dosya yeni kopyalandı' if copied != len(files) else ''}. Yer: Belgeler, Mira "
                f"Yedekleri, Klasörler.")

    def _convert(self, j: dict) -> str:
        files = [Path(f) for f in j["args"]["files"]]
        done_files = j["args"]["done_files"]
        outs = []
        for k, f in enumerate(files):
            out = f.with_name(f.stem + " (Mira).mp4")
            if str(f) in done_files and out.exists():
                outs.append(out)
                continue                                   # yeniden başlatmadan önce bitmişti
            self._gate()
            convert(f, out, gate=self._gate,
                    progress=lambda x, k=k: self._progress(j, k + x, len(files), "video"))
            done_files.append(str(f))
            outs.append(out)
            self._progress(j, k + 1, len(files), "video", force=True)
        j["undo_note"] = "Asıl videolara dokunulmadı; yeni dosyalar ' (Mira).mp4' adıyla yanlarında."
        return (f"{len(outs)} videonun dönüştürülmesi bitti; yeni dosyalar asıllarının yanında, adlarının "
                f"sonunda (Mira) var.")


def _eta(j: dict) -> str:
    if not j["started"] or not j["done"] or not j["total"]:
        return ""
    spent = time.time() - j["started"]
    left = spent * (j["total"] - j["done"]) / j["done"]
    if spent < 3 or left < 5:
        return ""
    return f"{round(left / 60)} dakika" if left >= 90 else f"{int(left)} saniye"


def _encoder() -> str:
    import av
    return "h264_nvenc" if "h264_nvenc" in av.codecs_available else "libx264"


def convert(src: Path, out: Path, gate: Callable[[], None] = lambda: None,
            progress: Callable[[float], None] = lambda x: None, codec: str | None = None) -> None:
    """Videoyu H.264 + AAC MP4'e çevir (PyAV; ekran kartı varsa NVENC). Önce geçici dosyaya yazar, bitince adlandırır;
    durdurulursa geçici dosya silinir. Kaynağa dokunmaz."""
    import av
    tmp = out.with_name(out.stem + ".mira-yarim.mp4")
    codec = codec or _encoder()
    try:
        with av.open(str(src)) as inp, av.open(str(tmp), "w", format="mp4") as dst:
            vin = inp.streams.video[0] if inp.streams.video else None
            ain = inp.streams.audio[0] if inp.streams.audio else None
            if vin is None:
                raise ValueError(f"{src.name} içinde görüntü yok")
            vin.thread_type = "AUTO"
            try:
                vout = dst.add_stream(codec, rate=vin.average_rate or 30)
            except Exception:
                vout = dst.add_stream("libx264", rate=vin.average_rate or 30)
            vout.width = vin.codec_context.width // 2 * 2
            vout.height = vin.codec_context.height // 2 * 2
            vout.pix_fmt = "yuv420p"
            aout = dst.add_stream("aac", rate=ain.codec_context.sample_rate or 48000) if ain else None
            duration = float(inp.duration / av.time_base) if inp.duration else 0.0
            streams = [s for s in (vin, ain) if s is not None]
            n = 0
            for packet in inp.demux(*streams):
                for frame in packet.decode():
                    if packet.stream is vin:
                        n += 1
                        if n % 30 == 0:
                            gate()
                            if duration and frame.time is not None:
                                progress(min(0.99, frame.time / duration))
                        frame.pict_type = av.video.frame.PictureType.NONE
                        for p in vout.encode(frame):
                            dst.mux(p)
                    elif aout is not None:
                        for p in aout.encode(frame):
                            dst.mux(p)
            for p in vout.encode():
                dst.mux(p)
            if aout is not None:
                for p in aout.encode():
                    dst.mux(p)
        os.replace(tmp, out)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
