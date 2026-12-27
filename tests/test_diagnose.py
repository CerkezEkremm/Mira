import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

import commands
import config
from tools import Result, diagnose as d


@pytest.mark.parametrize("cpu, ram, summary, classification", [
    ([99, 10], 50, "yavaş değil", "anlık sıçrama"),
    ([90, 92], 50, "CPU kullanımı", "sürekli yüksek"),
    ([10, 10], 92, "Chrome kullanıyor (3,1 GB)", "sürekli yüksek"),
])
def test_slow(monkeypatch, cpu, ram, summary, classification):
    now = [0]
    ps = d.psutil

    def proc(pid, name, gb, rate):
        return SimpleNamespace(pid=pid, info={"name": name, "memory_info": SimpleNamespace(rss=gb * 2**30)},
                               cpu_times=lambda: SimpleNamespace(user=now[0] * rate, system=0))

    monkeypatch.setattr(d, "time", SimpleNamespace(monotonic=lambda: now[0],
                                                  sleep=lambda sec: now.__setitem__(0, now[0] + sec)))
    monkeypatch.setattr(ps, "cpu_percent", iter([0, *cpu]).__next__)
    monkeypatch.setattr(ps, "cpu_count", lambda: 4)
    monkeypatch.setattr(ps, "virtual_memory", lambda: SimpleNamespace(percent=ram))
    monkeypatch.setattr(ps, "disk_io_counters", lambda **kw: {
        "PhysicalDrive0": SimpleNamespace(read_time=100 * now[0], write_time=0)})
    monkeypatch.setattr(ps, "process_iter", lambda attrs: [
        proc(os.getpid(), "python.exe", 0.5, 0.2), proc(100, "Chrome.exe", 3.1, 1),
        proc(101, "ollama.exe", 2, 2), proc(102, "editor.exe", 1, 0.1),
    ])
    monkeypatch.setattr(d.shutil, "which", lambda name: None)
    result = d.slow(1)
    assert result.ok and summary in result.say
    assert classification in result.detail
    assert "Disk PhysicalDrive0: ortalama %10.0" in result.detail
    assert "En çok CPU: ollama.exe" in result.detail
    assert "En çok RAM: Chrome.exe" in result.detail
    assert f"Mira (PID {os.getpid()})" in result.detail and "Ollama ollama.exe" in result.detail


def test_gpu_samples(monkeypatch):
    def run(args, **kwargs):
        assert args[0] == "nvidia-smi" and kwargs["creationflags"] == d.subprocess.CREATE_NO_WINDOW
        return SimpleNamespace(returncode=0, stdout="42, 2048, 8192\nN/A, 0, 0\n10, 4096, 8192\n")

    monkeypatch.setattr(d.subprocess, "run", run)
    assert list(d._gpu("nvidia-smi")) == [(1, 42, 25), (3, 10, 50)]


@pytest.mark.parametrize("privacy, desktop, audio, message, ok", [
    ("Deny", "Allow", None, "erişimini engelliyor", False),
    ("Allow", "Deny", None, "masaüstü uygulamaları", False),
    ("Allow", "Allow", None, "açılamadı", False),
    ("Allow", "Allow", 0, "ses gelmiyor", False),
    ("Allow", "Allow", 0.02, "ses alıyor", True),
])
def test_mic(monkeypatch, privacy, desktop, audio, message, ok):
    from contextlib import contextmanager

    @contextmanager
    def stream(**kwargs):
        assert kwargs["samplerate"] == 16000
        assert privacy == desktop == "Allow"
        if audio is None:
            raise d.sd.PortAudioError("device unavailable")
        yield SimpleNamespace(read=lambda frames: (np.full((frames, 1), audio), False))

    monkeypatch.setattr(d, "_permission", lambda path: desktop if path.endswith("NonPackaged") else privacy)
    monkeypatch.setattr(d.sd, "query_devices", lambda **kw: {"name": "Sahte mikrofon", "default_samplerate": 16000})
    monkeypatch.setattr(d.sd, "InputStream", stream)
    result = d.mic()
    assert result.ok == ok and message in result.say
    assert "Sahte mikrofon" in result.detail


@pytest.mark.parametrize("public, dns_ms, summary", [
    (True, 20, "yanıt veriyor"),
    (False, 20, "İnternet ping isteğine yanıt vermedi"),
    (True, None, "DNS adresi çözümleyemedi"),
    (True, 700, "DNS yavaş"),
])
def test_network(monkeypatch, public, dns_ms, summary):
    hosts = []

    def run(args, **kwargs):
        assert kwargs["encoding"] == "utf-8" and kwargs["errors"] == "replace"
        assert kwargs["timeout"] and kwargs["creationflags"] == d.subprocess.CREATE_NO_WINDOW
        if args[0] == "route.exe":
            return SimpleNamespace(returncode=0, stdout=
                                   "0.0.0.0 0.0.0.0 10.0.0.10 10.0.0.6 50\n"
                                   "0.0.0.0 0.0.0.0 10.0.0.1 10.0.0.6 25\n")
        host = args[-1]
        hosts.append(host)
        if host == "10.0.0.1":
            line = "10.0.0.1 yanıtı: bayt=32 süre<1ms TTL=64"
        elif public:
            line = "Reply from 1.1.1.1: bytes=32 time=20ms TTL=58"
        else:
            line = "Reply from 10.0.0.1: Destination host unreachable."
        return SimpleNamespace(returncode=0, stdout=f"{line}\n{line}")

    def resolve(host, port):
        assert host == "www.google.com"
        if dns_ms is None:
            raise d.socket.gaierror("DNS yok")

    monkeypatch.setattr(d.subprocess, "run", run)
    monkeypatch.setattr(d.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(d, "time", SimpleNamespace(monotonic=iter([0, (dns_ms or 0) / 1000]).__next__))
    result = d.network()
    assert hosts == ["10.0.0.1", "1.1.1.1"]
    assert summary in result.say and "10.0.0.1): 1 ms" in result.detail
    assert result.ok == (public and dns_ms == 20)


@pytest.mark.parametrize("lines, summary, evidence", [
    ([], "konuşma algılandığına dair kayıt yok", "0 kabul, 0 ret"),
    (["Uyandırma: ret — Vosk 'ey mira', cümlenin ortasında"] * 2,
     "2 kez eşleşmedi", "2 ret: cümlenin ortasında"),
    (["Uyandırma: kabul (vosk)", "Uyandım (Hey Mira). Dinliyorum...",
      "Uyandım (Hey Mira). Dinliyorum...", "Siz: Selam", "Mira (chat): Selam"],
     "komut veya cevap kaydedilmedi", "1 yanıtsız uyanma"),
    (["Uyandım (Hey Mira). Dinliyorum...", "Mira (chat): Selam"], "cevap kaydedildi", "0 yanıtsız"),
])
def test_wake_report(monkeypatch, tmp_path, lines, summary, evidence):
    now = datetime(2026, 12, 11, 0, 5, 0)
    monkeypatch.setattr(d, "datetime", SimpleNamespace(now=lambda: now,
                        fromtimestamp=datetime.fromtimestamp, strptime=datetime.strptime))
    old = now - timedelta(minutes=31)
    recent = now - timedelta(minutes=10)
    log = tmp_path / "mira.log"
    log.write_text("\n".join([f"[{old:%H:%M:%S}] Uyandım (Hey Mira).",
                              *(f"[{recent:%H:%M:%S}] {line}" for line in lines),
                              f"[{now:%H:%M:%S}] Mira hazır"]), encoding="utf-8")
    os.utime(log, (now.timestamp(), now.timestamp()))
    wav = tmp_path / f"{recent:%Y%m%d-%H%M%S}-ret.wav"
    wav.touch()
    result = d.wake_report(log, tmp_path)
    assert summary in result.say and evidence in result.detail and wav.name in result.detail


@pytest.mark.parametrize("phrase, function", [
    ("Bilgisayar neden yavaş?", "slow"), ("Mikrofon çalışmıyor.", "mic"),
    ("İnternet ağır.", "network"), ("Hey Mira çalışmadı.", "wake_report"),
])
def test_commands_run(monkeypatch, phrase, function):
    expected = Result(True, "Ölçüm tamam.")

    def check(*args):
        assert args == ((config.resolve("data/mira.log"), config.resolve("data/uyandirma"))
                        if function == "wake_report" else ())
        return expected

    monkeypatch.setattr(d, function, check)
    assert commands.run(commands.route(phrase)) is expected
