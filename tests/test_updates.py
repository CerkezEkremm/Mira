"""WinGet çalıştırmadan liste, rapor ve paket eşleşmesi."""
import subprocess

import pytest

from commands import route, run
from tools import updates


def _table(headers, rows):
    widths = (59, 44, 13, 17, 12)
    return "\r\n".join(
        ["".join(cell.ljust(width) for cell, width in zip(headers, widths)), "-" * sum(widths)]
        + ["".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]
    )


@pytest.fixture
def winget(monkeypatch):
    monkeypatch.setattr(updates, "_uninstall_entries", lambda: iter(()))
    def fake(output, *args):
        def run(command, **kwargs):
            assert command == ["winget", *args, "--accept-source-agreements", "--disable-interactivity"]
            assert kwargs == {"timeout": 45, "capture_output": True, "encoding": "utf-8", "errors": "replace",
                              "creationflags": subprocess.CREATE_NO_WINDOW}
            return subprocess.CompletedProcess(command, 0, output, "")
        monkeypatch.setattr(updates.subprocess, "run", run)
    return fake


def test_find_adds_uninstall_metadata(winget, monkeypatch):
    from datetime import date

    winget(_table(("Name", "Id", "Version", "Source"),
                  [("Google Chrome", "Google.Chrome", "5", "winget")]), "list")
    monkeypatch.setattr(updates, "_uninstall_entries", lambda: iter([
        {"name": "Google Chrome", "id": "Chrome", "version": "5", "date": date(2026, 12, 5),
         "publisher": "Google LLC", "scope": "tüm bilgisayar"},
    ]))
    result = run(route("Chrome hangi sürüm?"))
    assert result.ok and "Sürümü 5." in result.say
    assert "Google LLC" in result.say and "tüm bilgisayar" in result.say
    assert "2026-12-05" in result.detail and "winget" in result.detail


def test_installed(winget):
    label = "Çok uzun  ve çift boşluk içeren uygulama adı"
    winget("  ███  20%\r" + _table(("Ad", "Kimlik", "Sürüm", "Kullanılabilir", "Kaynak"), [
        (label, "Vendor.Long", "1.0", "", "winget"),
        ("Fotoğraflar", "9TEST123", "3.0", "", "msstore"),
        ("Yerel uygulama", "ARP\\Local", "Bilinmiyor", "", ""),
    ]), "list")
    result = run(route("Hangi uygulamalar kurulu?"))
    assert result.ok and "3 kurulu" in result.say
    assert f"{label} [Vendor.Long] — 1.0 — winget" in result.detail
    assert "3.0 — msstore" in result.detail
    assert "Bilinmiyor (sürüm okunamadı) — bilinmiyor" in result.detail


def test_check(winget):
    headers = ("Name", "Id", "Version", "Available", "Source")
    output = _table(headers, [
        ("Chrome", "Google.Chrome", "1", "2", "winget"),
        ("VS Code", "Microsoft.VisualStudioCode", "1", "2", "winget"),
        ("Discord", "Discord.Discord", "1", "2", "winget"),
        ("Store app", "9TEST123", "Unknown", "2", "msstore"),
        ("Approximate", "Vendor.App", "< 1", "2", "winget"),
    ])
    output += "\n5 upgrades available.\n\nThe following packages require explicit targeting for upgrade:\n"
    output += _table(headers, [("Pinned app", "Vendor.Pinned", "1", "2", "winget")])
    output += "\n2 package(s) have pins that prevent upgrade. Use the 'winget pin' command to view and edit pins."
    winget(output, "upgrade", "--include-unknown")
    result = run(route("Güncellemeleri kontrol et."))
    assert result.ok
    assert "3 uygulamanın güncellemesi var: Chrome, VS Code ve Discord." in result.say
    assert "2 uygulamanın sürümünü okuyamadım." in result.say
    assert "3 sabitlenmiş paket" in result.say
    assert "1 → 2 — winget (sabitlenmiş)" in result.detail
    assert "< 1 → 2 (sürüm okunamadı)" in result.detail


@pytest.mark.parametrize("name,ids", [
    ("VS Code", ["Microsoft.VisualStudioCode"]),
    ("Code", ["Microsoft.VisualStudioCode"]),
    ("Code Insiders", ["Microsoft.VisualStudioCode.Insiders"]),
    ("Visual Studio", ["Microsoft.VisualStudio.2022.Community", "Microsoft.VisualStudio.2022.Professional"]),
    ("Chrome", ["Google.Chrome"]),
    ("Chrome Beta", ["Google.Chrome.Beta"]),
])
def test_find(winget, name, ids):
    winget(_table(("Name", "Id", "Version", "Source"), [
        ("Microsoft Visual Studio Code (User)", "Microsoft.VisualStudioCode", "1", "winget"),
        ("Microsoft Visual Studio Code Insiders", "Microsoft.VisualStudioCode.Insiders", "2", "winget"),
        ("Visual Studio Community 2022", "Microsoft.VisualStudio.2022.Community", "3", "winget"),
        ("Visual Studio Professional 2022", "Microsoft.VisualStudio.2022.Professional", "4", "winget"),
        ("Google Chrome", "Google.Chrome", "5", "winget"),
        ("Google Chrome Beta", "Google.Chrome.Beta", "6", "winget"),
    ]), "list")
    result = run(route(f"{name} hangi sürüm?"))
    assert result.ok
    assert [line.split("[")[1].split("]")[0] for line in result.detail.splitlines()] == ids
    assert ("Hangisini" in result.say) == (len(ids) > 1)


def test_empty_check(winget):
    winget("No installed package needs upgrading.", "upgrade", "--include-unknown")
    assert updates.check().ok


@pytest.mark.parametrize("error,word", [
    (FileNotFoundError(), "bulunamadı"),
    (subprocess.TimeoutExpired("winget", 45), "zamanında"),
])
def test_winget_error(monkeypatch, error, word):
    def run(*args, **kwargs):
        raise error
    monkeypatch.setattr(subprocess, "run", run)
    result = updates.check()
    assert not result.ok and word in result.say
