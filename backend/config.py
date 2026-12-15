"""Application configuration for RoomSense.

Values can be overridden with environment variables or a local ``.env`` file.
The defaults are safe for local development: the database and uploaded images
live inside the git-ignored ``instance/`` folder.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _path_from_env(name: str, default: Path) -> Path:
    """Return an absolute path from an optional environment variable."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default.resolve()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


def _int_from_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _float_from_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _bool_from_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


class Config:
    """Default Flask configuration."""

    APP_NAME = "RoomSense"
    APP_VERSION = "1.0.0"

    SECRET_KEY = os.environ.get(
        "ROOMSENSE_SECRET_KEY", "roomsense-local-dev-key-change-me"
    )
    JSON_SORT_KEYS = False

    # Storage
    DATABASE = str(_path_from_env("ROOMSENSE_DATABASE", BASE_DIR / "instance" / "roomsense.sqlite3"))
    UPLOAD_FOLDER = str(_path_from_env("ROOMSENSE_UPLOAD_FOLDER", BASE_DIR / "instance" / "uploads"))
    MAX_CONTENT_LENGTH = _int_from_env("ROOMSENSE_MAX_UPLOAD_MB", 12) * 1024 * 1024
    IMAGE_MAX_DIM = _int_from_env("ROOMSENSE_IMAGE_MAX_DIM", 1600)
    THUMBNAIL_MAX_DIM = _int_from_env("ROOMSENSE_THUMBNAIL_MAX_DIM", 560)

    # Detection
    # auto: use the lightweight OpenCV DNN ONNX backend, with Ultralytics as a
    # fallback when a .pt model is available. Set to "opencv" or "ultralytics"
    # to force a backend.
    YOLO_BACKEND = os.environ.get("ROOMSENSE_YOLO_BACKEND", "auto").strip().lower() or "auto"
    YOLO_ONNX_PATH = str(
        _path_from_env("ROOMSENSE_YOLO_ONNX", BASE_DIR / "models" / "yolov8n.onnx")
    )
    YOLO_ONNX_URL = os.environ.get(
        "ROOMSENSE_YOLO_ONNX_URL",
        "https://huggingface.co/webml/yolov8n/resolve/main/onnx/yolov8n.onnx?download=true",
    )
    YOLO_ONNX_SHA256 = os.environ.get(
        "ROOMSENSE_YOLO_ONNX_SHA256",
        "190ba5f1e61411a001683e349d6b2cdb0804c0dc67a5e34cd8ff6fd00ee54b4d",
    )
    YOLO_MODEL_PATH = str(_path_from_env("ROOMSENSE_YOLO_MODEL", BASE_DIR / "models" / "yolov8n.pt"))
    YOLO_CONFIDENCE = _float_from_env("ROOMSENSE_YOLO_CONFIDENCE", 0.35)
    YOLO_IOU = _float_from_env("ROOMSENSE_YOLO_IOU", 0.45)
    YOLO_IMAGE_SIZE = _int_from_env("ROOMSENSE_YOLO_IMAGE_SIZE", 640)
    YOLO_DEVICE = os.environ.get("ROOMSENSE_YOLO_DEVICE", "cpu").strip() or "cpu"
    YOLO_AUTO_DOWNLOAD = _bool_from_env("ROOMSENSE_YOLO_AUTO_DOWNLOAD", True)
    YOLO_WEIGHTS_URL = os.environ.get(
        "ROOMSENSE_YOLO_WEIGHTS_URL",
        "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt",
    )

    # Optional privacy retention. 0 means the user is always in control.
    RETENTION_DAYS = _int_from_env("ROOMSENSE_RETENTION_DAYS", 0)

    # Requests over HTTPS in production; required for phone camera access.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
