"""Real-model smoke test for RoomSense.

Loads the configured YOLO detector (ONNX/OpenCV by default), runs it on the
bundled demo room photo, and prints the detections. This deliberately does not
use a fake detector, so it verifies the actual weights and OpenCV DNN path.

Usage:
    python scripts/smoke_test.py
    python scripts/smoke_test.py --image path/to/room.jpg
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from backend.config import Config  # noqa: E402
from backend.detector import DetectorError, RoomDetector  # noqa: E402

DEFAULT_IMAGE = ROOT / "frontend" / "assets" / "hero-room.jpg"


def build_detector() -> RoomDetector:
    return RoomDetector(
        backend=Config.YOLO_BACKEND,
        onnx_path=Config.YOLO_ONNX_PATH,
        onnx_url=Config.YOLO_ONNX_URL,
        onnx_sha256=Config.YOLO_ONNX_SHA256,
        model_path=Config.YOLO_MODEL_PATH,
        confidence=Config.YOLO_CONFIDENCE,
        iou=Config.YOLO_IOU,
        image_size=Config.YOLO_IMAGE_SIZE,
        device=Config.YOLO_DEVICE,
        auto_download=Config.YOLO_AUTO_DOWNLOAD,
        weights_url=Config.YOLO_WEIGHTS_URL,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the real room detector on an image.")
    parser.add_argument(
        "--image",
        default=str(DEFAULT_IMAGE),
        help="Photo to analyse (default: frontend/assets/hero-room.jpg)",
    )
    args = parser.parse_args()

    image_path = Path(args.image).expanduser().resolve()
    if not image_path.exists():
        print(f"Image not found: {image_path}")
        return 1

    image = cv2.imread(str(image_path))
    if image is None:
        print(f"Could not read image: {image_path}")
        return 1

    detector = build_detector()
    print(f"Image: {image_path} ({image.shape[1]} x {image.shape[0]})")
    print(f"Configured backend: {Config.YOLO_BACKEND}")

    try:
        detector.ensure_loaded()
    except DetectorError as exc:
        print(f"Detector unavailable: {exc}")
        print(f"Status: {detector.status().get('state')} - {detector.status().get('error')}")
        return 1

    status = detector.status()
    print(f"Active backend: {status['backend']}")
    print(f"Model: {status['model']} (present: {status['model_present']})")

    try:
        detections = detector.detect(image)
    except DetectorError as exc:
        print(f"Detection failed: {exc}")
        return 1

    print(f"Detections: {len(detections)}")
    for item in detections:
        print(
            f"  {item['label']:<10} {item['confidence']:.2f}  "
            f"x={item['x']:.3f} y={item['y']:.3f} "
            f"w={item['width']:.3f} h={item['height']:.3f}"
        )

    if not detections:
        print(
            "No supported room objects were detected. Try another room photo "
            "or check the confidence threshold."
        )
        return 2

    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
