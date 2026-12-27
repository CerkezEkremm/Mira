# Bağımlılık lisansları

Mira'nın kendi kodu MIT lisanslıdır ([LICENSE](LICENSE)). Aşağıdakiler ayrı kurulan paket ve modellerdir; bu depoda dağıtılmazlar.

Kaynak: kurulu paketlerin `importlib.metadata` bilgisi ve model kartları (Aralık 2026).

| Bileşen | Sürüm | Lisans | Not |
|---|---|---|---|
| numpy | 2.4.6 | BSD-3-Clause (+0BSD, MIT, Zlib, CC0) | |
| sounddevice | 0.5.6 | MIT | |
| faster-whisper | 1.2.1 | MIT | |
| Bitig Large 1.0 (CTranslate2) | 1.0 | Apache-2.0 | Whisper large-v3 Türkçe ince ayarı, `models/bitig-large-v1.0-ct2`. Eğitim verisindeki Common Voice 27 şartı gereği: çıktılar makine üretimidir. |
| ctranslate2 | 4.9.2 | MIT | |
| Vosk ve vosk-model-small-tr-0.3 | 0.3.45 / 0.3 | Apache-2.0 | [Çevrimdışı Türkçe uyandırma modeli](https://alphacephei.com/vosk/models) |
| onnxruntime | 1.32.0 | MIT | |
| silero-vad | 6.3 | MIT | ONNX modeli doğrudan kullanılır |
| torch | 2.11.0+cu128 | BSD-3-Clause | |
| requests | 2.34.2 | Apache-2.0 | |
| psutil | 7.2.2 | BSD-3-Clause | |
| pycaw | 20260927 | MIT | |
| comtypes | 1.5.0 | MIT | |
| pywinauto | 0.6.9 | BSD-3-Clause | |
| pywin32 | 312 | PSF | Windows tepsi simgesi ve bağlam menüsü |
| Enpe AI TTS Studio | Public v1.0 | Apache-2.0 | Yerel Türkçe Female 4 (kadin_4). [Model kartı ve atıflar](https://huggingface.co/Enpeai/enpe-ai-tts#-license-dataset-attributions--ai-disclosure). Antalia ve Alania veri alt kümeleri CC BY 4.0, Vocos MIT. |
| huggingface_hub | 2.6.0 | Apache-2.0 | yalnızca model indirme |
| tokenizers | 0.23.3 | Apache-2.0 | faster-whisper bağımlılığı |
| av | 18.1.1 | BSD-3-Clause (içindeki FFmpeg: LGPL/GPL, x264: GPL — GPL-uyumlu) | faster-whisper bağımlılığı; video dönüştürme (tools/tasks.py) |
| pytest | 9.2.0 | MIT | yalnızca test |
| winrt-runtime + winrt-Windows.Media.SpeechSynthesis / .Storage.Streams / .Foundation / .Media.Control (pywinrt) | 4.2.1 / 10.0.28000 | MIT | Windows TTS ve medya oturumu (2026-12-10) |
| winrt-Windows.Media.Ocr / .Graphics.Imaging / .Globalization (pywinrt) | 10.0.28000 | MIT | Ekranı okuma: Windows'un yerleşik Türkçe metin tanıması (2026-12-11) |
| ytmusicapi | 1.12.4 | MIT | YT Music şarkı arama (internet gerekir) (2026-12-10) |
| pocket-tts | 3.3.0 | MIT | Kyutai Pocket TTS çıkarım kodu (2026-12-10) |
| pocket-tts-turkish | 0.1.0 | Apache-2.0 | Türkçe metin hazırlama + akış (2026-12-10) |
| sentencepiece | 0.2.3 | Apache-2.0 | pocket-tts bağımlılığı |
| fastapi, starlette, uvicorn, python-multipart | — | MIT / BSD-3-Clause | pocket-tts bağımlılığı (sunucusu kullanılmıyor) |
| pypdf | 7.3.1 | BSD-3-Clause | PDF okuma |
| Pillow | 13.0.0 | MIT-CMU | ekran görüntüsü |
| pywebview | 6.2.1 | BSD-3-Clause | Uygulama penceresi (Edge WebView2, Windows'un parçası) (2026-12-10) |

### İnternet servisleri (ücretsiz, anahtarsız; 2026-12-10)
Kod değil, yalnızca sorgu yapılan veri kaynakları. Cevaplar kısa özet olarak söylenir, içerik saklanmaz.

| Servis | Kullanım | Koşul |
|---|---|---|
| Türkçe Vikipedi API | "araştır": maddelerin ilk cümleleri | İçerik CC BY-SA 4.0 |
| Google Haberler RSS | "araştır": güncel haber başlıkları | Herkese açık RSS akışı |
| wttr.in | Hava durumu | Ücretsiz, açık kaynak servis (Apache-2.0) |
| Frankfurter (Avrupa Merkez Bankası kurları) | Döviz | Ücretsiz, açık kaynak servis (MIT) |

## Modeller ve harici programlar

| Bileşen | Lisans | Not |
|---|---|---|
| Whisper large-v3 (OpenAI) | MIT | Bitig modelinin tabanı |
| Microsoft Tolga (Windows OneCore Türkçe sesi) | Windows'un parçası | ek indirme/lisans yok |
| Qwen3 4B Instruct 2507 (Ollama `qwen3:4b-instruct-2507-q4_K_M`) — **kullanılan** | Apache-2.0 | |
| Silero VAD modeli | MIT | |
| Ollama | MIT | ayrı program, HTTP ile kullanılır |
| Pocket TTS Turkish (wite-tech/pocket-tts-turkish) — **kullanılan ses** | CC BY 4.0 | Kyutai Pocket TTS'ten türetilmiş; sesler (female_1..3) yapay, gerçek kişi kaydı değil. Atıf: wite-tech, "Pocket TTS Turkish", Hugging Face, 2026. `models/pocket-tr` |
