"""Image validation, storage and OpenCV-powered visual metrics.

Uploaded photos are re-encoded with Pillow. This strips EXIF metadata (including
GPS data) and normalises phone rotation. OpenCV then computes approximate
brightness, contrast, sharpness and visual-density signals used by the rules
engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 45_000_000
SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP"}


class ImageValidationError(ValueError):
    """A user-facing image validation problem."""


@dataclass
class StoredImage:
    image_bgr: np.ndarray
    width: int
    height: int
    image_filename: str
    thumbnail_filename: str
    metrics: dict[str, Any]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def prepare_upload(file_storage, *, max_bytes: int, max_dim: int) -> Image.Image:
    """Read, validate, rotate and downscale an uploaded image."""
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise ImageValidationError("Choose a room photo to scan.")
    raw = file_storage.read(max_bytes + 1)
    if not raw:
        raise ImageValidationError("That image appears to be empty. Try another photo.")
    if len(raw) > max_bytes:
        raise ImageValidationError(
            f"That photo is larger than the {max_bytes // (1024 * 1024)} MB limit. "
            "Try a smaller image."
        )

    try:
        with Image.open(BytesIO(raw)) as opened:
            if (opened.format or "").upper() not in SUPPORTED_FORMATS:
                raise ImageValidationError(
                    "Please use a JPEG, PNG or WebP image. HEIC photos should be "
                    "converted or captured through the in-app camera."
                )
            opened.load()
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except ImageValidationError:
        raise
    except Image.DecompressionBombError as exc:
        raise ImageValidationError(
            "That image is extremely large. Please choose a normal phone photo."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError(
            "That file could not be read as an image. Try a different photo."
        ) from exc

    width, height = image.size
    if width < 240 or height < 240:
        raise ImageValidationError(
            "That image is too small to analyse. Use a photo at least 240 × 240 pixels."
        )
    if width * height > 40_000_000:
        raise ImageValidationError(
            "That photo is too large to process. Please choose a smaller image."
        )

    longest_side = max(width, height)
    if longest_side > max_dim:
        scale = max_dim / longest_side
        image = image.resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            Image.Resampling.LANCZOS,
        )
    return image


def compute_metrics(image_bgr: np.ndarray) -> dict[str, Any]:
    """Approximate image conditions with explainable OpenCV measurements."""
    if image_bgr is None or image_bgr.size == 0:
        raise ImageValidationError("The image could not be read for analysis.")

    height, width = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)

    mean_brightness = float(np.mean(gray))
    contrast = float(np.std(gray))
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    edges = cv2.Canny(gray, 70, 160)
    edge_density = float(np.count_nonzero(edges)) / (width * height)
    lower_band = edges[int(height * 0.62) :, :]
    lower_edge_density = (
        float(np.count_nonzero(lower_band)) / lower_band.size if lower_band.size else 0.0
    )

    dark_ratio = float(np.count_nonzero(gray < 50)) / (width * height)
    bright_ratio = float(np.count_nonzero(gray > 220)) / (width * height)
    saturation = float(np.mean(hsv[:, :, 1]))

    sharpness_score = _clamp(40 + min(sharpness, 320) * 0.2, 30, 98)
    exposure_score = _clamp(100 - abs(mean_brightness - 145) * 0.62, 25, 100)
    if dark_ratio > 0.35:
        exposure_score -= 12
    if bright_ratio > 0.25:
        exposure_score -= 10
    photo_quality = round(_clamp(sharpness_score * 0.55 + exposure_score * 0.45, 20, 98))

    if sharpness < 45:
        sharpness_label = "soft"
    elif sharpness < 130:
        sharpness_label = "clear"
    else:
        sharpness_label = "crisp"

    if mean_brightness < 80:
        light_level = "dim"
    elif mean_brightness < 105:
        light_level = "low"
    elif mean_brightness > 205:
        light_level = "bright"
    else:
        light_level = "balanced"

    return {
        "brightness": round(mean_brightness, 1),
        "contrast": round(contrast, 1),
        "sharpness": round(sharpness, 1),
        "sharpness_label": sharpness_label,
        "edge_density": round(edge_density, 4),
        "lower_edge_density": round(lower_edge_density, 4),
        "dark_ratio": round(dark_ratio, 3),
        "bright_ratio": round(bright_ratio, 3),
        "saturation": round(saturation, 1),
        "photo_quality": photo_quality,
        "light_level": light_level,
        "image_width": width,
        "image_height": height,
    }


def store_image(
    image: Image.Image,
    *,
    scan_id: str,
    upload_folder: str | Path,
    thumbnail_max_dim: int = 560,
) -> StoredImage:
    """Write normalised JPEGs and return pixels plus OpenCV metrics."""
    folder = Path(upload_folder)
    folder.mkdir(parents=True, exist_ok=True)
    image_filename = f"{scan_id}.jpg"
    thumbnail_filename = f"{scan_id}_thumb.jpg"
    image_path = folder / image_filename
    thumbnail_path = folder / thumbnail_filename

    image.save(
        image_path,
        format="JPEG",
        quality=88,
        optimize=True,
        progressive=True,
    )
    thumbnail = image.copy()
    thumbnail.thumbnail((thumbnail_max_dim, thumbnail_max_dim), Image.Resampling.LANCZOS)
    thumbnail.save(
        thumbnail_path,
        format="JPEG",
        quality=82,
        optimize=True,
        progressive=True,
    )

    # Read the bytes that were actually stored so OpenCV and YOLO see exactly
    # what the user's history will show.
    encoded = np.frombuffer(image_path.read_bytes(), dtype=np.uint8)
    image_bgr = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if image_bgr is None:
        image_path.unlink(missing_ok=True)
        thumbnail_path.unlink(missing_ok=True)
        raise ImageValidationError("The image could not be prepared for analysis.")

    metrics = compute_metrics(image_bgr)
    height, width = image_bgr.shape[:2]
    return StoredImage(
        image_bgr=image_bgr,
        width=width,
        height=height,
        image_filename=image_filename,
        thumbnail_filename=thumbnail_filename,
        metrics=metrics,
    )


def remove_files(upload_folder: str | Path, filenames: list[str | None]) -> None:
    """Safely remove stored scan files (never escape the upload folder)."""
    folder = Path(upload_folder).resolve()
    for filename in filenames:
        if not filename:
            continue
        candidate = (folder / Path(filename).name).resolve()
        if candidate.parent != folder:
            continue
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass
