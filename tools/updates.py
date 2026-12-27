"""WinGet ile kurulu uygulama ve güncelleme raporu."""
import re
import subprocess
from datetime import datetime
from unicodedata import combining, east_asian_width

from textutil import fold
from tools import Result

_HEADER = re.compile(
    r"(?P<name>Name|Adı?|İsim)\s+(?P<id>Id|Kimlik)\s+(?P<version>Version|Sürüm)"
    r"(?:\s+(?P<available>Available|Kullanılabilir(?: Sürüm)?|Mevcut|Yeni Sürüm))?"
    r"(?:\s+(?P<match>Match|Eşleşme))?"
    r"(?:\s+(?P<source>Source|Kaynak))?\s*", re.I)
_PIN = re.compile(r"\bpins?\b|\bpinned\b|explicit targeting|sabitlen|sabitleme|açıkça.*(?:güncelle|yükselt)", re.I)
_EMPTY = re.compile(r"No (?:package found matching|installed package found|applicable update found|installed package needs? (?:an )?upgrad)|"
                    r"(?:paket|güncelleme|yükseltme).*(?:bulunamadı|gerekmiyor|yok)", re.I)


def _parse(output):
    items, skipped = [], 0
    columns, pinned = [], False
    lines = output.lstrip("\ufeff").splitlines()
    for index, line in enumerate(lines):
        if match := _HEADER.fullmatch(line):
            columns = [(key, match.start(key)) for key, val in match.groupdict().items() if val]
            continue
        if columns and re.fullmatch(r"-{3,}\s*", line):
            continue
        if _PIN.search(line) and (not columns or re.match(r"\s*\d+\s+(?:package|paket)", line, re.I)):
            pinned, columns = True, []
            if match := re.match(r"\s*(\d+)\b", line):
                # Tablosu gösterilmeyen sabitlenmiş paketler.
                next_line = next((row for row in lines[index + 1:] if row.strip()), "")
                if not _HEADER.fullmatch(next_line):
                    skipped += int(match[1])
            continue
        if not columns or not line.strip():
            columns = []
            continue
        # WinGet geniş karakterleri iki ekran sütunu olarak hizalar.
        offsets = []
        for pos, char in enumerate(line):
            if not combining(char):
                offsets.extend([pos] * (2 if east_asian_width(char) in "WF" else 1))
        offsets.extend([len(line)] * (columns[-1][1] + 1))
        fields = {key: line[offsets[start]:offsets[end]].strip()
                  for (key, start), (_, end) in zip(columns, columns[1:] + [("", -1)])}
        if not fields["name"] or not fields["id"]:
            continue                            # bozuk satır (taşan ad vb.): atla, tabloyu bırakma
        fields["source"] = fields.get("source", "").lower()
        if fields["source"] not in ("winget", "msstore"):
            fields["source"] = "bilinmiyor"
        fields["pinned"] = pinned
        items.append(fields)
    return items, skipped


def _list(*args):
    try:
        process = subprocess.run(
            ["winget", *args, "--accept-source-agreements", "--disable-interactivity"],
            capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW,
            encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return Result(False, "WinGet bulunamadı.")
    except subprocess.TimeoutExpired:
        return Result(False, "WinGet zamanında yanıt vermedi.")
    except OSError as e:
        return Result(False, "WinGet çalıştırılamadı.", str(e))
    items, skipped = _parse(process.stdout)
    empty = _EMPTY.search(process.stdout)                  # "bulunamadı": WinGet hata koduyla döner, hata değil
    if (process.returncode and not empty) or not (items or skipped or empty):
        return Result(False, "WinGet listesini okuyamadım.", process.stderr or process.stdout)
    return items, skipped


def _unknown(version):
    return not version or version.startswith(("<", ">", "≤", "≥", "~")) or version.lower() in (
        "unknown", "bilinmiyor", "bilinmeyen", "-", "?")


def _detail(items):
    lines = []
    for item in items:
        version = item["version"] or "bilinmiyor"
        if item.get("available"):
            version += f" → {item['available']}"
        if _unknown(item["version"]) or (item.get("available") and _unknown(item["available"])):
            version += " (sürüm okunamadı)"
        pin = " (sabitlenmiş)" if item["pinned"] else ""
        lines.append(f"{item['name']} [{item['id']}] — {version} — {item['source']}{pin}")
    return "\n".join(lines)


def installed():
    result = _list("list")
    if isinstance(result, Result):
        return result
    items, _ = result
    return Result(True, f"WinGet {len(items)} kurulu uygulama listeledi.", _detail(items))


def say_report(items, skipped=0):
    unknown = [item for item in items if _unknown(item["version"]) or _unknown(item["available"])]
    ready = [item["name"] for item in items if item not in unknown and not item["pinned"]]
    pinned = skipped + sum(item["pinned"] for item in items)
    say = []
    if ready:
        names = ready[:3]
        preview = " ve ".join(filter(None, (", ".join(names[:-1]), names[-1])))
        say.append(f"{len(ready)} uygulamanın güncellemesi var: {preview}{' ve diğerleri' if len(ready) > 3 else ''}.")
    if unknown:
        count = len(unknown) if len(unknown) > 1 else "Bir"
        say.append(f"{count} uygulamanın sürümünü okuyamadım.")
    if pinned:
        say.append(f"{pinned} sabitlenmiş paket var.")
    detail = _detail(items)
    if skipped:
        detail = "\n".join(filter(None, (detail, f"WinGet'in liste dışında bıraktığı sabitlenmiş paket: {skipped}")))
    return Result(True, " ".join(say) or "WinGet kullanılabilir uygulama güncellemesi bulamadı.", detail)


def check():
    result = _list("upgrade", "--include-unknown")
    return result if isinstance(result, Result) else say_report(*result)


_ALIASES = {"code": "visual studio code", "vs code": "visual studio code",
            "code insiders": "visual studio code insiders", "vs code insiders": "visual studio code insiders",
            "chrome": "google chrome", "chrome beta": "google chrome beta"}
_IDS = {"visual studio code": "microsoft.visualstudiocode",
        "visual studio code insiders": "microsoft.visualstudiocode.insiders",
        "google chrome": "google.chrome", "google chrome beta": "google.chrome.beta"}


_VARIANT = re.compile(r"\b(beta|insiders|canary|dev|preview|nightly|remote desktop)\b")


def _match(items, name):
    """Ada uyan paketler; "chromeu" gibi Türkçe ekli ad da denenir."""
    base = fold(name).replace("ı", "i").replace("'", "").strip()
    for query in dict.fromkeys([base, re.sub(r"(y?[iuü]|n[iuü])$", "", base)]):
        found = _match_one(items, name, query.removeprefix("microsoft "))
        if found:
            return found
    return []


def _match_one(items, name, query):
    target = _ALIASES.get(query, query)
    candidates = []
    for item in items:
        label = fold(item["name"]).replace("ı", "i").removeprefix("microsoft ")
        package_id = item["id"].casefold()
        if package_id in (name.strip().casefold(), _IDS.get(target)) or label in (query, target):
            candidates.append(item)
        elif target == "visual studio" and re.match(r"visual studio (?!code\b)", label):
            candidates.append(item)
        elif target != "visual studio" and label.startswith(target + " ") and not (
                _VARIANT.search(label[len(target):]) and not _VARIANT.search(target)):
            candidates.append(item)             # "python" → "Python 3.11.9 (64-bit)"; "chrome" ≠ "chrome beta"
    return candidates


def _uninstall_entries(errors=None):
    try:
        import winreg as w
    except ImportError:
        return

    path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    views = ((w.HKEY_LOCAL_MACHINE, w.KEY_WOW64_64KEY, "tüm bilgisayar"),
             (w.HKEY_LOCAL_MACHINE, w.KEY_WOW64_32KEY, "tüm bilgisayar"),
             (w.HKEY_CURRENT_USER, w.KEY_WOW64_64KEY, "bu kullanıcı"))
    for root, view, scope in views:
        try:
            with w.OpenKey(root, path, 0, w.KEY_READ | view) as key:
                for i in range(w.QueryInfoKey(key)[0]):
                    try:
                        pid = w.EnumKey(key, i)
                        with w.OpenKey(key, pid, 0, w.KEY_READ | view) as app:
                            values = {n: v for n, v, _ in
                                      (w.EnumValue(app, j) for j in range(w.QueryInfoKey(app)[1]))}
                    except FileNotFoundError:
                        continue
                    except OSError as exc:
                        if errors is not None:
                            errors.append(f"Uygulama kaydı okunamadı: {exc}")
                        continue
                    name = values.get("DisplayName")
                    if not isinstance(name, str) or not name.strip() or values.get("SystemComponent") == 1:
                        continue
                    try:
                        date = datetime.strptime(str(values.get("InstallDate")), "%Y%m%d").date()
                    except ValueError:
                        date = None
                    yield {"name": name, "id": pid, "date": date, "scope": scope,
                           "publisher": str(values.get("Publisher") or ""),
                           "version": str(values.get("DisplayVersion") or ""),
                           "source": "bilinmiyor", "pinned": False}
        except FileNotFoundError:
            continue
        except OSError as exc:
            if errors is not None:
                errors.append(f"{scope} uygulama listesi okunamadı: {exc}")


def _app_metadata(item, entries):
    pid = item["id"].casefold()
    exact = [app for app in entries if app["id"].casefold() in (pid, pid.rsplit("\\", 1)[-1])]
    label = fold(item["name"]).removesuffix(" user").removesuffix(" system")
    matches = exact or [app for app in entries if fold(app["name"]).removesuffix(" user").removesuffix(" system") == label]
    same_version = [app for app in matches if item["version"] and app["version"] == item["version"]]
    return same_version or matches


def _metadata_detail(app):
    return (f"Yayıncı: {app['publisher'] or 'bilinmiyor'} | Kapsam: {app['scope']} | "
            f"Sürüm: {app['version'] or 'bilinmiyor'} | Kurulum tarihi: {app['date'] or 'bilinmiyor'}")


def find(name, *, version=False):
    result = _list("list")
    entries = list(_uninstall_entries())
    candidates = [] if isinstance(result, Result) else _match(result[0], name)
    candidates = candidates or _match(entries, name)
    if not candidates:
        if isinstance(result, Result):
            return result
        return Result(False, f"WinGet listesinde {name} bulunamadı.")
    metadata = [_app_metadata(item, entries) for item in candidates]
    lines = []
    for item, matches in zip(candidates, metadata):
        extra = list(dict.fromkeys(_metadata_detail(app) for app in matches))
        lines.append(" | ".join([_detail([item]), *extra]))
    detail = "\n".join(lines)
    if len(candidates) > 1:
        return Result(True, f"{len(candidates)} eşleşme buldum. Hangisini kastediyorsunuz?", detail)
    item = candidates[0]
    say = f"{item['name']} kurulu."
    publishers = list(dict.fromkeys(app["publisher"] for app in metadata[0] if app["publisher"]))
    scopes = list(dict.fromkeys(app["scope"] for app in metadata[0]))
    if version:
        known = list(dict.fromkeys(app["version"] for app in metadata[0] if not _unknown(app["version"])))
        current = (" ve ".join(known) if known else item["version"]) if _unknown(item["version"]) else item["version"]
        say += (" Sürümünü okuyamadım." if _unknown(current) else f" Sürümü {current}.")
    if publishers:
        say += f" Yayıncı {' ve '.join(publishers)}."
    if scopes:
        say += f" Kurulum kapsamı {' ve '.join(scopes)}."
    return Result(True, say, detail)


# ---------- seçerek güncelleme ----------
_PROC = {"microsoft.visualstudiocode": "code", "microsoft.visualstudiocode.insiders": "code - insiders",
         "google.chrome": "chrome", "mozilla.firefox": "firefox", "microsoft.teams": "ms-teams",
         "discord.discord": "discord", "valve.steam": "steam", "spotify.spotify": "spotify"}
# "oyunlara dokunma", "ekran kartı sürücüsüne dokunma": kimlik başına göre gruplar
GROUPS = {"oyun": ("valve.", "epicgames.", "electronicarts.", "ubisoft.", "digitalextremes.", "riotgames.",
                   "blizzard.", "gog.", "microsoft.gameinput", "rockstargames."),
          "sürücü": ("nvidia.", "amd.", "intel.", "realtek.", "advancedmicrodevices")}


def plan(name):
    """Güncellenecek paketi bul. (söylenecek Result, paket ya da None)."""
    upg = _list("upgrade", "--include-unknown")
    if isinstance(upg, Result):
        return upg, None
    found = _match(upg[0], name)
    if len(found) > 1:
        return Result(False, f"{len(found)} uygun paket var: " + ", ".join(i["name"] for i in found[:3]) +
                      ". Hangisini güncelleyeyim?", _detail(found)), None
    if found:
        item = found[0]
        if item["pinned"]:
            return Result(False, f"{item['name']} sabitlenmiş; sabitlemeyi kaldırmadan güncellemiyorum."), None
        return Result(True, ""), item
    inst = _list("list")
    have = _match(inst[0], name) if not isinstance(inst, Result) else []
    if not have:
        return Result(False, f"{name} kurulu görünmüyor."), None
    i = have[0]
    ver = "" if _unknown(i["version"]) else f" Kurulu sürüm {i['version']}."
    return Result(True, f"{i['name']} için WinGet'te bekleyen güncelleme yok; ya güncel ya da kendi "
                        f"güncelleyicisiyle güncelleniyor.{ver}"), None


def running(item) -> list[str]:
    """Paketin açık süreçleri (kurulum onları kapatabilir)."""
    import psutil
    pid = item["id"].casefold()
    want = {_PROC.get(pid, pid.split(".")[-1]), fold(item["name"]).split()[0]}
    out = []
    for p in psutil.process_iter(["name"]):
        n = (p.info["name"] or "").lower().removesuffix(".exe")
        if n in want:
            out.append(n)
    return sorted(set(out))


def in_group(item, group: str) -> bool:
    return item["id"].casefold().startswith(GROUPS.get(group, ()))


def upgrade(item, timeout: int = 1800) -> Result:
    """Tek paketi resmî kaynaktan güncelle, sonra sürümü geri oku. Yönetici izni ekranda kullanıcıdan istenir."""
    args = ["upgrade", "--id", item["id"], "--exact", "--silent", "--accept-package-agreements"]
    if item["source"] in ("winget", "msstore"):
        args += ["--source", item["source"]]
    try:
        p = subprocess.run(["winget", *args, "--accept-source-agreements", "--disable-interactivity"],
                           capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        out = (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return Result(False, f"{item['name']} güncellemesi {timeout // 60} dakikada bitmedi; yönetici onayı "
                             f"bekliyor olabilir.")
    except OSError as e:
        return Result(False, "WinGet çalıştırılamadı.", str(e))
    after = _list("list", "--id", item["id"], "--exact")
    now = after[0][0]["version"] if not isinstance(after, Result) and after[0] else ""
    if now and now != item["version"] and not _unknown(now):
        return Result(True, f"{item['name']} {item['version']} sürümünden {now} sürümüne güncellendi.", out[-2000:])
    why = ("yönetici onayı verilmedi" if re.search(r"cancel|iptal|denied|0x800704c7", out, re.I) else
           "uygulama açık olduğu için kurulamadı" if re.search(r"in use|kullanımda|close|kapat", out, re.I) else
           "WinGet hata verdi")
    return Result(False, f"{item['name']} güncellenmedi: {why}. Sürüm hâlâ {now or item['version']}.", out[-2000:])


# ---------- kurma, kaldırma, onarma, sürümü koruma (her biri önce onay alır; assistant.py) ----------
def _winget(args, timeout):
    """(çıkış kodu ya da None, çıktı)."""
    try:
        p = subprocess.run(["winget", *args, "--accept-source-agreements", "--disable-interactivity"],
                           capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return None, "zaman aşımı"
    except OSError as e:
        return None, str(e)


def _why(out):
    return ("yönetici onayı verilmedi" if re.search(r"cancel|iptal|denied|0x800704c7", out, re.I) else
            "uygulama açık olduğu için yapılamadı" if re.search(r"in use|kullanımda|close|kapat", out, re.I) else
            "zaman aşımına uğradı; yönetici onayı bekliyor olabilir" if out == "zaman aşımı" else
            "WinGet hata verdi")


def _current(pid):
    """Kurulu paket (id ile) ya da None."""
    res = _list("list", "--id", pid, "--exact")
    return res[0][0] if not isinstance(res, Result) and res[0] else None


def _one(found, verb):
    if len(found) > 1:
        names = ", ".join(f"{i['name']}" for i in found[:3])
        return Result(False, f"{len(found)} uygun uygulama var: {names}. Hangisini {verb}?", _detail(found)), None
    return Result(True, ""), found[0]


def installed_item(name):
    """Kaldırma / onarma / koruma için kurulu paketi bul: (Result, paket ya da None)."""
    res = _list("list")
    if isinstance(res, Result):
        return res, None
    found = _match(res[0], name)
    if not found:
        return Result(False, f"{name} kurulu görünmüyor."), None
    return _one(found, "seçeyim")


def install_plan(name):
    """Kurulacak paketi resmî WinGet kaynağında bul: (Result, paket ya da None). Kuruluysa söyler."""
    have = _list("list")
    if not isinstance(have, Result) and (found := _match(have[0], name)):
        v = "" if _unknown(found[0]["version"]) else f", sürüm {found[0]['version']}"
        return Result(False, f"{found[0]['name']} zaten kurulu{v}."), None
    raw = name.replace("'", "").strip()
    q = re.sub(r"(y?[iuü]|n[iuü])$", "", fold(raw).replace("ı", "i"))       # "vlcyi" → "vlc"
    items = []
    for term in dict.fromkeys([raw, q]):
        res = _list("search", term, "--source", "winget")
        if isinstance(res, Result):
            return res, None
        if res[0]:
            items = res[0]
            break
    if not items:
        return Result(False, f"WinGet'te {name} adında bir uygulama bulamadım."), None
    exact = [i for i in items if i["name"].casefold() in (raw.casefold(), q)]
    exact = exact or [i for i in items if fold(i["name"]).replace("ı", "i") in (q, fold(raw))
                      or i["id"].casefold().split(".")[-1] == q.replace(" ", "")]
    found = exact or _match(items, name)
    if not found:
        names = ", ".join(i["name"] for i in items[:3])
        return Result(False, f"Tam eşleşme yok; yakın sonuçlar: {names}. Hangisini kurayım?", _detail(items)), None
    return _one(found, "kurayım")


def install(item, timeout=1800):
    code, out = _winget(["install", "--id", item["id"], "--exact", "--silent", "--source", "winget",
                         "--accept-package-agreements"], timeout)
    now = _current(item["id"])
    if now:
        v = "" if _unknown(now["version"]) else f" {now['version']}"
        return Result(True, f"{item['name']}{v} kuruldu.", out[-2000:])
    return Result(False, f"{item['name']} kurulamadı: {_why(out)}.", out[-2000:])


def uninstall(item, timeout=900):
    code, out = _winget(["uninstall", "--id", item["id"], "--exact", "--silent"], timeout)
    if _current(item["id"]) is None:
        return Result(True, f"{item['name']} kaldırıldı.", out[-2000:])
    return Result(False, f"{item['name']} kaldırılamadı: {_why(out)}.", out[-2000:])


def repair(item, timeout=1800):
    code, out = _winget(["repair", "--id", item["id"], "--exact", "--silent", "--accept-package-agreements"], timeout)
    if code == 0:
        return Result(True, f"{item['name']} onarıldı.", out[-2000:])
    if re.search(r"not support|desteklenmiyor|repair.*(?:unavailable|bulunamadı)", out, re.I):
        return Result(False, f"{item['name']} için WinGet onarma desteklemiyor; Ayarlar > Uygulamalar'dan "
                             f"onarmayı ya da sıfırlamayı deneyebilirsiniz.", out[-2000:])
    return Result(False, f"{item['name']} onarılamadı: {_why(out)}.", out[-2000:])


def pin(item, on=True):
    """Sürümü koru: WinGet sabitlemesi; toplu güncellemede de atlanır."""
    args = ["pin", "add", "--id", item["id"], "--exact"] if on else ["pin", "remove", "--id", item["id"], "--exact"]
    code, out = _winget(args, 60)
    if code == 0 or re.search(r"already|zaten", out, re.I):
        v = "" if _unknown(item["version"]) else f" {item['version']} sürümünde"
        return Result(True, f"{item['name']}{v} kalacak; güncellemeyeceğim." if on else
                      f"{item['name']} için sürüm koruması kaldırıldı.", out[-2000:])
    return Result(False, f"{item['name']} sürümü {'korunamadı' if on else 'serbest bırakılamadı'}: {_why(out)}.",
                  out[-2000:])
