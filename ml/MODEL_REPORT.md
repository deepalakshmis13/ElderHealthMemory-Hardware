# CRNN model report (Phase 7)

Source: `D:\HealthMemory_ML\models\best_crnn_v2.pth` (the user's own trained model; **read only**,
never retrained or modified). SHA-256 starts `41b245bb5507482b` (full value in
`backend/app/ocr/assets/crnn_v2.json`).

## What the model is

| Item | Value (read from the checkpoint) |
|---|---|
| Architecture | 4 × (Conv 3×3 + BatchNorm + ReLU), MaxPool 2×2 after conv 1 and 2, mean over height, 2-layer bidirectional LSTM (hidden 256), Linear 512 → 68 |
| Output | 67 characters + CTC blank (index 0); greedy CTC decoding |
| Characters | `space % ( ) - . / 0 1 2 3 5 6 7 8 A–Z a–z` (note: no `4`, `9`, `:`) |
| Input | grayscale, height 32 px, pixels scaled to [-1, 1] |
| Training data | RxHandBD: 512 × 512 images, each holding **one** handwritten medicine name (sometimes with strength) |
| Best epoch / reported validation CER | 34 / 33.88 % |

## What it can and cannot do

* It reads **one cropped medicine-name word or line**. It cannot find text on a page, so the
  caretaker selects each medicine name with a box.
* It was never trained on dosage, frequency, quantity, dates or instructions, so it cannot read them.
  The app never takes those fields from OCR. The caretaker types them.

## Accuracy measured for this integration

Run `py -3.13 -I -B ml/verify_numpy_parity.py` (needs PyTorch; reads the ML folder read-only).

| Measurement (validation split, 704 crops) | Exact name match |
|---|---|
| Training report (input width set from the **true label length**: not possible at inference) | 32.1 % |
| Plain aspect-ratio resize (label unknown) | 24.6 % |
| **Backend method**: pad to square, try widths 32–128 px, keep readings whose length fits the width, pick the most confident | **29.0 %** |

Confidence (lowest per-character probability) helps but does not make a suggestion trustworthy:

| Lowest character confidence | Crops | Exactly right |
|---|---|---|
| ≥ 0.8 (shown as "Unverified suggestion") | 243 | 65.4 % |
| < 0.8 (shown as "Low confidence", **not pre-filled**) | 461 | 9.8 % |

So even "confident" suggestions are wrong about one time in three. The UI always labels them as
unverified, and the caretaker must confirm every field.

Not measured: the 1,115-image test split (never evaluated in the ML project either), and real
phone photos of whole prescriptions (crops selected by hand from photos differ from the training
images: lighting, paper colour, printed text). Treat real-world accuracy as unknown.

## How it runs in the backend

* `ml/export_crnn_weights.py` was run once (with PyTorch) to save the checkpoint's weights as
  NumPy arrays: `backend/app/ocr/assets/crnn_v2.npz` and `crnn_v2.json`.
* `backend/app/ocr/crnn.py` re-implements the network in NumPy (BatchNorm folded into the
  convolutions). **No PyTorch at runtime**: only `numpy` and `pillow`.
* Parity: the NumPy logits match PyTorch's to within 1.2 × 10⁻⁵ on 40 validation images.
* Speed: about 0.7 s per crop on a laptop CPU (13 candidate widths).
