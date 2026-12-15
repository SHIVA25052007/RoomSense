"""SQLite persistence for RoomSense.

The app deliberately keeps its data local. Scan images are written to a
separate upload folder; this module only stores the filenames plus structured
scan results, detections and recommendations.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable

from flask import current_app, g

SCAN_STATUSES = {"pending_review", "completed"}
RECOMMENDATION_STATUSES = {"open", "completed", "skipped", "not_applicable"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reviewed_at TEXT,
    room_name TEXT NOT NULL,
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (status IN ('pending_review', 'completed')),
    image_filename TEXT NOT NULL,
    thumbnail_filename TEXT NOT NULL,
    image_width INTEGER NOT NULL,
    image_height INTEGER NOT NULL,
    score INTEGER,
    analysis_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    consent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    class_name TEXT NOT NULL,
    label TEXT NOT NULL,
    confidence REAL NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    width REAL NOT NULL,
    height REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'model'
        CHECK (source IN ('model', 'user')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_detections_scan
    ON detections(scan_id);

CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    rule_key TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    effort TEXT,
    why TEXT NOT NULL,
    objects_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'completed', 'skipped', 'not_applicable')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_recommendations_scan
    ON recommendations(scan_id);
CREATE INDEX IF NOT EXISTS idx_recommendations_status
    ON recommendations(status);
CREATE INDEX IF NOT EXISTS idx_scans_created_at
    ON scans(created_at DESC);
"""


def utc_now() -> str:
    """Return a compact, sortable UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_db() -> sqlite3.Connection:
    """Open one SQLite connection per Flask request."""
    if "db" not in g:
        database = current_app.config["DATABASE"]
        connection = sqlite3.connect(database, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            connection.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            # Some restricted filesystems do not support WAL. The app still works.
            pass
        g.db = connection
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app) -> None:
    """Register teardown and create the schema."""
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        db.commit()


def _json_load(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def _row_to_detection(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "class_name": row["class_name"],
        "label": row["label"],
        "confidence": round(float(row["confidence"]), 3),
        "x": round(float(row["x"]), 4),
        "y": round(float(row["y"]), 4),
        "width": round(float(row["width"]), 4),
        "height": round(float(row["height"]), 4),
        "source": row["source"],
    }


def _row_to_recommendation(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "rule_key": row["rule_key"],
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "priority": row["priority"],
        "effort": row["effort"],
        "why": row["why"],
        "objects": _json_load(row["objects_json"], []),
        "status": row["status"],
        "sort_order": row["sort_order"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
    }


def _progress(recommendations: Iterable[sqlite3.Row]) -> dict[str, Any]:
    counts = {"open": 0, "completed": 0, "skipped": 0, "not_applicable": 0}
    for recommendation in recommendations:
        status = recommendation["status"]
        if status in counts:
            counts[status] += 1
    total = sum(counts.values())
    percent = round((counts["completed"] / total) * 100) if total else 0
    return {"total": total, **counts, "percent": percent}


def create_scan(
    *,
    scan_id: str,
    room_name: str,
    goal: str,
    image_filename: str,
    thumbnail_filename: str,
    image_width: int,
    image_height: int,
    score: int,
    analysis: dict[str, Any],
    summary: str,
    detections: list[dict[str, Any]],
    recommendations: list[dict[str, Any]],
    consent_at: str,
) -> dict[str, Any]:
    """Insert a scan and all of its derived rows in one transaction."""
    db = get_db()
    now = utc_now()
    db.execute(
        """
        INSERT INTO scans (
            id, created_at, updated_at, reviewed_at, room_name, goal, status,
            image_filename, thumbnail_filename, image_width, image_height,
            score, analysis_json, summary, consent_at
        ) VALUES (?, ?, ?, NULL, ?, ?, 'pending_review', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_id,
            now,
            now,
            room_name,
            goal,
            image_filename,
            thumbnail_filename,
            int(image_width),
            int(image_height),
            int(score),
            json.dumps(analysis, ensure_ascii=False),
            summary,
            consent_at,
        ),
    )

    for detection in detections:
        db.execute(
            """
            INSERT INTO detections (
                scan_id, class_name, label, confidence, x, y, width, height,
                source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                detection["class_name"],
                detection["label"],
                float(detection.get("confidence", 1.0)),
                float(detection.get("x", 0)),
                float(detection.get("y", 0)),
                float(detection.get("width", 0)),
                float(detection.get("height", 0)),
                detection.get("source", "model"),
                now,
            ),
        )

    for index, recommendation in enumerate(recommendations):
        db.execute(
            """
            INSERT INTO recommendations (
                scan_id, rule_key, title, description, category, priority,
                effort, why, objects_json, status, sort_order, created_at,
                updated_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, NULL)
            """,
            (
                scan_id,
                recommendation["rule_key"],
                recommendation["title"],
                recommendation["description"],
                recommendation["category"],
                recommendation["priority"],
                recommendation.get("effort"),
                recommendation["why"],
                json.dumps(recommendation.get("objects", []), ensure_ascii=False),
                index,
                now,
                now,
            ),
        )

    db.commit()
    return get_scan(scan_id, db=db)


def get_scan(scan_id: str, *, db: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    db = db or get_db()
    scan = db.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
    if scan is None:
        return None

    detection_rows = db.execute(
        """
        SELECT * FROM detections
        WHERE scan_id = ?
        ORDER BY CASE source WHEN 'model' THEN 0 ELSE 1 END,
                 confidence DESC, id ASC
        """,
        (scan_id,),
    ).fetchall()
    recommendation_rows = db.execute(
        "SELECT * FROM recommendations WHERE scan_id = ? ORDER BY sort_order, id",
        (scan_id,),
    ).fetchall()

    result = dict(scan)
    result["analysis"] = _json_load(scan["analysis_json"], {})
    result.pop("analysis_json", None)
    result["detections"] = [_row_to_detection(row) for row in detection_rows]
    result["recommendations"] = [_row_to_recommendation(row) for row in recommendation_rows]
    result["progress"] = _progress(recommendation_rows)
    return result


def list_scans(limit: int = 50, *, goal: str | None = None) -> list[dict[str, Any]]:
    """Return lightweight scan summaries for history and home."""
    db = get_db()
    safe_limit = max(1, min(int(limit), 100))
    params: list[Any] = []
    where = ""
    if goal:
        where = "WHERE s.goal = ?"
        params.append(goal)
    params.append(safe_limit)
    rows = db.execute(
        f"""
        SELECT s.*,
            (SELECT COUNT(*) FROM detections d WHERE d.scan_id = s.id) AS detection_count,
            (SELECT COUNT(*) FROM recommendations r WHERE r.scan_id = s.id) AS recommendation_count,
            (SELECT COUNT(*) FROM recommendations r
                WHERE r.scan_id = s.id AND r.status = 'completed') AS completed_count,
            (SELECT COUNT(*) FROM recommendations r
                WHERE r.scan_id = s.id AND r.status = 'open') AS open_count
        FROM scans s
        {where}
        ORDER BY s.created_at DESC, s.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    summaries: list[dict[str, Any]] = []
    for row in rows:
        analysis = _json_load(row["analysis_json"], {})
        recommendation_count = int(row["recommendation_count"] or 0)
        completed_count = int(row["completed_count"] or 0)
        summaries.append(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "reviewed_at": row["reviewed_at"],
                "room_name": row["room_name"],
                "goal": row["goal"],
                "status": row["status"],
                "image_filename": row["image_filename"],
                "thumbnail_filename": row["thumbnail_filename"],
                "image_width": row["image_width"],
                "image_height": row["image_height"],
                "score": row["score"],
                "summary": row["summary"],
                "detection_count": int(row["detection_count"] or 0),
                "recommendation_count": recommendation_count,
                "completed_count": completed_count,
                "open_count": int(row["open_count"] or 0),
                "progress_percent": (
                    round(completed_count / recommendation_count * 100)
                    if recommendation_count
                    else 0
                ),
                "clutter": analysis.get("clutter", {}),
                "walkway": analysis.get("walkway", {}),
            }
        )
    return summaries


def set_scan_status(scan_id: str, status: str) -> dict[str, Any] | None:
    if status not in SCAN_STATUSES:
        raise ValueError(f"Unsupported scan status: {status}")
    db = get_db()
    now = utc_now()
    reviewed_at = now if status == "completed" else None
    cursor = db.execute(
        "UPDATE scans SET status = ?, reviewed_at = ?, updated_at = ? WHERE id = ?",
        (status, reviewed_at, now, scan_id),
    )
    db.commit()
    if cursor.rowcount == 0:
        return None
    return get_scan(scan_id)


def get_detections(scan_id: str) -> list[dict[str, Any]]:
    db = get_db()
    rows = db.execute(
        "SELECT * FROM detections WHERE scan_id = ? ORDER BY id", (scan_id,)
    ).fetchall()
    return [_row_to_detection(row) for row in rows]


def add_detection(
    scan_id: str,
    *,
    class_name: str,
    label: str,
    confidence: float = 1.0,
    x: float = 0.0,
    y: float = 0.0,
    width: float = 0.0,
    height: float = 0.0,
    source: str = "user",
) -> dict[str, Any]:
    db = get_db()
    now = utc_now()
    cursor = db.execute(
        """
        INSERT INTO detections (
            scan_id, class_name, label, confidence, x, y, width, height,
            source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_id,
            class_name,
            label,
            max(0.0, min(float(confidence), 1.0)),
            max(0.0, min(float(x), 1.0)),
            max(0.0, min(float(y), 1.0)),
            max(0.0, min(float(width), 1.0)),
            max(0.0, min(float(height), 1.0)),
            source,
            now,
        ),
    )
    db.execute("UPDATE scans SET updated_at = ? WHERE id = ?", (now, scan_id))
    db.commit()
    row = db.execute("SELECT * FROM detections WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_detection(row)


def delete_detection(scan_id: str, detection_id: int) -> bool:
    db = get_db()
    cursor = db.execute(
        "DELETE FROM detections WHERE id = ? AND scan_id = ?",
        (int(detection_id), scan_id),
    )
    db.execute("UPDATE scans SET updated_at = ? WHERE id = ?", (utc_now(), scan_id))
    db.commit()
    return cursor.rowcount > 0


def replace_recommendations(
    scan_id: str,
    recommendations: list[dict[str, Any]],
    *,
    analysis: dict[str, Any],
    score: int,
    summary: str,
) -> dict[str, Any] | None:
    """Refresh suggestions after a user corrects detections.

    Statuses are preserved for rules that still apply, so a completed action
    never silently returns to the open state.
    """
    db = get_db()
    now = utc_now()
    existing_rows = db.execute(
        "SELECT * FROM recommendations WHERE scan_id = ?", (scan_id,)
    ).fetchall()
    existing = {row["rule_key"]: row for row in existing_rows}
    new_keys = {item["rule_key"] for item in recommendations}

    for row in existing_rows:
        if row["rule_key"] not in new_keys:
            db.execute("DELETE FROM recommendations WHERE id = ?", (row["id"],))

    for index, recommendation in enumerate(recommendations):
        current = existing.get(recommendation["rule_key"])
        if current is None:
            db.execute(
                """
                INSERT INTO recommendations (
                    scan_id, rule_key, title, description, category, priority,
                    effort, why, objects_json, status, sort_order, created_at,
                    updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, NULL)
                """,
                (
                    scan_id,
                    recommendation["rule_key"],
                    recommendation["title"],
                    recommendation["description"],
                    recommendation["category"],
                    recommendation["priority"],
                    recommendation.get("effort"),
                    recommendation["why"],
                    json.dumps(recommendation.get("objects", []), ensure_ascii=False),
                    index,
                    now,
                    now,
                ),
            )
        else:
            db.execute(
                """
                UPDATE recommendations
                SET title = ?, description = ?, category = ?, priority = ?,
                    effort = ?, why = ?, objects_json = ?, sort_order = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    recommendation["title"],
                    recommendation["description"],
                    recommendation["category"],
                    recommendation["priority"],
                    recommendation.get("effort"),
                    recommendation["why"],
                    json.dumps(recommendation.get("objects", []), ensure_ascii=False),
                    index,
                    now,
                    current["id"],
                ),
            )

    db.execute(
        """
        UPDATE scans
        SET analysis_json = ?, score = ?, summary = ?, updated_at = ?
        WHERE id = ?
        """,
        (json.dumps(analysis, ensure_ascii=False), int(score), summary, now, scan_id),
    )
    db.commit()
    return get_scan(scan_id, db=db)


def set_recommendation_status(recommendation_id: int, status: str) -> dict[str, Any] | None:
    if status not in RECOMMENDATION_STATUSES:
        raise ValueError(f"Unsupported recommendation status: {status}")
    db = get_db()
    row = db.execute(
        "SELECT * FROM recommendations WHERE id = ?", (int(recommendation_id),)
    ).fetchone()
    if row is None:
        return None
    now = utc_now()
    completed_at = now if status == "completed" else None
    db.execute(
        """
        UPDATE recommendations
        SET status = ?, updated_at = ?, completed_at = ?
        WHERE id = ?
        """,
        (status, now, completed_at, int(recommendation_id)),
    )
    db.commit()
    updated = db.execute(
        "SELECT * FROM recommendations WHERE id = ?", (int(recommendation_id),)
    ).fetchone()
    scan = get_scan(updated["scan_id"], db=db)
    return {
        "recommendation": _row_to_recommendation(updated),
        "progress": scan["progress"] if scan else None,
        "scan_status": scan["status"] if scan else None,
    }


def get_stats() -> dict[str, Any]:
    db = get_db()
    scans = db.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status = 'pending_review' THEN 1 ELSE 0 END) AS pending,
            ROUND(AVG(score), 1) AS average_score
        FROM scans
        """
    ).fetchone()
    actions = db.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open,
            SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped,
            SUM(CASE WHEN status = 'not_applicable' THEN 1 ELSE 0 END) AS not_applicable
        FROM recommendations
        """
    ).fetchone()
    categories = db.execute(
        """
        SELECT category,
               COUNT(*) AS total,
               SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed
        FROM recommendations
        GROUP BY category
        ORDER BY total DESC, category ASC
        """
    ).fetchall()
    completed_recently = db.execute(
        """
        SELECT r.id, r.title, r.category, r.completed_at,
               s.id AS scan_id, s.room_name, s.goal
        FROM recommendations r
        JOIN scans s ON s.id = r.scan_id
        WHERE r.status = 'completed' AND r.completed_at IS NOT NULL
        ORDER BY r.completed_at DESC
        LIMIT 6
        """
    ).fetchall()

    total_scans = int(scans["total"] or 0)
    total_actions = int(actions["total"] or 0)
    completed_actions = int(actions["completed"] or 0)
    return {
        "scans": {
            "total": total_scans,
            "completed": int(scans["completed"] or 0),
            "pending": int(scans["pending"] or 0),
            "average_score": scans["average_score"],
        },
        "actions": {
            "total": total_actions,
            "completed": completed_actions,
            "open": int(actions["open"] or 0),
            "skipped": int(actions["skipped"] or 0),
            "not_applicable": int(actions["not_applicable"] or 0),
            "completion_percent": (
                round(completed_actions / total_actions * 100) if total_actions else 0
            ),
        },
        "by_category": [
            {
                "category": row["category"],
                "total": int(row["total"] or 0),
                "completed": int(row["completed"] or 0),
                "percent": (
                    round(int(row["completed"] or 0) / int(row["total"] or 1) * 100)
                    if row["total"]
                    else 0
                ),
            }
            for row in categories
        ],
        "recent_completions": [
            {
                "id": row["id"],
                "title": row["title"],
                "category": row["category"],
                "completed_at": row["completed_at"],
                "scan_id": row["scan_id"],
                "room_name": row["room_name"],
                "goal": row["goal"],
            }
            for row in completed_recently
        ],
    }


def delete_scan(scan_id: str) -> dict[str, Any] | None:
    """Delete the row and return its image filenames for cleanup."""
    db = get_db()
    row = db.execute(
        "SELECT image_filename, thumbnail_filename FROM scans WHERE id = ?", (scan_id,)
    ).fetchone()
    if row is None:
        return None
    db.execute("DELETE FROM scans WHERE id = ?", (scan_id,))
    db.commit()
    return {
        "image_filename": row["image_filename"],
        "thumbnail_filename": row["thumbnail_filename"],
    }


def delete_all_scans() -> list[dict[str, str]]:
    db = get_db()
    rows = db.execute(
        "SELECT image_filename, thumbnail_filename FROM scans"
    ).fetchall()
    db.execute("DELETE FROM scans")
    db.commit()
    return [
        {
            "image_filename": row["image_filename"],
            "thumbnail_filename": row["thumbnail_filename"],
        }
        for row in rows
    ]


def get_expired_scan_files(days: int) -> list[dict[str, str]]:
    """Return scan IDs and files older than a retention window."""
    db = get_db()
    rows = db.execute(
        """
        SELECT id, image_filename, thumbnail_filename
        FROM scans
        WHERE datetime(created_at) < datetime('now', ?)
        """,
        (f"-{int(days)} days",),
    ).fetchall()
    return [dict(row) for row in rows]
