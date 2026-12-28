"""Is it speech? Silero VAD in plain numpy: the reference for the phone's port of it
(apps/ios/GaryKit/Sources/GaryKit/SpeechSense.swift), reading the same weights file the app
carries (apps/ios/Gary/Resources/silero_vad_16k.safetensors, unchanged from silero-vad 6.3, MIT).

``scripts/voice_noise_bench.py`` measures the detectors with it and writes the numbers the Swift
tests must reproduce. Needs numpy, which Gary itself does not.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS = ROOT / "apps" / "ios" / "Gary" / "Resources" / "silero_vad_16k.safetensors"
RATE = 16_000
CHUNK = 512  # samples a probability is given for: 32 ms
CONTEXT = 64  # samples of the chunk before that go in front of it


def load(path: Path = WEIGHTS) -> dict[str, np.ndarray]:
    raw = path.read_bytes()
    size = struct.unpack("<Q", raw[:8])[0]
    out = {}
    for name, entry in json.loads(raw[8 : 8 + size]).items():
        if name == "__metadata__":
            continue
        a, b = entry["data_offsets"]
        out[name] = np.frombuffer(raw[8 + size + a : 8 + size + b], "<f4").reshape(entry["shape"])
    return out


def _conv(x: np.ndarray, w: np.ndarray, b: np.ndarray, stride: int) -> np.ndarray:
    """A 1-D convolution of width 3 with one zero on each side, then relu."""
    x = np.pad(x, ((0, 0), (1, 1)))
    out = [
        np.tensordot(w, x[:, at : at + 3], axes=([1, 2], [0, 1])) + b
        for at in range(0, x.shape[1] - 2, stride)
    ]
    return np.maximum(np.stack(out, axis=1), 0)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


class SpeechSense:
    def __init__(self, weights: dict[str, np.ndarray] | None = None) -> None:
        self.w = weights or load()
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros(128, np.float32)
        self.c = np.zeros(128, np.float32)
        self.context = np.zeros(CONTEXT, np.float32)

    def feed(self, chunk: np.ndarray) -> float:
        """How sure it is that these 512 samples (16 kHz) hold speech, 0 to 1."""
        w = self.w
        x = np.concatenate([self.context, chunk.astype(np.float32)])
        self.context = x[-CONTEXT:]
        x = np.concatenate([x, x[-CONTEXT - 1 : -1][::-1]])  # mirrored at the end
        frames = np.stack([x[at : at + 256] for at in range(0, len(x) - 255, 128)], axis=1)
        parts = w["stft_conv.weight"][:, 0, :] @ frames
        x = np.sqrt(parts[:129] ** 2 + parts[129:] ** 2)
        for name, stride in (("conv1", 1), ("conv2", 2), ("conv3", 2), ("conv4", 1)):
            x = _conv(x, w[f"{name}.weight"], w[f"{name}.bias"], stride)
        gates = (
            w["lstm_cell.weight_ih"] @ x[:, 0]
            + w["lstm_cell.bias_ih"]
            + w["lstm_cell.weight_hh"] @ self.h
            + w["lstm_cell.bias_hh"]
        )
        i, f, g, o = np.split(gates, 4)
        self.c = _sigmoid(f) * self.c + _sigmoid(i) * np.tanh(g)
        self.h = _sigmoid(o) * np.tanh(self.c)
        last = w["final_conv.weight"][0, :, 0] @ np.maximum(self.h, 0) + w["final_conv.bias"][0]
        return float(_sigmoid(last))

    def all(self, sound: np.ndarray) -> list[float]:
        return [self.feed(sound[at : at + CHUNK]) for at in range(0, len(sound) - CHUNK + 1, CHUNK)]
