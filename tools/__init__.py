"""Doğrulamalı Windows araçları: her araç işi yapar, sonra sonucu geri okuyup Result döndürür."""
from dataclasses import dataclass


@dataclass
class Result:
    ok: bool
    say: str          # kullanıcıya söylenecek kısa Türkçe cümle
    detail: str = ""  # günlük için
