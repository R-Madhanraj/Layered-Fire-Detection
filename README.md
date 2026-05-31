# Layered Fire Detection System

A real-time fire detection pipeline built on a custom-trained YOLOv8 model,
extended with three independent validation engines to eliminate false alarms
from spoofs, photos, and non-fire heat sources.

## Architecture

The system runs four sequential engines on every frame:

**Engine 1 — YOLOv8 Detection**
Custom-trained YOLOv8m model (best.pt) with confidence threshold 0.42.
Identifies candidate fire bounding boxes per frame.

**Engine 2 — Centroid Zone Tracker**
Assigns each detection to a persistent zone using centroid distance matching
(radius: 150px). Zones survive up to 20 frames of missed detections (coasting)
to handle brief occlusions without resetting state.

**Engine 3 — Intensity Variance Analysis (IVA)**
Samples mean brightness from the inner 50% of each bounding box across a
rolling 30-frame window. Computes flicker variance (σ). Real fire produces
σ ≥ 3.5; static images and spoofs stay flat.

**Engine 4 — State Machine**
Each zone progresses through: Checking (0–8 frames) → IVA Measurement
(8–33 frames) → Classification. Classification uses two signals:
- is_growing: current area ≥ baseline × 1.02
- is_flickering: σ ≥ FLICKER_THRESHOLD (3.5)

Outcomes:
- Flickering + Growing → ALARM: REAL FIRE (GROWING)
- Flickering only → ALARM: REAL FIRE (FLICKERING)
- Growing + no flicker → SAFE: MOVING PHOTO / SPOOF
- Neither → SAFE: STATIC WARNING

**Threat Scoring**
Each alarm zone gets a 0–100 threat score combining:
- Base score (40) + growth ratio bonus (up to 20) + flicker excess bonus
  (up to 20) + area-to-frame ratio bonus (up to 20)

## Alert Pipeline
Confirmed alarms trigger a Telegram notification (image snapshot + threat
score) via a background thread. Per-zone cooldown (60s) prevents duplicate
alerts from the same active fire zone.

## Dashboard (ui.py)
PyQt6 live dashboard showing:
- Real-time annotated video feed
- Animated threat gauge (0–100%)
- Flicker variance sparkline
- Per-zone status rows with progress bars
- Session stats: total events, alarms, spoofs blocked

## Model Performance
- mAP50: 0.534 (Iteration 2, trained on custom fire dataset)
- Baseline comparison: 28× improvement over rule-based detection

## Tech Stack
Python, YOLOv8 (Ultralytics), OpenCV, PyQt6, NumPy, Telegram Bot API

## Setup
```bash
pip install ultralytics opencv-python pyqt6 numpy requests
# Add your Telegram token and chat ID to config.py
python ui.py
```

> Swap `cv2.VideoCapture('test_fire.mp4')` to `cv2.VideoCapture(0)` for live webcam input.
