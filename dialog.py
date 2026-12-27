"""Konuşma izi: her söz için Mira'nın ne duyduğu, nasıl düzelttiği, neye karar verdiği ve ne cevap verdiği.

"Son konuşmamıza bak", "az önce ne duydun", "neden öyle cevap verdin" bu izden cevaplanır.
Yalnız yerelde, son 300 söz (data/konusma_izi.jsonl). Parola, kod ve ajan girdisi yazılmaz.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

_SECRET = re.compile(r"\b(şifre|parola|pin|doğrulama kodu|güvenlik kodu|kart numara)\w*", re.I)
_KIND = {"chat": "sohbet", "research": "araştırma isteği", "empty": "boş söz", "unsupported": "yapamadığım bir iş"}


class Trace:
    def __init__(self, path: Path | None = None, keep: int = 300):
        self.path, self.keep = path, keep
        self.rows: list[dict] = []
        if path is not None and path.exists():
            try:
                self.rows = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()][-keep:]
            except (OSError, ValueError):
                self.rows = []

    def add(self, *, raw: str, snapped: str, final: str, source: str, intent: str, args: dict, spoken: str,
            ok: bool, conf: float | None = None, ms: float | None = None) -> None:
        if intent in ("dialog_review",):
            return                                   # kendi cevabını incelemez
        secret = any(_SECRET.search(x or "") for x in (raw, final)) or intent.startswith("agent_code")
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "ham": raw, "düzeltme": snapped, "son": final,
               "kaynak": source, "niyet": intent, "bilgi": {k: v for k, v in args.items() if k != "text"},
               "cevap": spoken, "ok": ok, "güven": None if conf is None else round(conf, 2),
               "ms": None if ms is None else round(ms)}
        if secret:
            row.update(ham="(gizli)", düzeltme="(gizli)", son="(gizli)", cevap="(gizli)")
        self.rows = (self.rows + [row])[-self.keep:]
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in self.rows) + "\n", "utf-8")
            except OSError:
                pass

    def explain(self, window_s: float = 1800, limit: int = 15) -> tuple[str, str]:
        """(sesli kısa değerlendirme, pencereye ayrıntı). Son yarım saatin sözleri tek tek gözden geçirilir; yalnız
        kurallarla görülen sorunlar söylenir (sohbet modeline yorumlatılmaz: uydurmasın)."""
        if not self.rows:
            return "Bu oturumda incelenecek bir konuşma kaydım yok.", ""
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - window_s))
        rows = [r for r in self.rows if r["t"] >= cutoff][-limit:] or self.rows[-1:]
        problems = []
        for k, r in enumerate(rows):
            why = problem(r, rows[k - 1] if k else None)
            if why:
                problems.append((r, why))
        detail = "\n".join(_line(r) + (f"\n      SORUN: {w}" if (w := dict((id(a), b) for a, b in problems)
                                                                  .get(id(r))) else "") for r in rows)
        if not problems:
            last = rows[-1]
            return (f"Son {len(rows)} konuşmada belirgin bir sorun görmedim. En son \"{_short(last['son'] or last['ham'], 60)}\" "
                    f"dediniz, {_kind(last)} olarak anladım. Yanlış giden bir şey varsa hangisi olduğunu söyleyin."), detail
        head = (f"Son {len(rows)} konuşmada {len(problems)} sorun gördüm" if len(problems) > 1
                else f"Son {len(rows)} konuşmada bir sorun gördüm")
        spoken = [f"\"{_short(r['son'] or r['ham'], 50)}\" için: {w}" for r, w in problems[:3]]
        more = f" Kalan {len(problems) - 3} tanesi pencerede." if len(problems) > 3 else ""
        return f"{head}. " + " ".join(spoken) + more, detail


_PROMISE = re.compile(r"\b(götürdüm|hazırlayacağım|hazırladım|açtım|kapattım|kaydettim|yaptım|ayarladım|"
                      r"göndereceğim|gönderdim|sildim|ekledim)\b")
_ASKED_ACTION = re.compile(r"\b(aç|kapat|hazırla|yap|bul|ayarla|kaydet|başlat|durdur|kur|getir|göster|oku|"
                           r"hatırlat|karşılaştır|düzelt|geçir|geç|artır|azalt|kıs|yükselt|değiştir)"
                           r"(?:ın|in|un|ün|sana|sene|ar mısın|er misin|ır mısın|ir misin|ur musun|ür müsün)?[.!]?$")
_LOST = re.compile(r"demek istediniz mi|anlaşılmadı|anlayamadım|anlamadım|ne demek istediğinizi")
_SCREEN_Q = re.compile(r"\b(bu|şu|ekrandaki|buradaki) (hata|uyarı|mesaj|yazı)\w* ne\b|\bbu ne demek\b")


def problem(r: dict, prev: dict | None) -> str:
    """Bir sözde kuralla görülen sorun (yoksa boş). Kişiye söylenecek sade Türkçe."""
    said = (r["son"] or "").lower()
    answer = (r["cevap"] or "").lower()
    if r["niyet"] in ("chat", "çoklu") and _SCREEN_Q.search(said):
        return "ekrana bakmam gerekirdi; bakmadan tahmin yürüttüm."
    if r["niyet"] == "timers_cancel" and re.search(r"\b(yok|hayır)\b.*\d|\b(yok|hayır)\b.*(dakika|saat|saniye)", said):
        return "süreyi düzeltmek istediniz, ben hatırlatmayı iptal ettim; yenisini kurmadım."
    if not r["ok"]:
        return f"iş olmadı. Cevabım: \"{_short(r['cevap'], 70)}\"."
    if r["niyet"] in ("chat", "çoklu") and _PROMISE.search(answer):
        return "hiçbir iş yapmadığım hâlde yapmışım ya da yapacakmışım gibi konuştum."
    if r["niyet"] == "chat" and _LOST.search(answer):
        return "ne dediğinizi anlayamadım; büyük ihtimalle yanlış duydum."
    if r["niyet"] == "chat" and _ASKED_ACTION.search(said.strip()):
        return "bir iş istediniz ama komut olarak anlamadım, sohbet gibi cevap verdim."
    if r.get("güven") is not None and r["güven"] < -0.5:
        return "sizi tam net duyamadım, yanlış anlamış olabilirim."
    return ""


def _kind(r: dict) -> str:
    return _KIND.get(r["niyet"]) or _NAMES.get(r["niyet"]) or "komut"


_NAMES = {"time": "saat sorusu", "app_open": "uygulama açma", "app_close": "uygulama kapatma",
          "reminder_set": "hatırlatma", "timers_cancel": "iptal", "goodnight": "iyi geceler", "çoklu": "birkaç komut",
          "screen_ask": "ekran sorusu", "selfload": "yük sorusu", "hardware_report": "özellik raporu",
          "errand": "iş paketi", "withdraw": "geri çekil"}


def _plain(s: str) -> str:
    return re.sub(r"[^\w\s]", "", s.lower()).strip()


def _short(s: str, n: int = 90) -> str:
    s = s.strip().rstrip(".")
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def _line(r: dict) -> str:
    stages = r["ham"] if _plain(r["ham"]) == _plain(r["son"]) else f"{r['ham']} → {r['son']} ({r['kaynak']})"
    return f"{r['t'][11:16]}  duydum: {stages}  |  karar: {r['niyet']} {r['bilgi'] or ''}  |  cevap: {_short(r['cevap'], 60)}"
