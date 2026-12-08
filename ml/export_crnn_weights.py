"""One-time export of the trained CRNN checkpoint to plain NumPy arrays (Phase 7).

The user's ML project (D:/HealthMemory_ML) is READ-ONLY. This script only opens the
checkpoint file for reading; it never imports the training scripts (importing
train_v2.py would start training) and never writes anything there.

Output (inside this repository):
    backend/app/ocr/assets/crnn_v2.npz   weights, BatchNorm folded into eval form
    backend/app/ocr/assets/crnn_v2.json  vocabulary + preprocessing metadata + source hash

The backend then runs inference with NumPy only, so PyTorch is not a runtime dependency.

Run with any Python that has torch installed, e.g.:
    py -3.13 -I -B ml/export_crnn_weights.py
"""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch

SOURCE = Path(sys.argv[1] if len(sys.argv) > 1 else "D:/HealthMemory_ML/models/best_crnn_v2.pth")
OUT_DIR = Path(__file__).resolve().parent.parent / "backend" / "app" / "ocr" / "assets"


def main() -> None:
    raw = SOURCE.read_bytes()  # read-only
    ck = torch.load(SOURCE, map_location="cpu", weights_only=False)
    sd = {k: v.detach().cpu().numpy() for k, v in ck["model_state_dict"].items()}
    arrays = {k.replace(".", "__"): v.astype(np.float32) for k, v in sd.items() if not k.endswith("num_batches_tracked")}
    idx_to_char = {int(k): v for k, v in ck["idx_to_char"].items()}
    meta = {
        "source_file": SOURCE.name,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "architecture": "CRNN: 4x(Conv3x3+BN+ReLU), MaxPool after conv1/conv2, mean over height, "
                        "2-layer BiLSTM(256), Linear(512->num_classes); CTC blank = 0",
        "num_classes": int(ck["num_classes"]),
        "image_height": int(ck["image_height"]),
        "max_width": int(ck["max_width"]),
        "best_epoch": int(ck["epoch"]),
        "validation_cer": float(ck["validation_cer"]),
        "batchnorm_eps": 1e-5,
        "idx_to_char": {str(i): idx_to_char[i] for i in sorted(idx_to_char)},
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT_DIR / "crnn_v2.npz", **arrays)
    (OUT_DIR / "crnn_v2.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print("exported", len(arrays), "arrays from", SOURCE.name, "sha256", meta["source_sha256"][:16])


if __name__ == "__main__":
    main()
