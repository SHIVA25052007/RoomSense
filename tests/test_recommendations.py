"""Unit tests for the explainable recommendation engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.recommendations import DISCLAIMER, GOALS, build_report  # noqa: E402

GOOD_METRICS = {
    "brightness": 148.0,
    "contrast": 42.0,
    "bright_ratio": 0.03,
    "edge_density": 0.09,
    "lower_edge_density": 0.04,
    "photo_quality": 82,
    "light_level": "balanced",
    "sharpness_label": "clear",
    "image_width": 1200,
    "image_height": 900,
}


def detection(
    class_name,
    label,
    *,
    x=0.4,
    y=0.4,
    width=0.15,
    height=0.15,
    confidence=0.8,
):
    return {
        "class_name": class_name,
        "label": label,
        "confidence": confidence,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "source": "model",
    }


def test_goals_are_complete_and_versioned():
    ids = [goal["id"] for goal in GOALS]
    assert len(ids) == len(set(ids)) == 5
    assert {"walkway", "organise", "study", "space", "general"} == set(ids)
    for goal in GOALS:
        assert goal["label"]
        assert goal["short_label"]
        assert goal["description"]
        assert goal["icon"]


def test_empty_detections_still_produce_three_to_five_actions():
    analysis, recommendations = build_report([], GOOD_METRICS, "general")
    assert analysis["stats"]["objects"] == 0
    assert analysis["score"] >= 20
    assert 3 <= len(recommendations) <= 5
    rule_keys = {item["rule_key"] for item in recommendations}
    assert "rescan_angle" in rule_keys
    assert analysis["findings"]
    assert analysis["summary"]
    assert analysis["disclaimer"] == DISCLAIMER


def test_walkway_items_create_a_high_priority_clearance_action():
    detections = [
        detection("chair", "Chair", x=0.42, y=0.66, width=0.14, height=0.22),
        detection("backpack", "Backpack", x=0.24, y=0.64, width=0.12, height=0.18),
    ]
    analysis, recommendations = build_report(detections, GOOD_METRICS, "walkway")

    assert analysis["walkway"]["risk"] == "high"
    assert analysis["walkway"]["count"] == 2
    walkway = next(item for item in recommendations if item["rule_key"] == "walkway_corridor")
    assert walkway["priority"] == "high"
    assert walkway["category"] == "clearance"
    assert "Chair" in walkway["objects"]
    assert "Backpack" in walkway["objects"]
    assert walkway["why"]


def test_study_goal_prioritises_study_items():
    detections = [detection("laptop", "Laptop", x=0.42, y=0.4, width=0.2, height=0.14)]
    analysis, recommendations = build_report(detections, GOOD_METRICS, "study")

    assert analysis["goal_id"] == "study"
    assert analysis["stats"]["study_items"] == 1
    study = next(item for item in recommendations if item["rule_key"] == "study_zone")
    assert study["priority"] == "high"
    assert study["category"] == "study"
    assert recommendations[0]["rule_key"] == "study_zone"


def test_high_clutter_lowers_the_organisation_signal():
    detections = [
        detection("book", "Book", x=0.1, y=0.8, width=0.05, height=0.05),
        detection("cup", "Cup", x=0.2, y=0.78, width=0.04, height=0.05),
        detection("bottle", "Bottle", x=0.3, y=0.76, width=0.04, height=0.07),
        detection("cell phone", "Phone", x=0.4, y=0.79, width=0.04, height=0.04),
        detection("book", "Book", x=0.5, y=0.77, width=0.05, height=0.05),
        detection("cup", "Cup", x=0.6, y=0.75, width=0.04, height=0.05),
        detection("chair", "Chair", x=0.7, y=0.7, width=0.1, height=0.2),
        detection("backpack", "Backpack", x=0.8, y=0.68, width=0.08, height=0.16),
    ]
    metrics = {
        **GOOD_METRICS,
        "edge_density": 0.2,
        "lower_edge_density": 0.24,
    }
    analysis, recommendations = build_report(detections, metrics, "organise")

    assert analysis["clutter"]["level"] == "high"
    assert analysis["stats"]["objects"] == 8
    organisation = next(
        item for item in analysis["components"] if item["key"] == "organisation"
    )
    assert organisation["value"] < 80
    assert 3 <= len(recommendations) <= 5
    assert any(item["category"] == "organisation" for item in recommendations)


def test_dim_photo_adds_a_lighting_action():
    metrics = {
        **GOOD_METRICS,
        "brightness": 58,
        "light_level": "dim",
        "photo_quality": 55,
        "sharpness_label": "soft",
    }
    analysis, recommendations = build_report([], metrics, "general")
    assert analysis["light"]["level"] == "dim"
    assert any(item["category"] == "lighting" for item in recommendations)
    assert any("dark" in warning.lower() for warning in analysis["warnings"])


def test_malformed_detection_rows_are_ignored_safely():
    detections = [
        detection("chair", "Chair"),
        {"class_name": "cup", "label": "Cup", "x": "not-a-number", "y": 0.2},
        {"class_name": "", "label": "", "confidence": 0.1},
    ]
    analysis, recommendations = build_report(detections, GOOD_METRICS, "general")
    assert analysis["stats"]["objects"] >= 1
    assert 3 <= len(recommendations) <= 5


def test_scores_stay_within_the_documented_bounds():
    detections = [detection("chair", "Chair", x=0.0, y=0.0, width=1.0, height=1.0)]
    for goal in ("walkway", "organise", "study", "space", "general"):
        analysis, recommendations = build_report(detections, GOOD_METRICS, goal)
        assert 20 <= analysis["score"] <= 97
        for component in analysis["components"]:
            assert 0 <= component["value"] <= 100
        assert 3 <= len(recommendations) <= 5

    with pytest.raises(ValueError):
        build_report(detections, GOOD_METRICS, "not-a-goal")
