"""Oyuna geçiş: yük bindiren her şeyi kapat (açık uygulamalar + Ollama + en son Mira'nın kendisi).

Önce plan çıkarılır ve kullanıcıya söylenir; onaydan sonra yalnız o anki listede olanlar kapatılır.
Oyun başlatıcıları, sürücü/donanım panelleri ve Windows'un kendi pencereleri kapsam dışıdır.
Uygulamalar kibarca kapatılır (WM_CLOSE): kaydedilmemiş belge varsa uygulama kendisi sorar.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from tools import Result

# oyunu açmak için gerekenler ve donanım panelleri: dokunulmaz (süreç adı, küçük harf, .exe'siz)
KEEP = {
    "steam", "steamwebhelper", "epicgameslauncher", "eadesktop", "eabackgroundservice", "riotclientservices",
    "riotclientux", "riotclientcrashhandler", "battle.net", "xboxpcapp", "gamingservices", "upc", "ubisoftconnect",
    "galaxyclient", "nvidia app", "nvidia overlay", "nvcplui", "radeonsoftware", "explorer", "applicationframehost",
    "systemsettings", "textinputhost", "searchhost", "startmenuexperiencehost", "shellexperiencehost",
    "game garaj kontrol merkezi", "controlcenter", "taskmgr",
}
OLLAMA = ("ollama app", "ollama")                         # önce tepsi uygulaması (sunucuyu yeniden başlatmasın)


@dataclass
class Plan:
    windows: list[tuple[int, int, str]] = field(default_factory=list)    # (hwnd, pid, başlık)
    apps: list[str] = field(default_factory=list)                         # okunur adlar, tekrarsız
    ollama: list[int] = field(default_factory=list)                       # süreç kimlikleri

    def say(self) -> str:
        parts = []
        if self.apps:
            shown = ", ".join(self.apps[:6]) + (f" ve {len(self.apps) - 6} uygulama daha" if len(self.apps) > 6 else "")
            parts.append(shown)
        if self.ollama:
            parts.append("Ollama")
        parts.append("en son kendimi")
        return "Oyun için şunları kapatacağım: " + ", ".join(parts[:-1]) + (" ve " if len(parts) > 1 else "") + \
            parts[-1] + ". Kaydedilmemiş işin varsa önce kaydet. Onaylıyor musun?"


def _name(pid: int) -> str:
    import psutil
    try:
        return psutil.Process(pid).name().removesuffix(".exe").lower()
    except psutil.Error:
        return ""


def _label(pid: int, title: str) -> str:
    """Okunur ad: başlığın son parçası ("Belge - Word" → "Word"), yoksa süreç adı."""
    tail = title.replace("—", "-").split(" - ")[-1].strip()
    return tail if 1 < len(tail) <= 30 else _name(pid) or title[:30]


def plan(targets=None, names=None, procs=None) -> Plan:
    """Kapatılacakların listesi (yalnız okuma). Testler targets/names/procs verir."""
    import psutil
    from tools import windows
    targets = windows.close_all_targets() if targets is None else targets
    names = names or _name
    p = Plan()
    for hwnd, pid, title in targets:
        if names(pid) in KEEP:
            continue
        p.windows.append((hwnd, pid, title))
        label = _label(pid, title)
        if label not in p.apps:
            p.apps.append(label)
    procs = procs if procs is not None else [(q.pid, (q.info["name"] or "").removesuffix(".exe").lower())
                                             for q in psutil.process_iter(["name"])]
    p.ollama = [pid for name in OLLAMA for pid, n in procs if n == name]
    return p


def run(p: Plan, close_windows=None, stop=None) -> Result:
    """Onaydan sonra: pencereleri kapat, Ollama'yı durdur. Mira'nın kendisini çağıran kapatır."""
    from tools import windows
    close_windows = close_windows or windows.close_all
    stop = stop or _stop
    said = []
    if p.windows:
        r = close_windows(p.windows)
        said.append(r.say)
    if p.ollama:
        stopped = stop(p.ollama)
        said.append("Ollama kapandı." if stopped == len(p.ollama) else "Ollama tam kapanmadı.")
    return Result(True, " ".join(said) or "Kapatılacak bir şey yoktu.")


def _stop(pids: list[int]) -> int:
    """Kibarca sonlandır, 3 sn içinde kapanmayanı zorla kapat. Kapanan süreç sayısı."""
    import psutil
    procs, already = [], 0
    for pid in pids:
        try:
            q = psutil.Process(pid)
            q.terminate()
            procs.append(q)
        except psutil.NoSuchProcess:
            already += 1                                 # tepsi uygulaması kapanınca sunucu da gitmiş olabilir
        except psutil.Error:
            continue
    gone, alive = psutil.wait_procs(procs, timeout=3)
    for q in alive:
        try:
            q.kill()
        except psutil.Error:
            pass
    time.sleep(0.2)
    return already + len(gone) + sum(not q.is_running() for q in alive)
