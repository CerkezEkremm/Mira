"""Kalıba uymayan sözlerin modelle komuta çevrilmesi: doğru iş / yanlışlıkla komut / süre.

python benchmarks/understand_eval.py qwen3:4b-instruct-2507-q4_K_M qwen3:8b
Yalnız route()'un sohbet saydığı sözler denenir (kalıba uyanlar zaten modele gitmez).
"""
from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import understand  # noqa: E402
from commands import route  # noqa: E402
from llm import Chat  # noqa: E402

# (söz, beklenen niyet; "chat" = komut sanılmamalı)
CASES = [
    ("18.5 Alankur.", "alarm_set"), ("Yarın sabah beni yedide uyandırsana", "alarm_set"),
    ("Şu şarkıyı geçsene", "media_next"), ("Biraz sessizlik lütfen", "mute"),
    ("Kulağım patladı, kısar mısın biraz", "volume_change"), ("Hoşuma gitmedi bu şarkı, başkasına geç", "media_next"),
    ("Bana bir şarkı patlat", "music_suggest"), ("Biraz Sezen Aksu dinleyelim", "music_play"),
    ("Ekran çok parlak gözümü alıyor", "brightness_change"), ("Hava dışarıda nasıl acaba", "weather"),
    ("Pilim ne alemde", "battery"), ("İnternetim gitti galiba bakar mısın", "internet"),
    ("On dakika sonra haber verir misin", "timer_set"), ("Müziği bir susturuver", "media_pause"),
    ("Chrome'u açıver", "app_open"), ("Şu pencereyi tam ekran yap", "window"),
    ("Saat kaç oldu ya", "time"), ("Ekranda yazanı okur musun", "screen_read"),
    ("Biraz yalnız kalayım", "withdraw"), ("Bitirebilir misin artık şunu", "chat"),
    ("Nasılsın?", "chat"), ("Mesela", "chat"), ("Onu da bilmiyoruz.", "chat"), ("Windows 11 Pro olanı.", "chat"),
    ("Bugün çok yoruldum, toplantılar bitmek bilmedi.", "chat"), ("Bir fıkra anlatır mısın?", "chat"),
    ("Annem ara dedi bana", "chat"), ("Sen hiç müzik dinler misin?", "chat"),
    ("Kardeşim kapıyı kapat çıkarken", "chat"), ("Bu filmi açsak mı acaba bu akşam", "chat"),
    ("Simge halinden büyüyüp ekran ortasına doğru gelsin.", "chat"),
]


def main() -> None:
    models = sys.argv[1:] or ["qwen3:4b-instruct-2507-q4_K_M"]
    for model in models:
        chat = Chat(model)
        chat.ask_json("Merhaba", "Yalnız komut alanına SOHBET yaz.", ("komut",))     # yükle
        right = wrong_cmd = asked = 0
        times, rows = [], []
        for text, want in CASES:
            if route(text).name != "chat":
                rows.append(f"  (kalıp) {text} → {route(text).name}")
                right += route(text).name == want
                continue
            if not understand.candidate(text):
                got, said = None, "(modele gitmedi)"
            else:
                asked += 1
                t = time.perf_counter()
                got, said = understand.to_command(chat, text)
                times.append(time.perf_counter() - t)
            name = got.name if got else "chat"
            right += name == want
            wrong_cmd += want == "chat" and name != "chat"
            mark = "✓" if name == want else "✗"
            rows.append(f"  {mark} {text} → {said!r} → {name} (beklenen {want})")
        print(f"\n== {model}: doğru {right}/{len(CASES)} | sohbeti komut sandı {wrong_cmd} | modele soruldu {asked}"
              f" | süre ortanca {statistics.median(times) if times else 0:.2f} sn, en kötü {max(times or [0]):.2f} sn")
        print("\n".join(rows))
        chat.unload()


if __name__ == "__main__":
    main()
