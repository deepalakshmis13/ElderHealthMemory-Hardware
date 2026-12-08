"""NumPy inference for the user's trained CRNN (D:/HealthMemory_ML, best_crnn_v2.pth).

The weights were exported once by ml/export_crnn_weights.py; this module needs only
NumPy and Pillow (no PyTorch at runtime). It reproduces the trained network exactly:

    input   grayscale, height 32, pixels scaled to [-1, 1]
    cnn     Conv3x3(1->64)+BN+ReLU, MaxPool2   Conv3x3(64->128)+BN+ReLU, MaxPool2
            Conv3x3(128->256)+BN+ReLU          Conv3x3(256->256)+BN+ReLU
    seq     mean over feature height -> 2-layer bidirectional LSTM (hidden 256)
    head    Linear(512 -> 68 classes), CTC blank = index 0, greedy decoding

What the model can do: read ONE cropped handwritten medicine-name word or line
(trained on RxHandBD crops). It cannot read whole prescription pages, and it was
never trained on dosage, frequency or instructions. Its output is a suggestion only.

Input width. Every training image is a 512x512 square holding one word, and training
stretched it to about 4 px per label character (CTC needs that many time steps). At
inference the label is unknown, so we pad the caretaker's crop to a white square (like
the training images), decode it at several widths (32-128 px), keep the readings whose
length fits the width the way training did, and return the most confident one.
On the validation split this reads 29.0% of crops exactly, versus 24.6% for a plain
aspect-ratio resize; 32.1% (the training report) needs the true label length, which
inference cannot know. See ml/MODEL_REPORT.md.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ASSETS = Path(__file__).resolve().parent / "assets"
CANDIDATE_WIDTHS = tuple(range(32, 129, 8))  # 8..32 CTC time steps (about 2..32 characters)
WIDTH_TOLERANCE = 8  # px: how far a reading may be from "4 px per character"


@dataclass
class Recognition:
    text: str
    confidence: float  # lowest per-character confidence (0..1); 0 when nothing was read
    mean_confidence: float  # average per-character confidence
    char_confidences: list[float]
    input_width: int


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


class CRNN:
    def __init__(self, assets_dir: Path = ASSETS, name: str = "crnn_v2") -> None:
        meta = json.loads((assets_dir / f"{name}.json").read_text(encoding="utf-8"))
        self.meta = meta
        self.height: int = meta["image_height"]
        self.max_width: int = meta["max_width"]
        self.idx_to_char = {int(k): v for k, v in meta["idx_to_char"].items()}
        eps = meta["batchnorm_eps"]
        with np.load(assets_dir / f"{name}.npz") as z:
            w = {k.replace("__", "."): z[k].astype(np.float32) for k in z.files}
        # Fold each BatchNorm (eval mode) into the preceding convolution.
        self.convs = []
        for conv, bn in (("cnn.0", "cnn.1"), ("cnn.4", "cnn.5"), ("cnn.8", "cnn.9"), ("cnn.11", "cnn.12")):
            scale = w[f"{bn}.weight"] / np.sqrt(w[f"{bn}.running_var"] + eps)
            kernel = w[f"{conv}.weight"] * scale[:, None, None, None]
            bias = (w[f"{conv}.bias"] - w[f"{bn}.running_mean"]) * scale + w[f"{bn}.bias"]
            self.convs.append((kernel.reshape(kernel.shape[0], -1), bias.astype(np.float32)))
        self.lstm = w
        self.fc_w = w["classifier.weight"]
        self.fc_b = w["classifier.bias"]

    # ------------------------------------------------------------ preprocessing

    def prepare(self, image: Image.Image) -> Image.Image:
        """Grayscale, stretch contrast (phone photos have grey paper), pad to a white square."""
        gray = image.convert("L")
        w, h = gray.size
        if w == 0 or h == 0:
            raise ValueError("Empty image")
        gray = ImageOps.autocontrast(gray, cutoff=1)
        side = max(w, h)
        square = Image.new("L", (side, side), 255)
        square.paste(gray, ((side - w) // 2, (side - h) // 2))
        return square

    def to_input(self, gray: Image.Image, width: int) -> np.ndarray:
        """Resize to height 32 x `width` and scale to [-1, 1], as in training."""
        width = min(((width + 3) // 4) * 4, self.max_width)
        arr = np.asarray(gray.resize((width, self.height), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
        return ((arr - 0.5) / 0.5)[None, :, :]  # (1, H, W)

    # ------------------------------------------------------------ network

    @staticmethod
    def _conv3x3(x: np.ndarray, kernel: np.ndarray, bias: np.ndarray) -> np.ndarray:
        c, h, w = x.shape
        p = np.pad(x, ((0, 0), (1, 1), (1, 1)))
        s = p.strides
        cols = np.lib.stride_tricks.as_strided(p, shape=(c, 3, 3, h, w), strides=(s[0], s[1], s[2], s[1], s[2]))
        out = kernel @ cols.reshape(c * 9, h * w) + bias[:, None]
        return np.maximum(out, 0.0).reshape(-1, h, w)  # BN folded in; ReLU

    @staticmethod
    def _maxpool2(x: np.ndarray) -> np.ndarray:
        c, h, w = x.shape
        return x[:, : h // 2 * 2, : w // 2 * 2].reshape(c, h // 2, 2, w // 2, 2).max(axis=(2, 4))

    def _lstm_dir(self, seq: np.ndarray, layer: int, reverse: bool) -> np.ndarray:
        sfx = f"_l{layer}" + ("_reverse" if reverse else "")
        w_ih, w_hh = self.lstm[f"lstm.weight_ih{sfx}"], self.lstm[f"lstm.weight_hh{sfx}"]
        b = self.lstm[f"lstm.bias_ih{sfx}"] + self.lstm[f"lstm.bias_hh{sfx}"]
        hidden = w_hh.shape[1]
        gates_in = seq @ w_ih.T + b
        h = np.zeros(hidden, dtype=np.float32)
        c = np.zeros(hidden, dtype=np.float32)
        out = np.zeros((seq.shape[0], hidden), dtype=np.float32)
        steps = range(seq.shape[0] - 1, -1, -1) if reverse else range(seq.shape[0])
        for t in steps:
            g = gates_in[t] + w_hh @ h
            i, f, gg, o = np.split(g, 4)  # PyTorch gate order: input, forget, cell, output
            c = _sigmoid(f) * c + _sigmoid(i) * np.tanh(gg)
            h = _sigmoid(o) * np.tanh(c)
            out[t] = h
        return out

    def logits(self, x: np.ndarray) -> np.ndarray:
        for n, (kernel, bias) in enumerate(self.convs):
            x = self._conv3x3(x, kernel, bias)
            if n < 2:
                x = self._maxpool2(x)
        seq = x.mean(axis=1).T  # (T, 256)
        for layer in (0, 1):
            seq = np.concatenate([self._lstm_dir(seq, layer, False), self._lstm_dir(seq, layer, True)], axis=1)
        return seq @ self.fc_w.T + self.fc_b  # (T, classes)

    # ------------------------------------------------------------ decoding

    def decode(self, x: np.ndarray) -> Recognition:
        z = self.logits(x)
        z = z - z.max(axis=1, keepdims=True)
        probs = np.exp(z)
        probs /= probs.sum(axis=1, keepdims=True)
        best = probs.argmax(axis=1)
        chars: list[str] = []
        confs: list[float] = []
        prev = -1
        for t, idx in enumerate(best.tolist()):
            p = float(probs[t, idx])
            if idx != 0 and idx == prev:
                confs[-1] = max(confs[-1], p)  # same character spread over several steps
            elif idx != 0:
                chars.append(self.idx_to_char[idx])
                confs.append(p)
            prev = idx
        text = "".join(chars)
        # Leading/trailing spaces carry no meaning; drop them with their scores.
        while text and text[0] == " ":
            text, confs = text[1:], confs[1:]
        while text and text[-1] == " ":
            text, confs = text[:-1], confs[:-1]
        return Recognition(
            text=text,
            confidence=round(min(confs), 4) if confs else 0.0,
            mean_confidence=round(sum(confs) / len(confs), 4) if confs else 0.0,
            char_confidences=[round(c, 4) for c in confs],
            input_width=int(x.shape[2]),
        )

    def recognize(self, image: Image.Image) -> Recognition:
        """Read one cropped word/line. Returns the best reading over the candidate widths."""
        gray = self.prepare(image)
        readings = [self.decode(self.to_input(gray, w)) for w in CANDIDATE_WIDTHS]
        consistent = [r for r in readings
                      if abs(r.input_width - max(CANDIDATE_WIDTHS[0], 4 * len(r.text))) <= WIDTH_TOLERANCE]
        return max(consistent or readings, key=lambda r: (r.mean_confidence, r.confidence))


_model: CRNN | None = None
_lock = threading.Lock()


def get_model() -> CRNN:
    """Load the weights once (about 14 MB), on first use."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                _model = CRNN()
    return _model
