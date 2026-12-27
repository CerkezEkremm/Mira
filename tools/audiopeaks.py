"""Ses akışındaki kırpılma ve ani yükselişleri ölçer."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from tools import Result, files

SUFFIXES = frozenset(f".{ext}" for kind in ("video", "müzik") for ext in files.KINDS[kind]) | {
    ".aac", ".aiff", ".m4v", ".mpeg", ".mpg", ".opus", ".wmv", ".wma",
}
_WINDOW = 0.05
_MERGE = 0.15
_LIMIT = 20


@dataclass
class Mark:
    time: float
    clipped: bool
    jumped: bool


def _measure(samples, rate: int, start: float):
    import numpy as np

    absolute = np.abs(samples)
    peak_index = np.argmax(absolute) % samples.shape[-1]
    return (start + peak_index / rate, float(absolute.max()),
            float(np.sqrt(np.mean(np.square(samples), axis=0)).max()))


def _windows(chunks, rate: int):
    """Kod çözücü karelerinden bağımsız, 50 ms'lik örnek pencereleri."""
    import numpy as np

    size = max(1, round(rate * _WINDOW))
    carry = None
    origin = 0.0
    consumed = 0
    for samples, timestamp in chunks:
        if carry is None or (timestamp is not None
                             and abs(timestamp - origin - (consumed + carry.shape[-1]) / rate) > _WINDOW):
            if carry is not None and carry.shape[-1]:
                yield _measure(carry, rate, origin + consumed / rate)
            origin = timestamp if timestamp is not None else 0.0
            consumed = 0
        else:
            samples = np.concatenate((carry, samples), axis=-1)
        end = samples.shape[-1] // size * size
        for i in range(0, end, size):
            yield _measure(samples[..., i:i + size], rate, origin + (consumed + i) / rate)
        carry = samples[..., end:]
        consumed += end
    if carry is not None and carry.shape[-1]:
        yield _measure(carry, rate, origin + consumed / rate)


def _marks(windows) -> list[Mark]:
    windows = iter(windows)
    ahead = deque(islice(windows, 11))
    behind = deque(maxlen=10)
    marks = []
    previous = float("-inf")
    while ahead:
        timestamp, peak, rms = ahead.popleft()
        neighbors = [level for t, _, level in (*list(behind)[:-1], *list(ahead)[1:])
                     if abs(t - timestamp) <= 0.55]
        behind.append((timestamp, peak, rms))
        ahead.extend(islice(windows, 1))
        clipped = peak >= 0.99
        jumped = bool(neighbors) and rms >= max(1e-6, sum(neighbors) / len(neighbors)) * 10 ** (12 / 20)
        if not (clipped or jumped):
            continue
        if abs(timestamp - previous) <= _MERGE:
            marks[-1].clipped |= clipped
            marks[-1].jumped |= jumped
        elif len(marks) == _LIMIT:
            break
        else:
            marks.append(Mark(max(0.0, timestamp), clipped, jumped))
        previous = timestamp
    return marks


def analyze_samples(samples, rate: int) -> list[Mark]:
    """Kanal × örnek düzenindeki normalize edilmiş PCM dizisini ölç."""
    import numpy as np

    return _marks(_windows([(np.atleast_2d(samples), 0.0)], rate))


def _decode(path: Path):
    import av

    with av.open(str(path), mode="r") as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        rate = stream.codec_context.sample_rate
        offset = (container.start_time or 0) / av.time_base
        resampler = av.AudioResampler(format="fltp", rate=rate)

        def frames():
            for frame in container.decode(stream):
                yield from resampler.resample(frame)
            yield from resampler.resample(None)

        chunks = ((frame.to_ndarray(), frame.time - offset if frame.time is not None else None)
                  for frame in frames())
        return _marks(_windows(chunks, rate))


def _timestamp(seconds: float) -> str:
    minutes, ms = divmod(round(seconds * 1000), 60_000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{ms // 1000:02},{ms % 1000:03}"


def analyze(path: Path) -> Result:
    try:
        marks = _decode(path)
    except ImportError:
        return Result(False, "Sesi çözmek için PyAV ve NumPy gerekiyor.")
    except Exception as exc:
        return Result(False, "Dosyanın sesini okuyamadım.", str(exc))
    if marks is None:
        return Result(False, "Dosyada ses akışı yok.", str(path))
    say = (f"{len(marks)} ses noktası buldum." if len(marks) < _LIMIT else "İlk 20 ses noktasını listeledim.")
    if not marks:
        say = "Seste kırpılma veya ani yükseliş bulamadım."
    lines = []
    for mark in marks:
        reasons = [label for found, label in ((mark.clipped, "kırpılma"), (mark.jumped, "ani yükseliş")) if found]
        lines.append(f"{_timestamp(mark.time)} — {', '.join(reasons)}")
    return Result(True, say, "\n".join([str(path), "", say, *lines]))


def save(source: Path, detail: str) -> Path:
    path = source.with_suffix(".isaretler.txt")
    with path.open("x", encoding="utf-8") as stream:
        stream.write(detail + "\n")
    return path
