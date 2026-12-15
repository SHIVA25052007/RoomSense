"""YOLOv8 room-object detection with two interchangeable backends.

Default (recommended): OpenCV DNN reading a YOLOv8n ONNX model. It needs no
PyTorch, starts quickly and is easy to install on a student laptop.

Optional: Ultralytics ``.pt`` models, useful if the team installs PyTorch or
fine-tunes a room-specific detector. The backend is selected with
``ROOMSENSE_YOLO_BACKEND`` (auto/opencv/ultralytics).

Only a curated set of COCO classes is surfaced. People are intentionally
excluded from RoomSense results.

The model is downloaded on first use into ``models/`` and can be replaced with
any YOLOv8 detection ONNX export with the same output layout.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from flask import current_app

logger = logging.getLogger(__name__)

COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
    "truck", "boat", "traffic light", "fire hydrant", "stop sign",
    "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag",
    "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon",
    "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
]

# class_name -> (display label, category, icon)
ROOM_CLASSES: dict[str, tuple[str, str, str]] = {
    "bed": ("Bed", "furniture", "bed"),
    "chair": ("Chair", "furniture", "chair"),
    "couch": ("Sofa", "furniture", "sofa"),
    "bench": ("Bench", "furniture", "chair"),
    "dining table": ("Table", "furniture", "table"),
    "tv": ("TV", "media", "tv"),
    "laptop": ("Laptop", "study", "laptop"),
    "book": ("Book", "study", "book"),
    "keyboard": ("Keyboard", "study", "keyboard"),
    "mouse": ("Mouse", "study", "laptop"),
    "cell phone": ("Phone", "study", "phone"),
    "cup": ("Cup", "everyday", "cup"),
    "bottle": ("Bottle", "everyday", "bottle"),
    "bowl": ("Bowl", "kitchen", "bowl"),
    "refrigerator": ("Fridge", "kitchen", "fridge"),
    "microwave": ("Microwave", "kitchen", "appliance"),
    "oven": ("Oven", "kitchen", "appliance"),
    "toaster": ("Toaster", "kitchen", "appliance"),
    "sink": ("Sink", "kitchen", "sink"),
    "toilet": ("Toilet", "bathroom", "bathroom"),
    "backpack": ("Backpack", "storage", "bag"),
    "handbag": ("Handbag", "storage", "bag"),
    "suitcase": ("Suitcase", "storage", "bag"),
    "potted plant": ("Plant", "decor", "plant"),
    "vase": ("Vase", "decor", "vase"),
    "clock": ("Clock", "decor", "clock"),
    "teddy bear": ("Soft toy", "decor", "toy"),
    "remote": ("Remote", "media", "remote"),
    "umbrella": ("Umbrella", "everyday", "umbrella"),
    "scissors": ("Scissors", "everyday", "scissors"),
    "toothbrush": ("Toothbrush", "bathroom", "toothbrush"),
    "hair drier": ("Hair dryer", "bathroom", "appliance"),
}


class DetectorError(RuntimeError):
    """Raised when the YOLO model cannot be loaded or used."""


def get_catalog() -> list[dict[str, str]]:
    """Supported labels, used by the correction UI and docs."""
    return sorted(
        (
            {
                "class_name": class_name,
                "label": label,
                "category": category,
                "icon": icon,
            }
            for class_name, (label, category, icon) in ROOM_CLASSES.items()
        ),
        key=lambda item: item["label"].lower(),
    )


def get_class_info(class_name: str) -> dict[str, str] | None:
    entry = ROOM_CLASSES.get(class_name)
    if not entry:
        return None
    label, category, icon = entry
    return {
        "class_name": class_name,
        "label": label,
        "category": category,
        "icon": icon,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(
    url: str,
    destination: Path,
    *,
    expected_sha256: str | None = None,
    minimum_bytes: int = 1_000_000,
    label: str = "YOLO model",
) -> None:
    if not url:
        raise DetectorError(f"No download URL is configured for the {label}.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "RoomSense/1.0 (iQOO Builders Cup prototype)"},
    )
    logger.info("Downloading %s to %s", label, destination)
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            with temporary.open("wb") as handle:
                shutil.copyfileobj(response, handle)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        temporary.unlink(missing_ok=True)
        raise DetectorError(
            f"Could not download the {label}. Check your internet connection or run "
            "`python scripts/download_model.py`. "
            f"Details: {exc}"
        ) from exc

    if not temporary.exists() or temporary.stat().st_size < minimum_bytes:
        temporary.unlink(missing_ok=True)
        raise DetectorError(f"The downloaded {label} looks incomplete. Please try again.")

    if expected_sha256:
        actual = _sha256(temporary)
        if actual.lower() != expected_sha256.lower():
            temporary.unlink(missing_ok=True)
            raise DetectorError(
                f"The downloaded {label} failed its integrity check. Please download it "
                "again from a trusted source."
            )
    temporary.replace(destination)


def _letterbox(
    image: np.ndarray, new_size: int = 640, color: tuple[int, int, int] = (114, 114, 114)
) -> tuple[np.ndarray, float, int, int]:
    """Resize with unchanged aspect ratio, then pad to a square."""
    height, width = image.shape[:2]
    ratio = min(new_size / height, new_size / width)
    new_width, new_height = round(width * ratio), round(height * ratio)
    resized = cv2.resize(
        image, (new_width, new_height), interpolation=cv2.INTER_LINEAR
    )
    pad_width = new_size - new_width
    pad_height = new_size - new_height
    left = pad_width // 2
    right = pad_width - left
    top = pad_height // 2
    bottom = pad_height - top
    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color
    )
    return padded, ratio, left, top


class RoomDetector:
    """Lazily-loaded YOLOv8 detector with an OpenCV DNN default."""

    def __init__(
        self,
        *,
        backend: str = "auto",
        onnx_path: str | Path,
        onnx_url: str = "",
        onnx_sha256: str = "",
        model_path: str | Path,
        confidence: float = 0.35,
        iou: float = 0.45,
        image_size: int = 640,
        device: str = "cpu",
        auto_download: bool = True,
        weights_url: str = "",
    ) -> None:
        self.backend_mode = backend if backend in {"auto", "opencv", "ultralytics"} else "auto"
        self.onnx_path = Path(onnx_path).expanduser().resolve()
        self.onnx_url = onnx_url
        self.onnx_sha256 = onnx_sha256
        self.model_path = Path(model_path).expanduser().resolve()
        self.confidence = float(confidence)
        self.iou = float(iou)
        self.image_size = int(image_size)
        self.device = device or "cpu"
        self.auto_download = auto_download
        self.weights_url = weights_url

        self._net: Any | None = None
        self._model: Any | None = None
        self._active_backend: str | None = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self.state = "idle"
        self.error: str | None = None

    @property
    def key(self) -> tuple[Any, ...]:
        return (
            self.backend_mode,
            str(self.onnx_path),
            self.onnx_url,
            self.onnx_sha256,
            str(self.model_path),
            self.confidence,
            self.iou,
            self.image_size,
            self.device,
            self.auto_download,
            self.weights_url,
        )

    @property
    def backend_label(self) -> str:
        if self._active_backend == "opencv":
            return "YOLOv8n ONNX · OpenCV DNN"
        if self._active_backend == "ultralytics":
            return "YOLOv8n · Ultralytics"
        if self.backend_mode == "opencv" or (
            self.backend_mode == "auto"
            and (self.onnx_path.exists() or self.auto_download)
        ):
            return "YOLOv8n ONNX · OpenCV DNN"
        return "YOLOv8n · Ultralytics"

    def _ensure_onnx_weights(self) -> None:
        if self.onnx_path.exists() and self.onnx_path.stat().st_size > 1_000_000:
            return
        if not self.auto_download:
            raise DetectorError(
                f"YOLO ONNX weights were not found at {self.onnx_path}. "
                "Run `python scripts/download_model.py`."
            )
        _download_file(
            self.onnx_url,
            self.onnx_path,
            expected_sha256=self.onnx_sha256,
            label="YOLOv8n ONNX model",
        )

    def _load_opencv(self) -> None:
        self._ensure_onnx_weights()
        try:
            net = cv2.dnn.readNetFromONNX(str(self.onnx_path))
            net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
            net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        except cv2.error as exc:
            raise DetectorError(
                "The YOLO ONNX model could not be loaded by OpenCV. The file may be "
                f"corrupt. Details: {exc}"
            ) from exc
        self._net = net
        self._active_backend = "opencv"
        self.state = "ready"
        logger.info("RoomSense detector ready (OpenCV DNN): %s", self.onnx_path)

    def _ensure_pt_weights(self) -> None:
        if self.model_path.exists() and self.model_path.stat().st_size > 1_000_000:
            return
        if not self.auto_download:
            raise DetectorError(
                f"YOLO weights were not found at {self.model_path}. "
                "Run `python scripts/download_model.py --pt`."
            )
        _download_file(
            self.weights_url,
            self.model_path,
            label="YOLOv8n PyTorch model",
        )

    def _load_ultralytics(self) -> None:
        try:
            from ultralytics import YOLO  # type: ignore
        except Exception as exc:
            raise DetectorError(
                "The Ultralytics backend is unavailable. Install it with "
                "`pip install -r requirements-ultralytics.txt`. "
                f"Details: {exc}"
            ) from exc
        self._ensure_pt_weights()
        try:
            self._model = YOLO(str(self.model_path))
        except Exception as exc:
            raise DetectorError(
                f"The YOLO PyTorch model could not be loaded: {exc}"
            ) from exc
        self._active_backend = "ultralytics"
        self.state = "ready"
        logger.info("RoomSense detector ready (Ultralytics): %s", self.model_path)

    def ensure_loaded(self) -> None:
        """Load the preferred backend once. Raises DetectorError."""
        if self.state == "ready":
            return
        with self._load_lock:
            if self.state == "ready":
                return
            self.state = "loading"
            self.error = None
            errors: list[str] = []

            if self.backend_mode == "opencv":
                try:
                    self._load_opencv()
                    return
                except Exception as exc:
                    self.state = "error"
                    self.error = str(exc)
                    logger.warning("OpenCV detector unavailable: %s", exc)
                    raise DetectorError(str(exc)) from exc

            if self.backend_mode == "ultralytics":
                try:
                    self._load_ultralytics()
                    return
                except Exception as exc:
                    self.state = "error"
                    self.error = str(exc)
                    logger.warning("Ultralytics detector unavailable: %s", exc)
                    raise DetectorError(str(exc)) from exc

            # auto: prefer OpenCV DNN, then try Ultralytics if that is the only
            # usable option. A blocked PyTorch DLL must not take down the app.
            try:
                self._load_opencv()
                return
            except Exception as exc:
                errors.append(str(exc))
                logger.warning("OpenCV detector unavailable: %s", exc)

            if self.model_path.exists() or self.weights_url:
                try:
                    self._load_ultralytics()
                    return
                except Exception as exc:
                    errors.append(str(exc))
                    logger.warning("Ultralytics fallback unavailable: %s", exc)

            self.state = "error"
            self.error = " ".join(errors) or (
                "No YOLO model could be loaded. Run `python scripts/download_model.py`."
            )
            raise DetectorError(self.error)

    def _detect_opencv(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        height, width = image_bgr.shape[:2]
        prepared, ratio, pad_left, pad_top = _letterbox(
            image_bgr, new_size=self.image_size
        )
        blob = cv2.dnn.blobFromImage(
            prepared,
            scalefactor=1 / 255.0,
            size=(self.image_size, self.image_size),
            swapRB=True,
            crop=False,
        )
        with self._inference_lock:
            self._net.setInput(blob)  # type: ignore[union-attr]
            output = self._net.forward()  # type: ignore[union-attr]

        if isinstance(output, (list, tuple)):
            output = output[0]
        predictions = np.asarray(output)
        if predictions.ndim == 3:
            predictions = predictions[0]
        if predictions.ndim != 2:
            raise DetectorError("The YOLO model returned an unexpected output shape.")

        expected_columns = 4 + len(COCO_NAMES)
        if predictions.shape[0] == expected_columns and predictions.shape[1] != expected_columns:
            predictions = predictions.T
        if predictions.shape[1] < expected_columns:
            raise DetectorError("The YOLO model returned an unexpected number of columns.")

        boxes_raw = predictions[:, :4].astype(np.float32)
        class_scores = predictions[:, 4:expected_columns].astype(np.float32)
        class_ids = np.argmax(class_scores, axis=1)
        confidences = class_scores[np.arange(class_scores.shape[0]), class_ids]

        mask = confidences >= self.confidence
        if not np.any(mask):
            return []
        boxes_raw = boxes_raw[mask]
        class_ids = class_ids[mask]
        confidences = confidences[mask]

        # Convert centre-x, centre-y, width, height from letterboxed coordinates
        # back to the original image.
        centres = boxes_raw[:, :2]
        sizes = boxes_raw[:, 2:4]
        top_left = centres - sizes / 2
        top_left[:, 0] = (top_left[:, 0] - pad_left) / ratio
        top_left[:, 1] = (top_left[:, 1] - pad_top) / ratio
        sizes[:, 0] = sizes[:, 0] / ratio
        sizes[:, 1] = sizes[:, 1] / ratio

        # Class-aware NMS. OpenCV's NMSBoxes itself is class-agnostic, so run it
        # per class to avoid suppressing a chair behind a table.
        kept_boxes: list[list[float]] = []
        kept_scores: list[float] = []
        kept_classes: list[int] = []
        for class_id in np.unique(class_ids):
            indices = np.where(class_ids == class_id)[0]
            class_boxes = [
                [
                    float(max(0, top_left[index, 0])),
                    float(max(0, top_left[index, 1])),
                    float(max(0, sizes[index, 0])),
                    float(max(0, sizes[index, 1])),
                ]
                for index in indices
            ]
            class_scores_list = [float(value) for value in confidences[indices]]
            selected = cv2.dnn.NMSBoxes(
                class_boxes,
                class_scores_list,
                self.confidence,
                self.iou,
            )
            if selected is None or len(selected) == 0:
                continue
            for position in np.array(selected).flatten():
                local_index = int(position)
                source_index = int(indices[local_index])
                kept_boxes.append(class_boxes[local_index])
                kept_scores.append(float(confidences[source_index]))
                kept_classes.append(int(class_id))

        detections: list[dict[str, Any]] = []
        for (box, score, class_id) in zip(kept_boxes, kept_scores, kept_classes):
            if class_id >= len(COCO_NAMES):
                continue
            info = get_class_info(COCO_NAMES[class_id])
            if info is None:
                continue
            x1, y1, box_width, box_height = box
            x1 = max(0.0, min(x1, width - 1))
            y1 = max(0.0, min(y1, height - 1))
            x2 = max(x1, min(x1 + box_width, width))
            y2 = max(y1, min(y1 + box_height, height))
            normalized_width = (x2 - x1) / width
            normalized_height = (y2 - y1) / height
            if normalized_width <= 0.005 or normalized_height <= 0.005:
                continue
            detections.append(
                {
                    **info,
                    "confidence": round(score, 3),
                    "x": round(x1 / width, 4),
                    "y": round(y1 / height, 4),
                    "width": round(normalized_width, 4),
                    "height": round(normalized_height, 4),
                    "source": "model",
                }
            )

        detections.sort(key=lambda item: item["confidence"], reverse=True)
        return detections[:30]

    def _detect_ultralytics(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        height, width = image_bgr.shape[:2]
        try:
            with self._inference_lock:
                results = self._model.predict(  # type: ignore[union-attr]
                    source=image_bgr,
                    conf=self.confidence,
                    iou=self.iou,
                    imgsz=self.image_size,
                    device=self.device,
                    verbose=False,
                )
        except Exception as exc:  # pragma: no cover - depends on torch
            logger.exception("YOLO inference failed")
            raise DetectorError(f"Object detection failed: {exc}") from exc

        if not results:
            return []
        result = results[0]
        names = getattr(result, "names", {}) or {}
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            return []

        detections: list[dict[str, Any]] = []
        for box in boxes:
            try:
                class_id = int(box.cls[0].item())
                class_name = names.get(class_id) if isinstance(names, dict) else names[class_id]
                info = get_class_info(str(class_name)) if class_name else None
                if info is None:
                    continue
                confidence = float(box.conf[0].item())
                if confidence < self.confidence:
                    continue
                x1, y1, x2, y2 = [float(value) for value in box.xyxy[0].tolist()]
                x1 = max(0.0, min(x1, width - 1))
                y1 = max(0.0, min(y1, height - 1))
                x2 = max(0.0, min(x2, width))
                y2 = max(0.0, min(y2, height))
                box_width = (x2 - x1) / width
                box_height = (y2 - y1) / height
                if box_width <= 0.005 or box_height <= 0.005:
                    continue
                detections.append(
                    {
                        **info,
                        "confidence": round(confidence, 3),
                        "x": round(x1 / width, 4),
                        "y": round(y1 / height, 4),
                        "width": round(box_width, 4),
                        "height": round(box_height, 4),
                        "source": "model",
                    }
                )
            except (AttributeError, IndexError, TypeError, ValueError):
                logger.debug("Skipping malformed detection box", exc_info=True)
                continue

        detections.sort(key=lambda item: item["confidence"], reverse=True)
        return detections[:30]

    def detect(self, image_bgr: Any) -> list[dict[str, Any]]:
        """Return curated detections with normalised boxes."""
        if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
            raise DetectorError("The uploaded image could not be read.")
        self.ensure_loaded()
        height, width = image_bgr.shape[:2]
        if width < 10 or height < 10:
            raise DetectorError("The uploaded image is too small to analyse.")
        if self._active_backend == "opencv":
            return self._detect_opencv(image_bgr)
        if self._active_backend == "ultralytics":
            return self._detect_ultralytics(image_bgr)
        raise DetectorError("No object detection backend is ready.")

    def status(self) -> dict[str, Any]:
        state = self.state
        message = {
            "idle": "The vision model will load on the first scan.",
            "loading": "The vision model is loading.",
            "ready": f"{self.backend_label} is ready.",
            "error": "Object detection is unavailable. General suggestions still work.",
        }.get(state, "")
        model_name = (
            self.onnx_path.name
            if self.backend_label.startswith("YOLOv8n ONNX")
            else self.model_path.name
        )
        return {
            "state": state,
            "available": state == "ready",
            "backend": self.backend_label,
            "configured_backend": self.backend_mode,
            "model": model_name,
            "model_present": (
                self.onnx_path.exists()
                if self.backend_label.startswith("YOLOv8n ONNX")
                else self.model_path.exists()
            ),
            "device": self.device,
            "confidence": self.confidence,
            "supported_classes": len(ROOM_CLASSES),
            "message": message,
            "error": self.error,
        }


_detector: RoomDetector | None = None
_detector_lock = threading.Lock()


def get_detector(config: dict[str, Any] | None = None) -> RoomDetector:
    """Return the app-wide detector for the active configuration."""
    if config is None:
        config = current_app.config
    candidate = RoomDetector(
        backend=config["YOLO_BACKEND"],
        onnx_path=config["YOLO_ONNX_PATH"],
        onnx_url=config["YOLO_ONNX_URL"],
        onnx_sha256=config["YOLO_ONNX_SHA256"],
        model_path=config["YOLO_MODEL_PATH"],
        confidence=config["YOLO_CONFIDENCE"],
        iou=config["YOLO_IOU"],
        image_size=config["YOLO_IMAGE_SIZE"],
        device=config["YOLO_DEVICE"],
        auto_download=config["YOLO_AUTO_DOWNLOAD"],
        weights_url=config["YOLO_WEIGHTS_URL"],
    )
    global _detector
    with _detector_lock:
        if _detector is None or _detector.key != candidate.key:
            _detector = candidate
        return _detector


def reset_detector() -> None:
    """Clear the cached detector (used by tests)."""
    global _detector
    with _detector_lock:
        _detector = None
