"""Belgelerin metin ve sayı farklarını yerel olarak çıkarır."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path

from tools import Result, docs

_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)*")
_TOKEN = re.compile(rf"{_NUMBER.pattern}|\w+|[^\w\s]")


def _label(unit: str) -> str:
    heading, sep, _ = unit.partition(":")
    return heading.strip() if sep and re.fullmatch(r"[^\d:]{1,60}", heading) else ""


def _units(path: Path) -> list[tuple[str, int | None]]:
    pdf = path.suffix.lower() == ".pdf"
    pages = docs.read_pdf_pages(path) if pdf else [docs._read(path)]
    return [(unit, page if pdf else None)
            for page, content in enumerate(pages, 1)
            for part in re.split(r"\n+|(?<=[.!?]) +", content)
            if (unit := " ".join(part.split()))]


def _number(raw: str) -> str:
    if "." in raw and "," in raw and raw.rfind(".") > raw.rfind(","):
        return raw.translate(str.maketrans(".,", ",."))
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+", raw):
        return raw
    if raw.count(".") == 1 and "," not in raw:
        return raw.replace(".", ",")
    return raw


def _location(before: int | None, after: int | None) -> str:
    if before is not None and after is not None and before != after:
        return f" (sayfa {before} → {after})"
    page = after if after is not None else before
    return f" (sayfa {page})" if page is not None else ""


def _numbers(before: str, after: str) -> list[tuple[str, str]]:
    old, new = _TOKEN.findall(before), _TOKEN.findall(after)
    rows = []
    for kind, i, j, k, l in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if kind != "replace":
            continue
        left = [_number(t) for t in old[i:j] if _NUMBER.fullmatch(t)]
        right = [_number(t) for t in new[k:l] if _NUMBER.fullmatch(t)]
        if len(left) == len(right):
            rows.extend((a, b) for a, b in zip(left, right) if a != b)
    return rows


def _changes(old: list[str], new: list[str]):
    """Başlığı veya sayı dışındaki metni ortak olan bölümleri eşleştir."""
    def mask(parts):
        return [(label, "") if (label := _label(part)) else ("", _NUMBER.sub("#", part)) for part in parts]

    for kind, i, j, k, l in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        if kind == "replace":
            pairs = SequenceMatcher(None, mask(old[i:j]), mask(new[k:l]), autojunk=False).get_opcodes()
        else:
            pairs = [(kind, 0, j - i, 0, l - k)]
        for _, a, b, c, d in pairs:
            if b - a == d - c:
                yield from zip(range(i + a, i + b), range(k + c, k + d))
            else:
                yield from ((index, None) for index in range(i + a, i + b))
                yield from ((None, index) for index in range(k + c, k + d))


def compare(before: Path, after: Path) -> Result:
    if before == after:
        return Result(False, "Karşılaştırmak için iki farklı belge seçin.")
    if any(path.suffix.lower() not in docs.SUMMARY_SUFFIXES for path in (before, after)):
        return Result(False, "Bu belge türünü karşılaştıramıyorum.")
    try:
        old, new = _units(before), _units(after)
    except ImportError:
        return Result(False, "PDF okumak için pypdf gerekiyor.")
    except Exception as exc:
        return Result(False, "Belgeleri okuyamadım.", str(exc))
    if any(path.suffix.lower() == ".pdf" and not units for path, units in ((before, old), (after, new))):
        return Result(False, "PDF'lerden birinde okunabilir metin bulamadım.")

    changes = []
    numbers = []
    for i, j in _changes([unit for unit, _ in old], [unit for unit, _ in new]):
        a, p = old[i] if i is not None else ("", None)
        b, q = new[j] if j is not None else ("", None)
        location = _location(p, q)
        if i is None:
            changes.append(f"Eklendi{location}\n  + {b}")
        elif j is None:
            changes.append(f"Silindi{location}\n  − {a}")
        else:
            changes.append(f"Değişti{location}\n  − {a}\n  + {b}")
            label = _label(b)
            prefix = f"{label}: " if label and label == _label(a) else ""
            numbers.extend((left, right, f"{prefix}{left} → {right}{location}" +
                            ("" if prefix else f" | {b}")) for left, right in _numbers(a, b))

    if not changes:
        say = "Metinlerde değişiklik bulamadım."
    elif numbers:
        left, right, _ = numbers[0]
        say = f"{len(changes)} değişiklik var, {len(numbers)} sayı değişmiş. İlk sayı {left} iken {right} olmuş."
    else:
        say = f"{len(changes)} değişiklik var. Değişen sayı bulamadım."
    detail = [f"Önceki belge: {before}", f"Yeni belge: {after}", "", say, *changes]
    if numbers:
        detail.extend(("", "Değişen sayılar"))
        detail.extend(line for _, _, line in numbers)
    return Result(True, say, "\n".join(detail))


def save(before: Path, after: Path, detail: str) -> Path:
    from tools.apps import _known_folder

    folder = _known_folder("Documents") / "Mira Karşılaştırmalar"
    name = f"{before.stem[:100]} - {after.stem[:100]}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.md"
    with path.open("x", encoding="utf-8") as stream:
        stream.write("# Belge karşılaştırması\n\n")
        stream.write("\n".join(f"    {line}" for line in detail.splitlines()) + "\n")
    return path
