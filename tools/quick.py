"""Anında, yerel cevaplar: hesap, birim çevirme, kaç gün kaldı, yazı tura / zar / sayı. Sohbet modeline gitmez."""
from __future__ import annotations

import ast
import datetime as dt
import operator
import random
import re

from tools import Result
from tools.timers import words_to_digits

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod}
_WORDS = [(r"\bçarpı\b|\bkere\b|\bx\b|×", "*"), (r"\bbölü\b|÷", "/"), (r"\bartı\b", "+"), (r"\beksi\b", "-"),
          (r"\bmod\b", "%"), (r"\büzeri\b|\büssü\b", "**"), (r"\bkaresi\b", "**2"), (r"\bküpü\b", "**3")]
CALC = re.compile(r"^(?:hesapla\s*)?([\d\s.,+\-*/x×÷()%]+|.*\b(?:çarpı|bölü|artı|eksi|kere|karesi|küpü|üzeri)\b.*?)"
                  r"(?:\s*(?:kaç(?: eder| yapar)?|ne(?: eder| yapar)?|eder|yapar|hesapla|=))?\s*\??$")
PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)['’]?(?:n[ıiuü]n|[ıiuü]n)? yüzde (\d+(?:[.,]\d+)?)['’]?(?:s[ıiuü]|[ıiuü])?|"
                     r"yüzde (\d+(?:[.,]\d+)?)['’]?(?:s[ıiuü]|[ıiuü])? (\d+(?:[.,]\d+)?)['’]?(?:n[ıiuü]n|[ıiuü]n)?")

_UNITS = {  # birim → (tür, temel birime katsayı)
    "kilometre": ("uzunluk", 1000), "km": ("uzunluk", 1000), "metre": ("uzunluk", 1), "santimetre": ("uzunluk", .01),
    "santim": ("uzunluk", .01), "cm": ("uzunluk", .01), "milimetre": ("uzunluk", .001), "mil": ("uzunluk", 1609.344),
    "inç": ("uzunluk", .0254), "inch": ("uzunluk", .0254), "fit": ("uzunluk", .3048), "feet": ("uzunluk", .3048),
    "yarda": ("uzunluk", .9144),
    "kilogram": ("kütle", 1), "kilo": ("kütle", 1), "kg": ("kütle", 1), "gram": ("kütle", .001), "ton": ("kütle", 1000),
    "pound": ("kütle", .45359237), "libre": ("kütle", .45359237), "ons": ("kütle", .028349523),
    "litre": ("hacim", 1), "mililitre": ("hacim", .001), "galon": ("hacim", 3.785411784),
    "saniye": ("süre", 1), "dakika": ("süre", 60), "saat": ("süre", 3600), "gün": ("süre", 86400),
    "hafta": ("süre", 604800),
    "megabayt": ("veri", 1), "mb": ("veri", 1), "gigabayt": ("veri", 1024), "gb": ("veri", 1024),
    "terabayt": ("veri", 1024 ** 2), "tb": ("veri", 1024 ** 2), "kilobayt": ("veri", 1 / 1024), "kb": ("veri", 1 / 1024),
}
_TEMP = {"santigrat": "C", "selsiyus": "C", "derece": "C", "fahrenhayt": "F", "fahrenheit": "F", "kelvin": "K"}
_U = "|".join(sorted([*_UNITS, *_TEMP], key=len, reverse=True))
CONVERT = re.compile(rf"(\d+(?:[.,]\d+)?) ({_U})\w*['’]?\s*(?:kaç|ne kadar|kaç tane)? ?({_U})\w*")

_MONTHS = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım",
           "aralık"]
_FIXED = {"yılbaşı": (1, 1), "yeni yıl": (1, 1), "sevgililer günü": (2, 14), "cumhuriyet bayramı": (10, 29),
          "23 nisan": (4, 23), "19 mayıs": (5, 19), "30 ağustos": (8, 30), "1 mayıs": (5, 1)}
COUNTDOWN = re.compile(rf"(?:({'|'.join(_FIXED)})\w*|(\d{{1,2}}) ({'|'.join(_MONTHS)})\w*).*\bkaç gün|"
                       rf"\bkaç gün (?:kaldı|var)\b.*?(?:({'|'.join(_FIXED)})\w*|(\d{{1,2}}) ({'|'.join(_MONTHS)})\w*)")


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _say(x: float) -> str:
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", ".")
    s = f"{x:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("üs çok büyük")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("desteklenmeyen ifade")


def expression(text: str) -> str | None:
    """Konuşma dilindeki işlemi Python ifadesine çevir; işlem değilse None."""
    t = words_to_digits(text.lower()).strip(" ?.!")
    t = re.sub(r"^hesapla\s*|\s*(kaç eder|kaç yapar|ne eder|ne yapar|kaç|eder|yapar|hesapla|=)$", "", t).strip()
    for pat, sym in _WORDS:
        t = re.sub(pat, f" {sym} ", t)
    t = re.sub(r"(\d)\.(\d{3})\b", r"\1\2", t)                                    # 1.000 → 1000
    t = t.replace(",", ".")
    if not re.fullmatch(r"[\d\s.+\-*/%()]+", t) or not re.search(r"\d\s*[-+*/%]\s*[\d(]|\*\*", t):
        return None
    return " ".join(t.split())


def calc(text: str) -> Result:
    if m := PERCENT.search(words_to_digits(text.lower())):
        base, pct = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        return Result(True, f"{_say(_num(base))} sayısının yüzde {_say(_num(pct))}'i {_say(_num(base) * _num(pct) / 100)}.")
    expr = expression(text)
    if expr is None:
        return Result(False, "Bunu hesaplayamadım.")
    try:
        value = _eval(ast.parse(expr, mode="eval"))
    except ZeroDivisionError:
        return Result(False, "Sıfıra bölünemez.")
    except (ValueError, SyntaxError, OverflowError):
        return Result(False, "Bunu hesaplayamadım.")
    return Result(True, f"{_say(value)}.", expr)


def convert(text: str) -> Result:
    m = CONVERT.search(words_to_digits(text.lower()))
    if not m:
        return Result(False, "Hangi birimden hangisine çevireyim?")
    n, a, b = _num(m.group(1)), m.group(2), m.group(3)
    if a in _TEMP or b in _TEMP:
        if a not in _TEMP or b not in _TEMP:
            return Result(False, "Bu iki birim birbirine çevrilmez.")
        c = {"C": n, "F": (n - 32) * 5 / 9, "K": n - 273.15}[_TEMP[a]]
        out = {"C": c, "F": c * 9 / 5 + 32, "K": c + 273.15}[_TEMP[b]]
    else:
        (ka, fa), (kb, fb) = _UNITS[a], _UNITS[b]
        if ka != kb:
            return Result(False, "Bu iki birim birbirine çevrilmez.")
        out = n * fa / fb
    return Result(True, f"{_say(n)} {a}, {_say(out)} {b}.")


def countdown(text: str, today: dt.date | None = None) -> Result:
    today = today or dt.date.today()
    t = words_to_digits(text.lower())
    m = COUNTDOWN.search(t)
    if not m:
        return Result(False, "Hangi güne kadar sayayım?")
    name = m.group(1) or m.group(4)
    if name:
        mo, d = _FIXED[name]
        label = name
    else:
        d, mo = int(m.group(2) or m.group(5)), _MONTHS.index(m.group(3) or m.group(6)) + 1
        label = f"{d} {_MONTHS[mo - 1].capitalize()}"
    try:
        target = dt.date(today.year, mo, d)
        if target < today:
            target = dt.date(today.year + 1, mo, d)
    except ValueError:
        return Result(False, "Böyle bir tarih yok.")
    days = (target - today).days
    if days == 0:
        return Result(True, f"{label.capitalize()} bugün!")
    return Result(True, f"{label.capitalize()} için {days} gün kaldı.")


def chance(kind: str, low: int = 1, high: int = 100) -> Result:
    if kind == "coin":
        return Result(True, random.choice(["Yazı geldi.", "Tura geldi."]))
    if kind == "dice":
        return Result(True, f"Zar {random.randint(1, 6)} geldi.")
    low, high = min(low, high), max(low, high)
    return Result(True, f"{random.randint(low, high)}.")
