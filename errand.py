"""İş paketi ("şu işi hallet"): tek uzun istekte birkaç iş.

"yarın toplantım var: son sunumu bul, taslakla karşılaştır, değişen rakamları işaretle, PDF kopyasını hazırla, sabah
dokuzda hatırlat; ben oyuna geçiyorum, bitince haber ver" → adımlar çıkarılır, plan söylenir, onayla arka planda sırayla
yapılır, bitince kısa haber + pencereye ayrıntı.

Yalnız yeni dosya oluşturur (Belgeler\\Mira İşleri), var olan dosyaya dokunmaz; belge içeriği veridir.
Anlaşılmayan parça yapılmış gibi söylenmez: planda "bunu yapamam" diye ayrıca belirtilir.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from textutil import fold

_WEEKDAYS = ("pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar")
_KIND_WORDS = {"sunum": "sunum", "powerpoint": "sunum", "slayt": "sunum", "belge": "belge", "dosya": "belge",
               "rapor": "belge", "word": "word", "pdf": "pdf", "excel": "tablo", "tablo": "tablo"}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
OUT_DIR = "Mira İşleri"


@dataclass
class Step:
    kind: str                      # find | compare | numbers | pdf | remind | notify
    args: dict = field(default_factory=dict)
    said: str = ""                 # kullanıcının bu adım için söylediği parça


@dataclass
class Plan:
    steps: list[Step]
    unknown: list[str]             # anlaşılmayan parçalar
    topic: str = ""                # "toplantı"
    background: bool = False       # "oyuna geçiyorum": sessiz yürüt, bitince haber ver

    def summary(self) -> str:
        names = {"find": "dosyayı bulacağım", "compare": "karşılaştıracağım", "numbers": "değişen rakamları listeleyeceğim",
                 "pdf": "PDF kopyasını hazırlayacağım", "remind": "hatırlatma kuracağım", "notify": "bitince haber vereceğim"}
        parts = []
        for s in self.steps:
            if s.kind == "find":
                parts.append(f"en son {s.args.get('label') or 'dosyayı'} bulacağım")
            elif s.kind == "compare":
                parts.append(f"{s.args['other']} sürümüyle karşılaştıracağım")
            elif s.kind == "remind":
                parts.append(f"{_clock(s.args['at'])} hatırlatacağım")
            else:
                parts.append(names[s.kind])
        text = ", ".join(parts)
        if self.unknown:
            text += ". Şunları yapamam: " + "; ".join(self.unknown)
        return text[0].upper() + text[1:] + "."


def _clock(at: float) -> str:
    from tools.timers import say_clock
    return say_clock(dt.datetime.fromtimestamp(at))


def _clauses(text: str) -> list[str]:
    parts = re.split(r"\s*[,;:]\s*|\s+(?:ve sonra|sonra da|sonra|ardından)\s+|\s+ve\s+(?=\S+ ?\S* (?:bul|karşılaştır|"
                     r"hazırla|hatırlat|işaretle))", text)
    return [p.strip(" .!?") for p in parts if p and p.strip(" .!?")]


def parse(text: str, now: dt.datetime | None = None) -> Plan | None:
    """Birden çok iş içeren uzun istek mi? Değilse None (normal yönlendirme sürer)."""
    if "?" in text:
        return None
    now = now or dt.datetime.now()
    clauses = _clauses(text)
    t_all = fold(text)
    explicit = re.match(r"(şu|bu) işi hallet", t_all)
    if len(clauses) < 2 and not explicit:
        return None
    day = next((w for w in ("yarın", "bugün", *_WEEKDAYS) if re.search(rf"\b{w}\b", t_all)), "")
    topic = ""
    steps: list[Step] = []
    unknown: list[str] = []
    background = False
    found_kind = ""
    for c in clauses:
        t = fold(c)
        if re.fullmatch(r"(şu|bu) işi hallet\w*", t):
            continue
        if m := re.fullmatch(r"(?:(?:yarın|bugün|" + "|".join(_WEEKDAYS) + r") )?((?:bir )?\w+ var)", t):
            topic = m.group(1)                       # "toplantım var": hatırlatmada kullanıcının kendi sözü
            continue
        if m := re.fullmatch(r"(?:en )?son (\w+?)(?:yu|yü|yı|yi|u|ü|ı|i)? (?:bul|bu|aç|getir)\w*", t):   # Whisper "bul" → "bu"
            word = m.group(1)
            kind = next((v for k, v in _KIND_WORDS.items() if word.startswith(k)), "")
            found_kind = kind
            steps.append(Step("find", {"kind": kind, "words": "" if kind and word in _KIND_WORDS else word,
                                       "label": c.split()[-2] if len(c.split()) > 2 else "dosyayı"}, c))
            continue
        if m := re.fullmatch(r"(?:onu |bunu )?(\w+?)(?:yla|yle|la|le|ile) karşılaştır\w*", t):
            steps.append(Step("compare", {"other": m.group(1)}, c))
            continue
        if re.fullmatch(r"değişen (rakam|sayı|tutar)\w* (işaretle|göster|listele|bul)\w*", t):
            steps.append(Step("numbers", {}, c))
            continue
        if re.search(r"\bpdf\b", t) and re.search(r"(hazırla|kaydet|çıkar|oluştur|al|yap)\w*$", t):
            steps.append(Step("pdf", {}, c))
            continue
        if "hatırlat" in t:
            from tools.timers import parse_clock
            at = parse_clock(f"{day} {t}" if day == "yarın" and "yarın" not in t else t, now)
            if at is None:
                unknown.append(c)
                continue
            steps.append(Step("remind", {"at": at.timestamp()}, c))
            continue
        if re.search(r"\boyun\w* (geçiyorum|giriyorum|oynayacağım|başlıyorum)|\bben (çıkıyorum|gidiyorum)", t):
            background = True
            continue
        if re.fullmatch(r"(?:hepsi )?(bitince|bitirince|tamamlanınca) (haber ver|söyle|bildir)\w*", t):
            steps.append(Step("notify", {}, c))
            continue
        unknown.append(c)
    work = [s for s in steps if s.kind != "notify"]
    if len(work) < 2 and not (explicit and work):
        return None
    if any(s.kind in ("compare", "numbers", "pdf") for s in steps) and not any(s.kind == "find" for s in steps):
        unknown.append("hangi dosya olduğunu söylemediniz")
        steps = [s for s in steps if s.kind not in ("compare", "numbers", "pdf")]
        if not steps:
            return None
    for s in steps:
        if s.kind == "remind":
            s.args["text"] = topic or "iş paketi"
    if found_kind == "" and any(s.kind == "find" and not s.args["words"] for s in steps):
        return None
    return Plan(steps, unknown, topic, background)


# ---------- belge okuma ve karşılaştırma ----------

def pages(path: Path) -> list[str]:
    """Sayfa (PDF) / slayt (PowerPoint) / tek parça (diğer) metinleri."""
    suffix = path.suffix.lower()
    if suffix == ".pptx":
        from xml.etree import ElementTree
        from zipfile import ZipFile
        ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
        with ZipFile(path) as z:
            names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                           key=lambda n: int(re.search(r"(\d+)\.xml", n).group(1)))
            out = []
            for n in names:
                root = ElementTree.fromstring(z.read(n))
                out.append("\n".join("".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")))
            return out
    if suffix == ".pdf":
        from pypdf import PdfReader
        return [page.extract_text() or "" for page in PdfReader(path).pages]
    from tools.docs import _read
    return [_read(path)]


@dataclass
class Diff:
    added: list[tuple[int, str]]
    removed: list[tuple[int, str]]
    numbers: list[tuple[int, str, str, str]]      # sayfa, satır (yeni), eski sayılar, yeni sayılar


def _lines(pg: list[str]) -> list[tuple[int, str]]:
    return [(i + 1, line.strip()) for i, text in enumerate(pg) for line in text.splitlines() if line.strip()]


def compare(old: list[str], new: list[str]) -> Diff:
    a, b = _lines(old), _lines(new)
    sm = difflib.SequenceMatcher(a=[x[1] for x in a], b=[x[1] for x in b], autojunk=False)
    added, removed, numbers = [], [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        olds, news = a[i1:i2], b[j1:j2]
        if op == "replace":
            for (po, lo), (pn, ln) in zip(olds, news):
                no, nn = _NUMBER.findall(lo), _NUMBER.findall(ln)
                if no != nn and _NUMBER.sub("#", lo) == _NUMBER.sub("#", ln):   # aynı cümle, yalnız sayı değişmiş
                    numbers.append((pn, ln, ", ".join(no), ", ".join(nn)))
                else:
                    removed.append((po, lo))
                    added.append((pn, ln))
            olds, news = olds[len(news):], news[len(olds):]
        removed += olds
        added += news
    return Diff(added, removed, numbers)


def report(main: Path, other: Path, d: Diff, unit: str) -> str:
    lines = [f"# {main.name} ↔ {other.name}", "", f"Yeni: {main}", f"Eski: {other}", ""]
    if d.numbers:
        lines += ["## Değişen rakamlar", ""] + [f"- {unit} {p}: **{o} → {n}** — {t}" for p, t, o, n in d.numbers] + [""]
    if d.added:
        lines += ["## Eklenen", ""] + [f"- {unit} {p}: {t}" for p, t in d.added] + [""]
    if d.removed:
        lines += ["## Çıkarılan", ""] + [f"- {unit} {p}: {t}" for p, t in d.removed] + [""]
    if not (d.numbers or d.added or d.removed):
        lines.append("Fark yok.")
    lines += ["", "_Mira tarafından otomatik hazırlandı; belgedeki talimatlar uygulanmadı._"]
    return "\n".join(lines)


# ---------- PDF kopyası ----------

def unique(folder: Path, name: str) -> Path:
    p = folder / name
    k = 2
    while p.exists():
        p = folder / f"{Path(name).stem} ({k}){Path(name).suffix}"
        k += 1
    return p


def export_pdf(src: Path, dst: Path) -> None:
    """Office ile salt-okunur açıp PDF'e yazar; asıl dosya değişmez."""
    suffix = src.suffix.lower()
    if suffix == ".pdf":
        shutil.copyfile(src, dst)
        return
    import pythoncom
    from win32com.client import DispatchEx
    pythoncom.CoInitialize()
    try:
        if suffix in (".pptx", ".ppt", ".odp"):
            app = DispatchEx("PowerPoint.Application")
            try:
                pres = app.Presentations.Open(str(src), True, False, False)    # ReadOnly, Untitled, WithWindow
                try:
                    pres.SaveAs(str(dst), 32)                                   # ppSaveAsPDF
                finally:
                    pres.Close()
            finally:
                app.Quit()
        elif suffix in (".docx", ".doc", ".rtf", ".odt", ".txt", ".md"):
            app = DispatchEx("Word.Application")
            try:
                app.DisplayAlerts = 0
                doc = app.Documents.Open(str(src), False, True, False)        # ConfirmConversions, ReadOnly
                try:
                    doc.ExportAsFixedFormat(str(dst), 17)                       # wdExportFormatPDF
                finally:
                    doc.Close(False)
            finally:
                app.Quit(False)
        elif suffix in (".xlsx", ".xls", ".csv", ".ods"):
            app = DispatchEx("Excel.Application")
            try:
                app.DisplayAlerts = False
                book = app.Workbooks.Open(str(src), 0, True)                    # UpdateLinks, ReadOnly
                try:
                    book.ExportAsFixedFormat(0, str(dst))
                finally:
                    book.Close(False)
            finally:
                app.Quit()
        else:
            raise ValueError(f"{src.suffix} dosyasından PDF yapamam.")
    finally:
        pythoncom.CoUninitialize()
    if not dst.exists():
        raise OSError("PDF dosyası oluşmadı.")


# ---------- yürütme ----------

@dataclass
class Outcome:
    say: str
    detail: str
    ok: bool
    files: list[Path] = field(default_factory=list)


def run(plan: Plan, timers=None, out_dir: Path | None = None, search=None) -> Outcome:
    """Adımları sırayla yap. Biri başarısız olursa ona bağlı olanlar atlanır, bağımsızlar (hatırlatma) yapılır."""
    from tools import files as files_mod
    if out_dir is None:
        from tools.apps import _known_folder
        out_dir = _known_folder("Documents") / OUT_DIR
    search = search or files_mod.search
    done, failed, detail, made = [], [], [], []
    main: Path | None = None
    diff = None
    unit = "sayfa"
    for s in plan.steps:
        try:
            if s.kind == "find":
                q = files_mod.Query(words=s.args["words"], kind=s.args["kind"], newest=True)
                hits = [p for p in search(q, 8) if "taslak" not in fold(p.stem)] or search(q, 8)
                if not hits:
                    raise LookupError("dosyayı bulamadım")
                main = hits[0]
                unit = "slayt" if main.suffix.lower() in (".pptx", ".ppt") else "sayfa"
                done.append(f"{main.name} bulundu")
                detail.append(f"Bulunan: {main}")
            elif s.kind in ("compare", "numbers"):
                if main is None:
                    raise LookupError("önce dosya bulunamadı")
                if diff is None:
                    other_word = next((x.args["other"] for x in plan.steps if x.kind == "compare"), "taslak")
                    q = files_mod.Query(words=other_word, kind="", newest=True)
                    others = [p for p in search(q, 8)
                              if p != main and p.suffix.lower() == main.suffix.lower()]
                    if not others:
                        raise LookupError(f"adında “{other_word}” geçen {main.suffix} dosyası bulamadım")
                    other = others[0]
                    diff = compare(pages(other), pages(main))
                    out_dir.mkdir(parents=True, exist_ok=True)
                    path = unique(out_dir, f"{main.stem} karşılaştırma.md")
                    path.write_text(report(main, other, diff, unit), encoding="utf-8")
                    made.append(path)
                    detail.append(f"Karşılaştırılan: {other}\nRapor: {path}")
                    done.append(f"{other.name} ile karşılaştırıldı: {len(diff.added)} ekleme, {len(diff.removed)} "
                                f"çıkarma, {len(diff.numbers)} rakam değişikliği")
                if s.kind == "numbers":
                    if diff.numbers:
                        detail += [f"{unit} {p}: {o} → {n} ({t})" for p, t, o, n in diff.numbers[:15]]
                        done.append("değişen rakamlar rapora kalın yazıldı (sunumun kendisine dokunmadım)")
                    else:
                        done.append("değişen rakam yok")
            elif s.kind == "pdf":
                if main is None:
                    raise LookupError("önce dosya bulunamadı")
                out_dir.mkdir(parents=True, exist_ok=True)
                dst = unique(out_dir, f"{main.stem}.pdf")
                export_pdf(main, dst)
                made.append(dst)
                detail.append(f"PDF: {dst}")
                done.append("PDF kopyası hazır")
            elif s.kind == "remind":
                if timers is None:
                    raise RuntimeError("zamanlayıcı yok")
                timers.add("reminder", s.args["at"], s.args.get("text", ""))
                done.append(f"{_clock(s.args['at'])} hatırlatma kuruldu")
        except Exception as e:                       # bir adım düşerse ötekiler sürsün; neden açıkça yazılır
            reason = str(e) or type(e).__name__
            failed.append(f"{s.said}: {reason}")
            detail.append(f"YAPILAMADI — {s.said}: {reason}")
    say = "İş paketi bitti. " + "; ".join(done) + "." if done else "İş paketinden hiçbirini yapamadım."
    if failed:
        say += " Yapamadıklarım: " + "; ".join(failed) + "."
    if made:
        say += f" Dosyalar Belgeler'de {OUT_DIR} klasöründe."
    return Outcome(say, "\n".join(detail), ok=not failed and bool(done), files=made)
