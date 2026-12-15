"""RoomSense Flask application.

Run with ``python run.py`` (recommended) or ``flask --app run run``.
The app serves a small vanilla-JS frontend and a JSON API from the same origin,
so phone camera access and scanning work without CORS or a second dev server.
"""

from __future__ import annotations

import logging
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException

from . import database
from .config import BASE_DIR, Config
from .detector import DetectorError, get_detector
from .image_utils import remove_files
from .recommendations import GOALS, RECOMMENDATION_CATEGORIES, get_goal
from .scan_service import (
    ScanValidationError,
    add_missed_object,
    catalog,
    create_scan_from_upload,
    recompute_scan,
    remove_detection,
    serialize_scan,
    serialize_summary,
)

FRONTEND_DIR = BASE_DIR / "frontend"
logger = logging.getLogger(__name__)


def _json_error(message: str, status: int = 400):
    return jsonify({"error": message, "status": status}), status


def _truthy(value: str | bool | None) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        static_folder=str(FRONTEND_DIR),
        static_url_path="",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.json.ensure_ascii = False

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["YOLO_MODEL_PATH"]).parent.mkdir(parents=True, exist_ok=True)

    database.init_app(app)

    if not app.config.get("TESTING"):
        _cleanup_expired_scans(app)

    @app.get("/")
    def index():
        response = send_from_directory(FRONTEND_DIR, "index.html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        try:
            database.get_db().execute("SELECT 1").fetchone()
            database_ok = True
        except Exception:
            logger.exception("Database health check failed")
            database_ok = False
        detector_status = get_detector().status()
        payload = {
            "status": "ok" if database_ok else "degraded",
            "app": app.config["APP_NAME"],
            "version": app.config["APP_VERSION"],
            "database": database_ok,
            "detector": detector_status,
        }
        return jsonify(payload), (200 if database_ok else 503)

    @app.post("/api/detector/warmup")
    def warmup_detector():
        detector = get_detector()
        try:
            detector.ensure_loaded()
        except DetectorError:
            pass
        return jsonify({"detector": detector.status()})

    @app.get("/api/meta")
    def meta():
        detector = get_detector()
        return jsonify(
            {
                "app": app.config["APP_NAME"],
                "version": app.config["APP_VERSION"],
                "goals": GOALS,
                "recommendation_categories": RECOMMENDATION_CATEGORIES,
                "supported_objects": catalog(),
                "max_upload_bytes": app.config["MAX_CONTENT_LENGTH"],
                "max_upload_mb": round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)),
                "retention_days": app.config["RETENTION_DAYS"],
                "detector": detector.status(),
            }
        )

    @app.post("/api/scans")
    def create_scan():
        image_file = request.files.get("image") or request.files.get("photo")
        if image_file is None:
            return _json_error(
                "No photo was received. Take a photo or choose an image to scan."
            )
        goal = (request.form.get("goal") or "general").strip()
        if get_goal(goal) is None:
            return _json_error("Choose a valid room goal before scanning.")
        consent = _truthy(request.form.get("consent"))
        if not consent:
            return _json_error(
                "Please confirm you have permission to analyse this room photo."
            )
        try:
            scan = create_scan_from_upload(
                image_file=image_file,
                goal=goal,
                room_name=request.form.get("room_name"),
                consent=consent,
            )
        except ScanValidationError as exc:
            return _json_error(str(exc), 400)
        except Exception as exc:
            # Image validation errors are user-facing; everything else is logged.
            from .image_utils import ImageValidationError

            if isinstance(exc, ImageValidationError):
                return _json_error(str(exc), 400)
            logger.exception("Unexpected error while creating scan")
            return _json_error(
                "RoomSense could not analyse that photo. Please try again with a "
                "different image.",
                500,
            )
        return jsonify({"scan": scan}), 201

    @app.get("/api/scans")
    def list_scans():
        try:
            limit = max(1, min(int(request.args.get("limit", 30)), 100))
        except (TypeError, ValueError):
            limit = 30
        goal = (request.args.get("goal") or "").strip() or None
        if goal and get_goal(goal) is None:
            return _json_error("Unknown room goal filter.")
        scans = database.list_scans(limit=limit, goal=goal)
        return jsonify(
            {
                "scans": [serialize_summary(scan) for scan in scans],
                "count": len(scans),
            }
        )

    @app.get("/api/scans/<scan_id>")
    def get_scan(scan_id: str):
        scan = database.get_scan(scan_id)
        if scan is None:
            return _json_error("That scan could not be found.", 404)
        return jsonify({"scan": serialize_scan(scan)})

    @app.post("/api/scans/<scan_id>/confirm")
    def confirm_scan(scan_id: str):
        scan = database.get_scan(scan_id)
        if scan is None:
            return _json_error("That scan could not be found.", 404)
        updated = database.set_scan_status(scan_id, "completed")
        return jsonify({"scan": serialize_scan(updated)})

    @app.delete("/api/scans/<scan_id>")
    def delete_scan(scan_id: str):
        deleted = database.delete_scan(scan_id)
        if deleted is None:
            return _json_error("That scan could not be found.", 404)
        remove_files(
            app.config["UPLOAD_FOLDER"],
            [deleted["image_filename"], deleted["thumbnail_filename"]],
        )
        return jsonify({"deleted": True, "scan_id": scan_id})

    @app.delete("/api/scans")
    def delete_all_scans():
        scans = database.delete_all_scans()
        filenames: list[str] = []
        for scan in scans:
            filenames.extend([scan["image_filename"], scan["thumbnail_filename"]])
        remove_files(app.config["UPLOAD_FOLDER"], filenames)
        return jsonify({"deleted": len(scans)})

    @app.get("/api/scans/<scan_id>/image")
    def scan_image(scan_id: str):
        scan = database.get_scan(scan_id)
        if scan is None:
            return _json_error("That scan could not be found.", 404)
        size = request.args.get("size", "full")
        filename = (
            scan["thumbnail_filename"] if size == "thumb" else scan["image_filename"]
        )
        folder = Path(app.config["UPLOAD_FOLDER"]).resolve()
        path = (folder / Path(filename).name).resolve()
        if path.parent != folder or not path.exists():
            return _json_error("The image for this scan is no longer available.", 404)
        response = send_file(
            path,
            mimetype="image/jpeg",
            as_attachment=False,
            conditional=True,
            max_age=600,
        )
        response.headers["Cache-Control"] = "private, max-age=600"
        return response

    @app.post("/api/scans/<scan_id>/detections")
    def add_detection_route(scan_id: str):
        payload = request.get_json(silent=True) or {}
        class_name = str(payload.get("class_name") or "").strip()
        if not class_name:
            return _json_error("Choose an object type to add.")
        if database.get_scan(scan_id) is None:
            return _json_error("That scan could not be found.", 404)
        try:
            scan = add_missed_object(scan_id, class_name)
        except ScanValidationError as exc:
            return _json_error(str(exc), 400)
        return jsonify({"scan": scan})

    @app.delete("/api/scans/<scan_id>/detections/<int:detection_id>")
    def delete_detection_route(scan_id: str, detection_id: int):
        if database.get_scan(scan_id) is None:
            return _json_error("That scan could not be found.", 404)
        try:
            scan = remove_detection(scan_id, detection_id)
        except ScanValidationError as exc:
            return _json_error(str(exc), 400)
        return jsonify({"scan": scan})

    @app.patch("/api/recommendations/<int:recommendation_id>")
    def update_recommendation(recommendation_id: int):
        payload = request.get_json(silent=True) or {}
        status = str(payload.get("status") or "").strip()
        try:
            updated = database.set_recommendation_status(recommendation_id, status)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        if updated is None:
            return _json_error("That recommendation could not be found.", 404)
        return jsonify(updated)

    @app.get("/api/stats")
    def stats():
        payload = database.get_stats()
        payload["recent_scans"] = [
            serialize_summary(scan) for scan in database.list_scans(limit=4)
        ]
        payload["goals"] = GOALS
        return jsonify(payload)

    @app.get("/api/goals")
    def goals():
        return jsonify({"goals": GOALS, "categories": RECOMMENDATION_CATEGORIES})

    @app.errorhandler(413)
    def too_large(_error):
        limit_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024))
        return _json_error(
            f"That photo is larger than the {limit_mb} MB limit. Try a smaller image.",
            413,
        )

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            return _json_error(error.description or "Request failed.", error.code or 400)
        return error

    @app.errorhandler(Exception)
    def unhandled_error(error: Exception):
        logger.exception("Unhandled application error")
        if request.path.startswith("/api/"):
            return _json_error(
                "Something went wrong inside RoomSense. Please try again.", 500
            )
        return (
            "<h1>RoomSense hit an unexpected error</h1>"
            "<p>Please return to the <a href='/'>home screen</a> and try again.</p>",
            500,
        )

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "base-uri 'self'; "
            "object-src 'none'; "
            "frame-ancestors 'none'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            "font-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; "
            "connect-src 'self'; "
            "form-action 'self'; "
            "manifest-src 'self';",
        )
        if request.path.startswith("/api/") and not request.path.endswith("/image"):
            response.headers["Cache-Control"] = "no-store"
        if request.is_secure and not app.config.get("TESTING"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    return app


def _cleanup_expired_scans(app: Flask) -> None:
    """Optionally enforce the configured retention window at startup."""
    days = int(app.config.get("RETENTION_DAYS", 0) or 0)
    if days <= 0:
        return
    with app.app_context():
        try:
            expired = database.get_expired_scan_files(days)
            for scan in expired:
                database.delete_scan(scan["id"])
                remove_files(
                    app.config["UPLOAD_FOLDER"],
                    [scan["image_filename"], scan["thumbnail_filename"]],
                )
            if expired:
                app.logger.info(
                    "Retention cleanup removed %s scans older than %s days",
                    len(expired),
                    days,
                )
        except Exception:
            app.logger.exception("Retention cleanup failed")
