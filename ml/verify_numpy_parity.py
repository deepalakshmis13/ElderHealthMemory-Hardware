"""Checks that the backend's NumPy CRNN (backend/app/ocr/crnn.py) gives the same output
as the original PyTorch checkpoint, then measures accuracy/confidence on the
validation split using the backend's INFERENCE preprocessing (label length unknown).

Read-only use of D:/HealthMemory_ML. Run:  py -3.13 -I -B ml/verify_numpy_parity.py [N]
"""

import csv
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from app.ocr.crnn import CRNN as NumpyCRNN  # noqa: E402

ML = Path("D:/HealthMemory_ML")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40


class TorchCRNN(nn.Module):  # same layer layout as train_v2.py (copied, not imported)
    def __init__(self, num_classes: int) -> None:
        super().__init__()
        self.cnn = nn.Sequential(
            nn.Conv2d(1, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(True), nn.MaxPool2d(2, 2),
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(True), nn.MaxPool2d(2, 2),
            nn.Conv2d(128, 256, 3, padding=1), nn.BatchNorm2d(256), nn.ReLU(True),
            nn.Conv2d(256, 256, 3, padding=1), nn.BatchNorm2d(256), nn.ReLU(True),
        )
        self.lstm = nn.LSTM(256, 256, num_layers=2, bidirectional=True, batch_first=True, dropout=0.2)
        self.classifier = nn.Linear(512, num_classes)

    def forward(self, x):
        f = self.cnn(x).mean(dim=2).permute(0, 2, 1)
        f, _ = self.lstm(f)
        return self.classifier(f)


def main() -> None:
    ck = torch.load(ML / "models/best_crnn_v2.pth", map_location="cpu", weights_only=False)
    tm = TorchCRNN(ck["num_classes"])
    tm.load_state_dict(ck["model_state_dict"])
    tm.eval()
    nm = NumpyCRNN()

    rows = list(csv.DictReader(open(ML / "prepared/val_final.csv", encoding="utf-8")))
    supported = set(nm.idx_to_char.values())
    rows = [r for r in rows if r["training_label"] and all(c in supported for c in r["training_label"])]

    max_diff = 0.0
    for r in rows[:N]:
        x = nm.to_input(nm.prepare(Image.open(r["image_path"])), 64)
        with torch.no_grad():
            t = tm(torch.from_numpy(x[None])).numpy()[0]
        max_diff = max(max_diff, float(np.abs(t - nm.logits(x)).max()))
    print(f"parity: max |torch - numpy| logit difference over {min(N, len(rows))} images = {max_diff:.2e}")

    results = []
    for r in rows:
        rec = nm.recognize(Image.open(r["image_path"]))
        results.append((rec.text == r["training_label"].strip(), rec.confidence))
    exact = sum(ok for ok, _ in results)
    print(f"validation (inference preprocessing): {exact}/{len(results)} exact = {exact / len(results):.1%}")
    for thr in (0.5, 0.7, 0.8, 0.9):
        hi = [ok for ok, c in results if c >= thr]
        lo = [ok for ok, c in results if c < thr]
        print(f"  min-char-confidence >= {thr}: {len(hi)} crops, {sum(hi) / max(1, len(hi)):.1%} exact | "
              f"below: {len(lo)} crops, {sum(lo) / max(1, len(lo)):.1%} exact")


if __name__ == "__main__":
    main()
