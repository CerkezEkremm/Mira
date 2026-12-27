"""Mira'nın yükü sahte süreç, NVIDIA ve Ollama verileriyle ölçülür."""
from types import SimpleNamespace

import pytest

import llm
from commands import route
from test_faults import bot
from tools import selfload


@pytest.mark.parametrize("text", [
    "Mira çok yük bindiriyor mu?",
    "Hey Mira, ne kadar kaynak kullanıyor?",
    "Mira bilgisayarı yoruyor mu?",
    "Bilgisayarı yoruyor musun?",
])
def test_selfload_route(text):
    assert route(text).name == "selfload"


def test_selfload_does_not_take_status_question():
    assert route("Mira çalışıyor mu?").name == route("çalışıyor mu?").name
    assert route("Mira çalışıyor mu?").name != "selfload"


class Process:
    def __init__(self, pid, name, cpu, ram=0):
        self.pid, self._name, self.cpu, self.ram = pid, name, cpu, ram
        self.primed = False

    def name(self):
        return self._name

    def cpu_percent(self, interval):
        assert interval is None
        primed, self.primed = self.primed, True
        return self.cpu if primed else 0

    def memory_info(self):
        return SimpleNamespace(rss=self.ram)


@pytest.fixture
def sample(monkeypatch):
    root = Process(10, "python.exe", 4, 2**30)
    voice = Process(11, "python.exe", 4, 2**28)
    runner = Process(12, "ollama.exe", 2)
    root.children = lambda recursive: [voice, runner] if recursive else []
    processes = [root, voice, runner, Process(20, "Chrome.exe", 120), Process(21, "chrome.exe", 80),
                 Process(30, "System Idle Process", 300)]
    by_pid = {p.pid: p for p in processes}
    monkeypatch.setattr(selfload.psutil, "Process", lambda pid=root.pid: by_pid[pid])
    monkeypatch.setattr(selfload.psutil, "process_iter", lambda: iter(processes))
    monkeypatch.setattr(selfload.psutil, "cpu_count", lambda: 4)
    monkeypatch.setattr(selfload.psutil, "cpu_percent", lambda interval: 63)
    monkeypatch.setattr(selfload.psutil, "virtual_memory", lambda: SimpleNamespace(percent=75))


def test_selfload_reply(monkeypatch, sample):
    def nvidia(args, **kwargs):
        assert args[:2] == ["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory"]
        return SimpleNamespace(stdout="10, 256\n11, 384\n12, 3584\n20, 1024\n")

    def ollama(url, **kwargs):
        assert url.endswith("/api/ps")
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"models": [
            {"name": "mira:latest", "size_vram": 3584 * 1024**2},
            {"name": "başka:latest", "size_vram": 2048 * 1024**2},
        ]})

    monkeypatch.setattr(selfload.subprocess, "run", nvidia)
    monkeypatch.setattr(llm.requests, "get", ollama)
    assistant, said = bot()
    assistant.chat = llm.Chat("mira")
    reply = assistant.handle("Mira, çok yük bindiriyor mu?")
    assert reply.ok and said == [reply.spoken]
    assert "1,2 GB bellek" in reply.spoken
    assert "İşlemci payım yüzde 2,5" in reply.spoken
    assert "Ekran kartı belleğim 4,1 GB" in reply.spoken
    assert "toplam işlemci yüzde 63, bellek yüzde 75" in reply.spoken
    assert "en çok chrome kullanıyor, yüzde 50,0" in reply.spoken


def test_selfload_partial_vram(monkeypatch, sample):
    monkeypatch.setattr(selfload.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="10, [N/A]\n"))
    assert "en az 3,5 GB" in selfload.measure(SimpleNamespace(vram_usage=lambda: 3.5)).say
    assert "belleğimi ölçemedim" in selfload.measure(SimpleNamespace(vram_usage=lambda: None)).say
