"""Bağlam: işlem geçmişi, "onu / bunu", "X değil Y" düzeltmeleri, "bir daha yap".

Geçmiş yalnız komutları tutar (sohbet metni, şifre, kod tutulmaz); data/islemler.jsonl'a eklenir.
"""
from __future__ import annotations

import collections
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from commands import Intent
from textutil import fold

# geçmişe yazılmayan niyetler: konuşma akışı, soru-cevap
_SKIP = {"chat", "empty", "stop", "repeat", "withdraw", "goodnight", "quit", "agent_enter", "agent_exit", "agent_code",
         "history", "changes", "fault_watch", "unsupported", "dangerous", "research", "çoklu",
         "routine_save", "routine_run", "routine_list", "routine_delete", "routine_remove_step", "workspace_restore",
         "skill"}
# "onu kapat", "bunu küçült", "o uygulamayı aç", "şu pencereyi büyüt"
_PRONOUN = re.compile(r"^(o|onu|bu|bunu|şu|şunu|o uygulama\w*|bu uygulama\w*|şu uygulama\w*|o program\w*|"
                      r"bu program\w*|onları|bunları)$")
_AGAIN = re.compile(r"^(bir daha|tekrar|yine|aynısını)( (yap|yap bakalım|et))?$|^aynısını yap\w*$")
_REOPEN = re.compile(r"^(onu |bunu )?(tekrar|yeniden|geri) aç$")
_CORRECT = re.compile(r"^(?:hayır,? ?)?(.+?) değil,? (.+?)(?: olsun| olacak(tı)?| demek istedim| dedim)?\.?$")
_ASK_HISTORY = re.compile(r"\b(ne(ler)? yaptın|yaptıklarını (listele|say|göster)|yaptığın işler|son (yaptıkların|işlemler|komutlar)|işlem geçmiş|neler yaptın|"
                          r"en son ne yaptın)\b")


@dataclass
class Done:
    """Yapılmış bir komut."""
    at: float
    text: str                   # kullanıcının söylediği
    intent: str
    args: dict = field(default_factory=dict)
    ok: bool = True
    said: str = ""
    undo: dict | None = None    # geri alma bilgisi: {"kind": "timer", "id": ...} / {"kind": "app", "name": ...}
    replaced: bool = False      # kullanıcı düzeltti ("Excel değil Word", "yok, elli dakika"): artık hedef değil
    replayable: bool = True     # açık bir onay veya cevap bekleyen adım henüz öğretilmez


_LABELS = {"app_open": "{name} açtım", "app_close": "{name} kapattım", "window": "pencere: {action}",
           "volume_set": "sesi ayarladım", "volume_up": "sesi açtım", "volume_down": "sesi kıstım", "mute": "sesi kapattım",
           "timer_set": "zamanlayıcı kurdum", "alarm_set": "alarm kurdum", "reminder_set": "hatırlatıcı kurdum",
           "music_play": "müzik açtım", "music_pause": "müziği durdurdum", "brightness_set": "parlaklığı ayarladım",
           "folder_open": "{name} klasörünü açtım", "screenshot": "ekran görüntüsü aldım",
           "file_find": "dosya aradım", "file_open": "dosya açtım", "task_set": "zamanlanmış görev kurdum"}


class History:
    def __init__(self, path: Path | None = None, keep: int = 50):
        self.items: collections.deque[Done] = collections.deque(maxlen=keep)
        self.path = path

    def add(self, d: Done) -> None:
        if d.intent in _SKIP:
            return
        self.items.append(d)
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(d.at)),
                                        "metin": d.text, "niyet": d.intent, "args": d.args, "ok": d.ok,
                                        "cevap": d.said}, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def last(self, *intents: str, ok: bool | None = True) -> Done | None:
        for d in reversed(self.items):
            if (not intents or d.intent in intents) and (ok is None or d.ok == ok):
                return d
        return None

    def targets(self, within: float = 300) -> list[str]:
        """Son birkaç dakikada adı geçen uygulamalar, söylenme sırasıyla ("ikincisini kapat" için)."""
        out: list[str] = []
        for d in self.items:
            name = d.args.get("name")
            if d.intent in ("app_open", "app_close", "window") and name and time.time() - d.at < within:
                if name in out:
                    out.remove(name)
                out.append(name)
        return out[-5:]

    def ambiguous(self, gap: float = 10, within: float = 300) -> list[str]:
        """Son iki hedef aynı anda (tek cümlede) söylendiyse ikisi; "onu" hangisi belli değil. Yoksa boş."""
        named = [d for d in self.items if d.intent in ("app_open", "app_close", "window") and d.args.get("name")
                 and not d.replaced]
        if len(named) < 2:
            return []
        a, b = named[-2], named[-1]
        if a.args["name"] == b.args["name"] or b.at - a.at > gap or time.time() - b.at > within:
            return []
        return [a.args["name"], b.args["name"]]

    def target(self) -> str:
        """Son ad verilen uygulama/pencere ("onu kapat" için)."""
        for d in reversed(self.items):
            name = d.args.get("name")
            if d.intent in ("app_open", "app_close", "window") and name:
                return name
        return ""

    def file_targets(self, *, multiple: bool = False) -> list[str]:
        if multiple:
            found = self.last("file_find")
            return found.args.get("paths", []) if found else []
        done = self.last("file_open", "file_find")
        if done is None:
            return []
        if done.intent == "file_open":
            return [done.args["path"]]
        return done.args.get("paths", [])[:1]

    def summary(self, n: int = 3) -> str:
        recent = [d for d in self.items if d.ok][-n:]
        if not recent:
            return "Bu oturumda henüz bir işlem yapmadım."
        parts = []
        for d in recent:
            lab = _LABELS.get(d.intent)
            parts.append(lab.format(**{"name": "", "action": "", **d.args}).replace("  ", " ") if lab
                         else d.said.rstrip(".") or d.intent)
        return "Son yaptıklarım: " + "; ".join(parts) + "."


    def records(self):
        """Diskteki işlem satırlarını oku. Yarım kalmış bir satırı atla."""
        if self.path is None:
            return
        try:
            with self.path.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        yield row
        except OSError:
            pass

    def today(self) -> tuple[str, str]:
        """Bugünkü işlemler (Mira yeniden açılsa da, kayıt dosyasından): (sesli özet, yazılı liste)."""
        day = time.strftime("%Y-%m-%d")
        rows = [r for r in self.records() if str(r.get("t", "")).startswith(day) and r.get("ok")]
        if not rows:
            return "Bugün henüz bir işlem yapmadım.", ""
        detail = "\n".join(f"{r['t'][11:16]}  {r['metin']} → {r.get('cevap') or r['niyet']}" for r in rows)
        last = "; ".join(r["metin"].rstrip(".") for r in rows[-3:])
        return f"Bugün {len(rows)} iş yaptım. Son üçü: {last}. Tam listeyi pencereye yazdım.", detail


def rewrite(text: str, it: Intent, history: History | None) -> tuple[Intent, str | None]:
    """Bağlama göre niyeti düzelt. (yeni niyet, soru) — soru doluysa hedef belirsiz, kullanıcıya sorulur."""
    t = re.sub(r"^(hey )?mira\b\s*", "", fold(text)).strip(" .!?")
    if _ASK_HISTORY.search(t):
        return Intent("history", {"today": bool(re.search(r"\bbugün", t))}), None
    if history is None:
        return it, None
    files = None if it.name in ("file_copy", "file_move", "file_rename", "file_trash",
                                "file_undo", "file_dupes", "dangerous") else _file_followup(t, history)
    if files:
        return files, None
    if _REOPEN.match(t):
        d = history.last("app_close")
        if d:
            return Intent("app_open", {"name": d.args["name"]}), None
    if _AGAIN.match(t):
        d = history.last()
        return (Intent(d.intent, dict(d.args)), None) if d else (it, "Neyi tekrar edeyim?")
    m = _NTH.match(t)
    if m:                                         # "ikincisini kapat": az önce adı geçen uygulamalardan
        names = history.targets()
        pick = _ORD[m.group(1)]
        if not names or (pick >= 0 and pick >= len(names)):
            return it, "Hangisini kastettiğinizi söyler misiniz?"
        from commands import route
        return route(f"{names[pick]} {m.group(2)}"), None
    if it.name in ("app_open", "app_close", "window") and _PRONOUN.match(it.args.get("name", "")):
        both = history.ambiguous()
        if both:                                  # "Chrome'u ve Edge'i aç" … "onu kapat": hangisi?
            return Intent(it.name, {**it.args, "_options": both}), f"{both[0].title()} mı, {both[1].title()} mı?"
        name = history.target()
        if not name:
            return it, "Hangisini kastettiğinizi söyler misiniz?"
        return Intent(it.name, {**it.args, "name": name}), None
    return it, None


_NTH = re.compile(r"^(ilk|birinci|ikinci|üçüncü|dördüncü|sonuncu)\w* (kapat|aç|büyüt|küçült|öne al|simge durumuna küçült)\w*$")
_ORD = {"ilk": 0, "birinci": 0, "en yeni": 0, "ikinci": 1, "üçüncü": 2, "dördüncü": 3, "beşinci": 4, "sonuncu": -1}


def _file_followup(t: str, history: History) -> Intent | None:
    """Az önce bulunan dosyalar: "evet" / "aç" / "ikincisini aç" / "konumunu göster" / "diğerlerini söyle"."""
    d = history.last(ok=None)
    if d is None or d.intent not in ("file_find", "file_open", "file_reveal", "file_list") or time.time() - d.at > 180:
        return None
    find = history.last("file_find")
    paths = find.args.get("paths") if find else None
    if not paths:
        return None
    if re.search(r"\b(diğer\w*|hepsini|listele|say|oku)\b", t):
        return Intent("file_list", {"paths": paths})
    pick = next((i for w, i in _ORD.items() if re.search(rf"\b{w}", t)), None)
    path = paths[pick] if pick is not None and abs(pick) < len(paths) + (pick < 0) else paths[0]
    if re.search(r"\b(konum\w*|yer\w*|klasör\w*|nerede)\b", t):
        return Intent("file_reveal", {"path": path})
    if re.fullmatch(r"(evet|olur|tamam|aç|açar mısın|açabilirsin|onu aç|bunu aç|aç bakalım)|.*\baç\w*", t):
        return Intent("file_open", {"path": path})
    return None


def correction(text: str, history: History | None) -> tuple[Done, str] | None:
    """"Excel değil Word", "dokuz değil dokuz buçuk" → (düzeltilecek işlem, yeni metin). Yoksa None."""
    if history is None:
        return None
    t = re.sub(r"^(hey )?mira\b\s*", "", fold(text)).strip(" .!?")
    m = _CORRECT.match(t)
    if not m:
        return None
    wrong, right = m.group(1).strip(), m.group(2).strip()
    d = history.last(ok=None)
    if d is None or time.time() - d.at > 300:
        return None
    src = fold(d.text)
    # yanlış söz önceki komutta geçmeli: "excel" ↔ "excel'i aç"
    stem = wrong.split()[-1]
    pos = src.find(stem[: max(3, len(stem) - 2)])
    if pos < 0:
        return None
    end = pos
    while end < len(src) and (src[end].isalnum() or src[end] in "'’"):
        end += 1
    word = src[pos:end]
    suffix = re.sub(rf"^{re.escape(stem)}", "", word)
    suffix = _harmonize(right, suffix.lstrip("'’"))
    new_word = right + ("'" + suffix if suffix and "'" in word else suffix)
    start = src.find(wrong) if wrong in src else pos
    return d, src[:start] + new_word + src[end:]


_BACK = set("aıou")
_FRONT = set("eiöü")


def _harmonize(word: str, suffix: str) -> str:
    """Eki yeni sözcüğe uydur: "dokuzda" → "dokuz buçukta", "excel'i" → "word'ü" (kabaca)."""
    if not suffix:
        return ""
    vowels = [c for c in word if c in _BACK | _FRONT]
    last = vowels[-1] if vowels else "e"
    out = []
    for c in suffix:
        if c in "ıiuü":
            c = {"a": "ı", "ı": "ı", "o": "u", "u": "u", "e": "i", "i": "i", "ö": "ü", "ü": "ü"}[last]
        elif c in "ae":
            c = "a" if last in _BACK else "e"
        out.append(c)
    s = "".join(out)
    if word[-1] in "çfhkpsşt" and s[:1] in "dc":               # sert ünsüz: buçukda → buçukta
        s = {"d": "t", "c": "ç"}[s[0]] + s[1:]
    if word[-1] in _BACK | _FRONT and s[:1] in "ıiuü" and len(s) == 1:   # word'ü / alarma: kaynaştırma
        s = "y" + s
    return s
