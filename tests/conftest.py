"""Shared pytest fixtures for the RoomSense API tests.

The API tests replace the YOLO detector with a deterministic fake. This keeps
them fast and independent of model downloads, while still exercising the real
image validation, SQLite persistence, recommendation engine and file handling.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backend.app as app_module  # noqa: E402
import backend.scan_service as scan_service  # noqa: E402
from backend.app import create_app  # noqa: E402

SAMPLE_DETECTIONS = [
    {
        "class_name": "chair",
        "label": "Chair",
        "confidence": 0.91,
        "x": 0.42,
        "y": 0.68,
        "width": 0.14,
        "height": 0.22,
        "source": "model",
    },
    {
        "class_name": "backpack",
        "label": "Backpack",
        "confidence": 0.77,
        "x": 0.22,
        "y": 0.62,
        "width": 0.12,
        "height": 0.18,
        "source": "model",
    },
    {
        "class_name": "dining table",
        "label": "Table",
        "confidence": 0.86,
        "x": 0.48,
        "y": 0.48,
        "width": 0.30,
        "height": 0.24,
        "source": "model",
    },
    {
        "class_name": "laptop",
        "label": "Laptop",
        "confidence": 0.72,
        "x": 0.52,
        "y": 0.46,
        "width": 0.12,
        "height": 0.09,
        "source": "model",
    },
    {
        "class_name": "cup",
        "label": "Cup",
        "confidence": 0.69,
        "x": 0.60,
        "y": 0.47,
        "width": 0.05,
        "height": 0.05,
        "source": "model",
    },
]


class FakeDetector:
    """Small stand-in for RoomDetector used by API tests."""

    def __init__(self, detections=None):
        self._detections = [dict(item) for item in (detections or SAMPLE_DETECTIONS)]
        self.loaded = False

    def detect(self, _image_bgr):
        self.loaded = True
        return [dict(item) for item in self._detections]

    def ensure_loaded(self):
        self.loaded = True

    def status(self):
        return {
            "state": "ready",
            "available": True,
            "backend": "Fake detector (pytest)",
            "configured_backend": "fake",
            "model": "fake",
            "model_present": True,
            "device": "cpu",
            "confidence": 0.35,
            "supported_classes": 32,
            "message": "Fake detector is ready.",
            "error": None,
        }


def make_image_bytes(size=(900, 700), color=(238, 231, 216)) -> bytes:
    """A simple JPEG that passes upload validation and has visible edges."""
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 240, 500, 660), fill=(188, 204, 190), outline=(60, 90, 74), width=8)
    draw.rectangle((540, 310, 840, 640), fill=(212, 172, 132), outline=(120, 84, 50), width=8)
    draw.line((0, 655, 899, 655), fill=(70, 84, 76), width=10)
    draw.ellipse((620, 90, 760, 230), fill=(247, 232, 197), outline=(140, 120, 84), width=6)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def post_scan(
    client,
    *,
    goal="organise",
    room_name="Study corner",
    consent="true",
    image_bytes=None,
    filename="room.jpg",
):
    data = {
        "image": (io.BytesIO(image_bytes if image_bytes is not None else make_image_bytes()), filename),
        "goal": goal,
        "room_name": room_name,
        "consent": consent,
    }
    return client.post("/api/scans", data=data, content_type="multipart/form-data")


@pytest.fixture
def fake_detector():
    return FakeDetector()


@pytest.fixture
def app(tmp_path, monkeypatch, fake_detector):
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "roomsense-test-key",
            "DATABASE": str(tmp_path / "roomsense-test.sqlite3"),
            "UPLOAD_FOLDER": str(tmp_path / "uploads"),
            "YOLO_AUTO_DOWNLOAD": False,
            "YOLO_BACKEND": "opencv",
        }
    )
    monkeypatch.setattr(scan_service, "get_detector", lambda: fake_detector)
    monkeypatch.setattr(app_module, "get_detector", lambda: fake_detector)
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def sample_scan(client):
    response = post_scan(client)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["scan"]
