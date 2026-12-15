"""Orchestration for scan creation, correction and API serialisation."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from flask import current_app

from . import database
from .detector import DetectorError, get_catalog, get_class_info, get_detector
from .image_utils import (
    ImageValidationError,
    prepare_upload,
    remove_files,
    store_image,
)
from .recommendations import (
    CATEGORY_LABEL,
    DISCLAIMER,
    RECOMMENDATION_CATEGORIES,
    build_report,
    get_goal,
)

logger = logging.getLogger(__name__)


class ScanValidationError(ValueError):
    """A user-facing request validation error."""


def _clean_room_name(raw: str | None) -> str:
    if not raw:
        return "My room"
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw)).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:60] or "My room"


def create_scan_from_upload(
    *,
    image_file,
    goal: str,
    room_name: str | None,
    consent: bool,
    detector=None,
) -> dict[str, Any]:
    """Validate, analyse and persist a room scan.

    A detector failure is recorded as a visible warning instead of failing the
    whole scan, so the user still gets the general, image-based guidance.
    """
    goal_info = get_goal(goal)
    if goal_info is None:
        raise ScanValidationError("Choose a valid room goal before scanning.")
    if not consent:
        raise ScanValidationError(
            "Please confirm that you have permission to analyse this room photo."
        )

    scan_id = uuid.uuid4().hex
    upload_folder = current_app.config["UPLOAD_FOLDER"]
    image = prepare_upload(
        image_file,
        max_bytes=current_app.config["MAX_CONTENT_LENGTH"],
        max_dim=current_app.config["IMAGE_MAX_DIM"],
    )

    stored = None
    try:
        stored = store_image(
            image,
            scan_id=scan_id,
            upload_folder=upload_folder,
            thumbnail_max_dim=current_app.config["THUMBNAIL_MAX_DIM"],
        )

        detections: list[dict[str, Any]] = []
        detection_error: str | None = None
        try:
            active_detector = detector if detector is not None else get_detector()
            detections = active_detector.detect(stored.image_bgr)
        except DetectorError as exc:
            detection_error = str(exc)
            logger.warning("Scan %s completed without object detection: %s", scan_id, exc)

        analysis, recommendations = build_report(
            detections,
            stored.metrics,
            goal,
            detection_error=detection_error,
        )

        scan = database.create_scan(
            scan_id=scan_id,
            room_name=_clean_room_name(room_name),
            goal=goal,
            image_filename=stored.image_filename,
            thumbnail_filename=stored.thumbnail_filename,
            image_width=stored.width,
            image_height=stored.height,
            score=analysis["score"],
            analysis=analysis,
            summary=analysis["summary"],
            detections=detections,
            recommendations=recommendations,
            consent_at=database.utc_now(),
        )
        return serialize_scan(scan)
    except (ImageValidationError, ScanValidationError):
        if stored is not None:
            remove_files(upload_folder, [stored.image_filename, stored.thumbnail_filename])
        raise
    except Exception:
        if stored is not None:
            remove_files(upload_folder, [stored.image_filename, stored.thumbnail_filename])
        raise


def recompute_scan(scan_id: str) -> dict[str, Any] | None:
    """Re-run rules after detections are corrected by the user."""
    scan = database.get_scan(scan_id)
    if scan is None:
        return None
    metrics = scan["analysis"].get("metrics", {})
    detection_error = scan["analysis"].get("detection_error")
    if scan["detections"]:
        # The model may have failed, but user-provided objects are still useful.
        detection_error = None
    analysis, recommendations = build_report(
        scan["detections"],
        metrics,
        scan["goal"],
        detection_error=detection_error,
    )
    updated = database.replace_recommendations(
        scan_id,
        recommendations,
        analysis=analysis,
        score=analysis["score"],
        summary=analysis["summary"],
    )
    return serialize_scan(updated) if updated else None


def add_missed_object(scan_id: str, class_name: str) -> dict[str, Any] | None:
    scan = database.get_scan(scan_id)
    if scan is None:
        return None
    info = get_class_info(class_name)
    if info is None:
        raise ScanValidationError("That object type is not supported by RoomSense yet.")
    database.add_detection(
        scan_id,
        class_name=info["class_name"],
        label=info["label"],
        confidence=1.0,
        x=0.0,
        y=0.0,
        width=0.0,
        height=0.0,
        source="user",
    )
    return recompute_scan(scan_id)


def remove_detection(scan_id: str, detection_id: int) -> dict[str, Any] | None:
    scan = database.get_scan(scan_id)
    if scan is None:
        return None
    if not database.delete_detection(scan_id, detection_id):
        raise ScanValidationError("That detected item was not found on this scan.")
    return recompute_scan(scan_id)


def _enrich_detection(detection: dict[str, Any]) -> dict[str, Any]:
    info = get_class_info(detection["class_name"]) or {}
    return {
        **detection,
        "category": info.get("category", "other"),
        "icon": info.get("icon", "object"),
        "has_box": float(detection.get("width", 0)) > 0.001
        and float(detection.get("height", 0)) > 0.001,
        "added_by_user": detection.get("source") == "user",
    }


def _enrich_recommendation(recommendation: dict[str, Any]) -> dict[str, Any]:
    category = recommendation.get("category", "organisation")
    category_meta = next(
        (item for item in RECOMMENDATION_CATEGORIES if item["id"] == category),
        {"id": category, "label": CATEGORY_LABEL.get(category, "Suggestion"), "icon": "sparkles"},
    )
    priority_label = {
        "high": "High priority",
        "medium": "Worth doing",
        "low": "Nice-to-have",
    }.get(recommendation.get("priority", "medium"), "Worth doing")
    return {
        **recommendation,
        "category_label": category_meta["label"],
        "category_icon": category_meta["icon"],
        "priority_label": priority_label,
    }


def serialize_scan(scan: dict[str, Any] | None) -> dict[str, Any] | None:
    if scan is None:
        return None
    goal = get_goal(scan["goal"]) or {
        "id": scan["goal"],
        "label": scan["goal"].title(),
        "short_label": scan["goal"].title(),
        "icon": "sparkles",
    }
    result = {
        "id": scan["id"],
        "created_at": scan["created_at"],
        "updated_at": scan["updated_at"],
        "reviewed_at": scan.get("reviewed_at"),
        "room_name": scan["room_name"],
        "goal": scan["goal"],
        "goal_label": goal["label"],
        "goal_short_label": goal["short_label"],
        "goal_icon": goal["icon"],
        "status": scan["status"],
        "score": scan["score"],
        "summary": scan["summary"],
        "analysis": scan["analysis"],
        "detections": [_enrich_detection(item) for item in scan["detections"]],
        "recommendations": [
            _enrich_recommendation(item) for item in scan["recommendations"]
        ],
        "progress": scan["progress"],
        "image": {
            "url": f"/api/scans/{scan['id']}/image",
            "thumbnail_url": f"/api/scans/{scan['id']}/image?size=thumb",
            "width": scan["image_width"],
            "height": scan["image_height"],
        },
        "disclaimer": DISCLAIMER,
    }
    return result


def serialize_summary(scan: dict[str, Any]) -> dict[str, Any]:
    goal = get_goal(scan["goal"]) or {
        "id": scan["goal"],
        "label": scan["goal"].title(),
        "short_label": scan["goal"].title(),
        "icon": "sparkles",
    }
    return {
        "id": scan["id"],
        "created_at": scan["created_at"],
        "reviewed_at": scan.get("reviewed_at"),
        "room_name": scan["room_name"],
        "goal": scan["goal"],
        "goal_label": goal["label"],
        "goal_short_label": goal["short_label"],
        "goal_icon": goal["icon"],
        "status": scan["status"],
        "score": scan["score"],
        "summary": scan["summary"],
        "detection_count": scan["detection_count"],
        "recommendation_count": scan["recommendation_count"],
        "completed_count": scan["completed_count"],
        "open_count": scan["open_count"],
        "progress_percent": scan["progress_percent"],
        "clutter": scan.get("clutter", {}),
        "walkway": scan.get("walkway", {}),
        "image": {
            "url": f"/api/scans/{scan['id']}/image",
            "thumbnail_url": f"/api/scans/{scan['id']}/image?size=thumb",
            "width": scan["image_width"],
            "height": scan["image_height"],
        },
    }


def catalog() -> list[dict[str, str]]:
    return get_catalog()
