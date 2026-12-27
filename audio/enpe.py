"""Enpe AI TTS Studio ile çevrimdışı Türkçe ses (Apache-2.0).

Çıkarım adımları: https://huggingface.co/spaces/Enpeai/enpe-ai-tts-demo
"""
from __future__ import annotations

import json
import re
import textwrap
import unicodedata
from pathlib import Path

import numpy as np
import onnxruntime as ort

from audio.tts import TTS
from textutil import sayi_yazi, tr_lower


def _read_number(match: re.Match[str]) -> str:
    digits = match[0]
    if len(digits) <= 6:
        return " ".join(sayi_yazi(int(digits)))
    return " ".join(sayi_yazi(int(digit))[0] for digit in digits)


class EnpeTTS(TTS):
    def __init__(self, directory: Path, voice: str = "kadin_4", speed: float = 1.0, energy: float = 0.667):
        """speed > 1 hızlı konuşur (süreleri kısaltır); energy: tonlama çeşitliliği (gürültü ölçeği)."""
        data = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        self.voice_name = f"Enpe {voice}"
        self.speed, self.energy = speed, energy
        self._speaker = np.array([data["voice_map"][voice]], dtype=np.int64)
        self._vocab = {char: index for index, char in enumerate(data["vocab"])}
        self._steps = data["recommended_steps"]
        self._cfg = data["recommended_cfg"]
        self._hop = data["hop_length"]
        self._n_fft = data["n_fft"]
        self._n_mels = data["n_mels"]
        self._mean = np.array(data["mel_mean"], dtype=np.float32)[None, :, None]
        self._std = np.array(data["mel_std"], dtype=np.float32)[None, :, None]
        self._window = np.hanning(self._n_fft + 1)[:-1]
        time = np.linspace(0, 1, self._steps + 1, dtype=np.float32)
        self._schedule = time + data["sway_s"] * (np.cos(np.pi * time / 2) - 1 + time)
        self._schedule[[0, -1]] = [0, 1]
        self._rng = np.random.default_rng()

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        self._encoder, self._decoder, self._vocoder = [
            ort.InferenceSession(str(directory / file), sess_options=opts, providers=["CPUExecutionProvider"])
            for file in ("encoder.onnx", "decoder_step.onnx", "vocos_spec.onnx")
        ]
        self._init_playback()
        self.sr = data["sample_rate"]

    def synth(self, text: str) -> np.ndarray:
        text = tr_lower(unicodedata.normalize("NFC", text)).replace("’", "'")
        text = text.replace("%", " yüzde ").replace("&", " ve ").replace("₺", " lira ")
        text = re.sub(r"\d+", _read_number, text)
        text = " ".join("".join(c if c in self._vocab else " " for c in text).split())
        chunks = textwrap.wrap(text, width=165, break_on_hyphens=False)
        if not chunks:
            return np.empty(0, dtype=np.int16)
        return np.concatenate([self._synth_chunk(chunk) for chunk in chunks])

    def _synth_chunk(self, text: str) -> np.ndarray:
        if text[-1] not in ".!?":
            text += "."
        if re.fullmatch(r"[^ .!?]+[.!?]", text) and len(text) < 19:
            text = ", " + text
        tokens = np.array([[self._vocab[c] for c in text]], dtype=np.int64)
        encoded, duration, speaker = self._encoder.run(
            ["mu_x", "log_dur", "spk_dec"], {"tokens": tokens, "spk_id": self._speaker}
        )
        frames = np.maximum(1, np.rint(np.exp(duration.ravel()) / self.speed)).astype(np.int64)
        mean = np.repeat(encoded.reshape(-1, self._n_mels), frames, axis=0).T[None, :, :].copy()
        noise = self._rng.standard_normal(mean.shape, dtype=np.float32) * np.float32(self.energy)
        blank_mean, blank_speaker = np.zeros_like(mean), np.zeros_like(speaker)
        for start, end in zip(self._schedule[:-1], self._schedule[1:]):
            step = {"x_t": noise, "t": np.array([start], dtype=np.float32)}
            velocity, = self._decoder.run(["vel"], dict(step, mu_y=mean, spk_dec=speaker))
            baseline, = self._decoder.run(["vel"], dict(step, mu_y=blank_mean, spk_dec=blank_speaker))
            noise += (end - start) * (baseline + self._cfg * (velocity - baseline))
        mel = np.clip(noise, -4.5, 4.5) * self._std + self._mean
        magnitude, cosine, sine = self._vocoder.run(["mag", "cos_p", "sin_p"], {"mel": mel})
        spec = magnitude[0] * (cosine[0] + 1j * sine[0])
        return self._waveform(spec)

    def _waveform(self, spec: np.ndarray) -> np.ndarray:
        frames = np.fft.irfft(spec.T, n=self._n_fft) * self._window
        length = self._n_fft + (len(frames) - 1) * self._hop
        audio, weight = np.zeros(length), np.zeros(length)
        squared_window = self._window ** 2
        for index, frame in enumerate(frames):
            start = index * self._hop
            audio[start:start + self._n_fft] += frame
            weight[start:start + self._n_fft] += squared_window
        pad = self._n_fft // 2
        audio = audio[pad:-pad] / np.maximum(weight[pad:-pad], 1e-8)
        peak = np.max(np.abs(audio), initial=0)
        audio *= 0.95 / max(1.0, peak / 0.92)
        audio = np.tanh(audio) / np.tanh(0.95)
        for edge, samples in ((audio, 140), (audio[::-1], 260)):
            size = min(samples, len(audio) // 4)
            edge[:size] *= np.linspace(0, 1, size, endpoint=False)
        return (audio * 32767).astype(np.int16)
