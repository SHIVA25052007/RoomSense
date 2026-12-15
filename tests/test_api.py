"""API and full-flow tests for RoomSense."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from conftest import make_image_bytes, post_scan


def test_health_reports_database_and_detector(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["database"] is True
    assert payload["detector"]["state"] == "ready"


def test_meta_exposes_goals_and_catalog(client):
    response = client.get("/api/meta")
    assert response.status_code == 200
    payload = response.get_json()
    assert len(payload["goals"]) == 5
    goal_ids = {goal["id"] for goal in payload["goals"]}
    assert {"walkway", "organise", "study", "space", "general"} == goal_ids
    assert len(payload["supported_objects"]) >= 30
    assert payload["max_upload_mb"] >= 1
    classes = {item["class_name"] for item in payload["supported_objects"]}
    assert {"chair", "bed", "dining table"}.issubset(classes)


def test_warmup_loads_the_detector(client, fake_detector):
    response = client.post("/api/detector/warmup")
    assert response.status_code == 200
    assert response.get_json()["detector"]["state"] == "ready"
    assert fake_detector.loaded is True


def test_scan_requires_a_photo(client):
    response = client.post(
        "/api/scans",
        data={"goal": "general", "consent": "true"},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "photo" in response.get_json()["error"].lower()


def test_scan_requires_consent(client):
    response = post_scan(client, consent="false")
    assert response.status_code == 400
    assert "permission" in response.get_json()["error"].lower()


def test_scan_requires_a_supported_image(client):
    response = post_scan(client, image_bytes=b"this is not an image", filename="room.jpg")
    assert response.status_code == 400
    assert "image" in response.get_json()["error"].lower() or "photo" in response.get_json()["error"].lower()


def test_scan_rejects_unknown_goal(client):
    response = post_scan(client, goal="teleport")
    assert response.status_code == 400
    assert "goal" in response.get_json()["error"].lower()


def test_create_scan_returns_a_complete_report(client, sample_scan):
    scan = sample_scan
    assert scan["room_name"] == "Study corner"
    assert scan["goal"] == "organise"
    assert scan["goal_label"] == "More organised"
    assert scan["status"] == "pending_review"
    assert 20 <= scan["score"] <= 97
    assert scan["summary"]
    assert len(scan["detections"]) == 5
    assert all(detection["category"] for detection in scan["detections"])
    assert all(detection["icon"] for detection in scan["detections"])
    assert 3 <= len(scan["recommendations"]) <= 5
    assert scan["progress"]["total"] == len(scan["recommendations"])
    assert scan["progress"]["completed"] == 0
    assert len(scan["analysis"]["components"]) == 4
    assert scan["analysis"]["metrics"]["brightness"] > 0
    assert scan["image"]["url"].startswith("/api/scans/")
    assert scan["disclaimer"]

    image_response = client.get(scan["image"]["url"])
    assert image_response.status_code == 200
    assert image_response.mimetype == "image/jpeg"
    assert len(image_response.data) > 1000

    thumbnail_response = client.get(scan["image"]["thumbnail_url"])
    assert thumbnail_response.status_code == 200
    assert thumbnail_response.mimetype == "image/jpeg"


def test_uploaded_photo_is_resized_and_metadata_is_stripped(client):
    source = Image.open(io.BytesIO(make_image_bytes((2400, 1800))))
    exif = Image.Exif()
    exif[0x010F] = "RoomSense Test Camera"
    exif[0x0110] = "Test Phone"
    exif[0x0112] = 6
    buffer = io.BytesIO()
    source.save(buffer, format="JPEG", exif=exif, quality=90)

    response = post_scan(client, image_bytes=buffer.getvalue())
    assert response.status_code == 201, response.get_json()
    scan = response.get_json()["scan"]
    assert max(scan["image"]["width"], scan["image"]["height"]) <= 1600

    stored = Image.open(io.BytesIO(client.get(scan["image"]["url"]).data))
    stored_exif = stored.getexif()
    assert 0x010F not in stored_exif
    assert 0x0110 not in stored_exif
    assert 0x0112 not in stored_exif

    thumb = Image.open(io.BytesIO(client.get(scan["image"]["thumbnail_url"]).data))
    assert max(thumb.size) <= 560


def test_security_headers_and_api_cache_policy(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=(self)" in response.headers["Permissions-Policy"]
    policy = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "object-src 'none'" in policy
    assert "frame-ancestors 'none'" in policy

    api_response = client.get("/api/meta")
    assert api_response.status_code == 200
    assert api_response.headers["Cache-Control"] == "no-store"


def test_detections_can_be_added_and_removed(client, sample_scan):
    scan_id = sample_scan["id"]
    original_count = len(sample_scan["detections"])

    response = client.post(
        f"/api/scans/{scan_id}/detections",
        json={"class_name": "bed"},
    )
    assert response.status_code == 200
    updated = response.get_json()["scan"]
    assert len(updated["detections"]) == original_count + 1
    added = [item for item in updated["detections"] if item["class_name"] == "bed"]
    assert len(added) == 1
    assert added[0]["added_by_user"] is True
    assert added[0]["source"] == "user"
    assert 3 <= len(updated["recommendations"]) <= 5

    response = client.delete(
        f"/api/scans/{scan_id}/detections/{added[0]['id']}"
    )
    assert response.status_code == 200
    restored = response.get_json()["scan"]
    assert len(restored["detections"]) == original_count

    response = client.post(
        f"/api/scans/{scan_id}/detections",
        json={"class_name": "spaceship"},
    )
    assert response.status_code == 400


def test_recommendation_progress_and_review(client, sample_scan):
    scan_id = sample_scan["id"]
    recommendation = sample_scan["recommendations"][0]

    response = client.patch(
        f"/api/recommendations/{recommendation['id']}",
        json={"status": "completed"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["recommendation"]["status"] == "completed"
    assert payload["recommendation"]["completed_at"]
    assert payload["progress"]["completed"] == 1
    assert payload["progress"]["percent"] > 0

    response = client.patch(
        f"/api/recommendations/{recommendation['id']}",
        json={"status": "open"},
    )
    assert response.status_code == 200
    assert response.get_json()["progress"]["completed"] == 0

    response = client.patch(
        f"/api/recommendations/{recommendation['id']}",
        json={"status": "not-a-status"},
    )
    assert response.status_code == 400

    response = client.post(f"/api/scans/{scan_id}/confirm")
    assert response.status_code == 200
    reviewed = response.get_json()["scan"]
    assert reviewed["status"] == "completed"
    assert reviewed["reviewed_at"]


def test_stats_reflect_completed_actions(client, sample_scan):
    recommendation = sample_scan["recommendations"][0]
    client.patch(
        f"/api/recommendations/{recommendation['id']}",
        json={"status": "completed"},
    )

    response = client.get("/api/stats")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["scans"]["total"] == 1
    assert payload["actions"]["total"] == len(sample_scan["recommendations"])
    assert payload["actions"]["completed"] == 1
    assert payload["actions"]["completion_percent"] > 0
    assert payload["recent_completions"][0]["title"] == recommendation["title"]
    assert payload["recent_scans"][0]["id"] == sample_scan["id"]
    assert len(payload["goals"]) == 5


def test_history_filtering_and_empty_state(client):
    post_scan(client, goal="general", room_name="Bedroom")
    post_scan(client, goal="study", room_name="Desk corner")

    response = client.get("/api/scans?limit=10")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["count"] == 2
    assert {scan["room_name"] for scan in payload["scans"]} == {"Bedroom", "Desk corner"}
    assert all("image" in scan for scan in payload["scans"])

    response = client.get("/api/scans?goal=study")
    assert response.status_code == 200
    assert response.get_json()["count"] == 1
    assert response.get_json()["scans"][0]["room_name"] == "Desk corner"

    response = client.get("/api/scans?goal=unknown")
    assert response.status_code == 400


def test_delete_scan_removes_files(client, app, sample_scan):
    scan_id = sample_scan["id"]
    upload_folder = Path(app.config["UPLOAD_FOLDER"])
    assert len(list(upload_folder.glob("*.jpg"))) == 2

    response = client.delete(f"/api/scans/{scan_id}")
    assert response.status_code == 200
    assert response.get_json()["deleted"] is True
    assert client.get(f"/api/scans/{scan_id}").status_code == 404
    assert list(upload_folder.glob("*.jpg")) == []


def test_delete_all_scans(client, app):
    post_scan(client, room_name="One")
    post_scan(client, room_name="Two")
    upload_folder = Path(app.config["UPLOAD_FOLDER"])
    assert len(list(upload_folder.glob("*.jpg"))) == 4

    response = client.delete("/api/scans")
    assert response.status_code == 200
    assert response.get_json()["deleted"] == 2
    assert client.get("/api/scans").get_json()["count"] == 0
    assert list(upload_folder.glob("*.jpg")) == []


def test_missing_resources_return_json_404(client):
    response = client.get("/api/scans/does-not-exist")
    assert response.status_code == 404
    assert response.is_json
    assert "not" in response.get_json()["error"].lower() or "found" in response.get_json()["error"].lower()

    assert client.delete("/api/scans/does-not-exist").status_code == 404
    assert client.get("/api/scans/does-not-exist/image").status_code == 404
    assert (
        client.patch("/api/recommendations/999999", json={"status": "completed"}).status_code
        == 404
    )


def test_large_upload_is_rejected_by_limit(client, app):
    client.application.config["MAX_CONTENT_LENGTH"] = 1024
    response = post_scan(client, image_bytes=make_image_bytes((600, 600)))
    assert response.status_code == 413
    assert response.is_json
    assert "limit" in response.get_json()["error"].lower()
