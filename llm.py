"""Ollama sohbeti: akışlı cevap, cümle cümle verilir (ilk cümle hazır olur olmaz seslendirilsin diye)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Iterator

import requests

from textutil import choose_address

SYSTEM = (
    "Sen Mira'sın: kullanıcının bilgisayarında yerel çalışan, Türkçe konuşan bir sesli asistan. "
    "Sıcak, meraklı ve sakinsin. Saygılı çoğul kişi eklerini kullan: 'nasılsınız', 'ister misiniz', 'okuyacaksınız'. "
    "Uygun yerde '{address}' diye hitap et. Her cümlede hitap kullanma. "
    "Kullanıcının son sözüne doğrudan karşılık ver. Kısa, akıcı ve tamamlanmış Türkçe cümleler kur. "
    "Gündelik sorularda bir veya iki cümle yeterli. Kullanıcı ayrıntı isterse açıkla. "
    "Sohbeti sürdürmek için konuyla ilgili bir soru sorabilirsin. Her cevabın sonunda soru sorma. "
    "Klişe övgülerden, gereksiz girişlerden ve bir önceki cevabı tekrarlamaktan kaçın. "
    "Kullanıcı cevap tarzını düzeltiyorsa bunu bir cümleyle kabul et ve orada bitir. "
    "Kullanıcı yorgunluğunu veya bir sıkıntısını anlatıyorsa önce söylediğini anladığını göster. "
    "Arka plan bilgilerini yalnız soruyla doğrudan ilgiliyse kullan. "
    "Cevaplar sesli okunur. Düz konuşma dili kullan. Emoji, başlık ve liste kullanma. "
    "Örnek: 'Nasılsın Mira?' → 'İyiyim {address}, siz nasılsınız?' "
    "'Fazla uzun bir cevap sanki.' → 'Haklısınız, kısa tutayım.' "
    "'Bugün çok yoruldum.' → 'Yoğun bir gün olmuş. Sizi en çok ne yordu?' "
    "'Toplantılar yüzünden, biraz rahatlamak istiyorum.' → 'Arka arkaya toplantılar insanı yoruyor. Biraz ara vermek iyi gelebilir.' "
    "'Bu akşam biraz kitap okuyacağım.' → 'Güzel bir plan. Hangi kitabı okuyacaksınız?' "
    "Bilmediğin şeyi uydurma, bilmiyorum de. "
    "Güncel bilgiyi (haberler, sonuçlar, fiyatlar) ezberden söyleme; sana arama sonuçları verilirse onlara dayan, "
    "verilmezse 'araştır dersen internetten bakarım' de. "
    "Bilgisayarda bir işlem yaptığını asla iddia etme; işlemleri sen değil araçlar yapar. "
    "Bu mesaj sana geldiyse istenen iş komut olarak anlaşılmamış demektir: 'yapacağım', 'hazırlıyorum', "
    "'açtım', 'götürdüm' gibi sözler verme; 'Bunu komut olarak anlayamadım, tekrar söyler misiniz?' de. "
    "Ekranı göremezsin; ekranda ne yazdığını tahmin etme. "
    "Mesaj anlamsızsa ya da ne istendiği belli değilse tahmin yürütme: kısaca 'Tam anlayamadım, tekrar eder misiniz?' "
    "de ya da neyi kastettiğini tek bir kısa soruyla sor."
)
_SENT_END = re.compile(r"([.!?…]+)\s+")          # yalnız boşluk gelince: akışta "86." + "092" bölünmesin


class Chat:
    def __init__(self, model: str, url: str = "http://127.0.0.1:11434", address: str = "patron",
                 num_ctx: int = 4096, keep_alive: str = "30m", max_turns: int = 8, *,
                 alternate_address: str = ""):
        self.model, self.url, self.num_ctx, self.keep_alive = model, url, num_ctx, keep_alive
        self._address = address
        self._alternate_address = alternate_address
        self.history: list[dict] = []
        self.first_ms: float | None = None           # son cevapta ilk cümleye kadar geçen süre
        self.max_turns = max_turns

    def available(self) -> tuple[bool, str]:
        """Sunucu açık ve model yüklü mü?"""
        try:
            response = requests.get(f"{self.url}/api/tags", timeout=2)
            response.raise_for_status()
            tags = response.json()
        except requests.RequestException:
            return False, "Ollama çalışmıyor"
        names = {m["name"] for m in tags.get("models", [])}
        full = self.model if ":" in self.model.rsplit("/", 1)[-1] else f"{self.model}:latest"
        return (True, "") if self.model in names or full in names else (False, f"{self.model} modeli yok")

    def ensure_available(self) -> tuple[bool, str]:
        """Varsayılan yerel Ollama henüz başlamadıysa mevcut kurulumu kullan."""
        ok, reason = self.available()
        if ok or reason != "Ollama çalışmıyor" or self.url.rstrip("/") not in {
            "http://127.0.0.1:11434", "http://localhost:11434",
        }:
            return ok, reason
        local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"
        exe = shutil.which("ollama") or (str(local) if local.is_absolute() and local.is_file() else None)
        if not exe:
            return False, "Ollama başlatılamadı: kurulu yürütülebilir dosya bulunamadı"
        try:
            subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW,
                             env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"})
        except OSError as exc:
            return False, f"Ollama başlatılamadı: {exc}"
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            ok, reason = self.available()
            if ok or reason != "Ollama çalışmıyor":
                break
            time.sleep(.3)
        return ok, reason

    def unload(self) -> None:
        """Modeli belleğinden (ekran kartı) hemen boşalt: oyun modu. Sonraki sohbet yeniden yükler (birkaç sn)."""
        requests.post(f"{self.url}/api/generate", json={"model": self.model, "keep_alive": 0}, timeout=(2, 10))

    def vram(self) -> float:
        """Sohbet modelinin şu an ekran kartında tuttuğu bellek (GB); yüklü değilse 0."""
        return round(self.vram_usage() or 0.0, 2)

    def vram_usage(self) -> float | None:
        """Ekran kartı belleği (GB); ölçüm alınamazsa None."""
        try:
            response = requests.get(f"{self.url}/api/ps", timeout=(1, 3))
            response.raise_for_status()
            rows = response.json()["models"]
            model = self.model if ":" in self.model.rsplit("/", 1)[-1] else f"{self.model}:latest"
            return sum(m["size_vram"] for m in rows if m.get("name") in (self.model, model)) / 2**30
        except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
            return None

    def warm(self) -> None:
        """Modeli yükle ve sohbet uç noktasından gerçek bir yanıt al."""
        response = requests.post(
            f"{self.url}/api/chat",
            json={"model": self.model, "stream": False, "keep_alive": self.keep_alive, "think": False,
                  # gerçek sohbetin sistem istemiyle: ilk sohbet onu baştan işlemesin
                  "messages": [{"role": "system", "content": SYSTEM.format(address=self._address)},
                               {"role": "user", "content": "Yalnızca Tamam yaz."}],
                  "options": {"num_ctx": self.num_ctx, "num_predict": 16, "temperature": 0}},
            timeout=(2, 120),
        )
        response.raise_for_status()
        if not response.json().get("message", {}).get("content", "").strip():
            raise RuntimeError("sohbet modeli yanıt üretmedi")

    def ask_json(self, user: str, system: str, fields: tuple[str, ...], num_predict: int = 48,
                 timeout: float = 8) -> dict:
        """Tek seferlik, belirlenimci (sıcaklık 0) JSON cevap; sohbet geçmişine girmez."""
        body = {"model": self.model, "stream": False, "keep_alive": self.keep_alive, "think": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "format": {"type": "object", "properties": {k: {"type": "string"} for k in fields},
                           "required": list(fields), "additionalProperties": False},
                "options": {"num_ctx": self.num_ctx, "num_predict": num_predict, "temperature": 0}}
        r = requests.post(f"{self.url}/api/chat", json=body, timeout=(2, timeout))
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])

    def _messages(self, user: str, extra_system: str = "") -> list[dict]:
        address = choose_address(self._address, self._alternate_address)
        sys_msg = SYSTEM.format(address=address) + (" " + extra_system if extra_system else "")
        return [{"role": "system", "content": sys_msg}, *self.history[-2 * self.max_turns:],
                {"role": "user", "content": user}]

    def stream(self, user: str, extra_system: str = "", num_predict: int = 140, *,
               response_fields: tuple[str, ...] = ()) -> Iterator[str]:
        """Cevabı akıt. İzole belge isteklerinde geçmişi kullanmadan JSON üret."""
        body = {"model": self.model, "stream": True, "keep_alive": self.keep_alive, "think": False,
                "messages": self._messages(user, extra_system),
                "options": {"num_ctx": self.num_ctx, "num_predict": num_predict, "temperature": 0.35,
                            "repeat_penalty": 1.15}}
        if response_fields:
            body["messages"] = [{"role": "system", "content": extra_system}, {"role": "user", "content": user}]
            body["think"] = False
            if self.model.split(":", 1)[0] == "qwen3" and "instruct" not in self.model:
                # Qwen3'ün eski Ollama şablonu düşünme bloğunu her zaman açıyor. Düşünmeyen "instruct" modelde bu
                # ön-doldurma JSON biçimiyle birlikte "Failed to initialize samplers" (400) hatası veriyor.
                body["messages"].append({"role": "assistant", "content": "<think>\n\n</think>\n\n"})
            body["format"] = {"type": "object",
                              "properties": {key: {"type": "string", "minLength": 1} for key in response_fields},
                              "required": list(response_fields), "additionalProperties": False}
        buf, said = "", []
        t0, self.first_ms = time.perf_counter(), None

        def post():
            return requests.post(f"{self.url}/api/chat", json=body, stream=True, timeout=(2, 60))
        try:
            try:
                response = post()
            except requests.ConnectionError:
                ok, why = self.ensure_available()            # açılışta Ollama hazır değildiyse şimdi bağlan
                if not ok:
                    raise RuntimeError(why)
                response = post()
            with response as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    d = json.loads(line)
                    buf += d.get("message", {}).get("content", "")
                    while (m := _SENT_END.search(buf)) is not None:
                        s, buf = buf[: m.end(1)].strip(), buf[m.end():]
                        if s:
                            if self.first_ms is None:
                                self.first_ms = 1000 * (time.perf_counter() - t0)
                            said.append(s)
                            yield s
                    if d.get("done"):
                        break
            if buf.strip():
                if self.first_ms is None:
                    self.first_ms = 1000 * (time.perf_counter() - t0)
                said.append(buf.strip())
                yield buf.strip()
        finally:
            if said and not response_fields:
                self.history += [{"role": "user", "content": user}, {"role": "assistant", "content": " ".join(said)}]
