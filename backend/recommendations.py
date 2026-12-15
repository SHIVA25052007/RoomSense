"""Explainable room analysis and recommendation rules.

RoomSense deliberately does not pretend to measure a room or certify safety.
The engine combines YOLO detections with simple, transparent OpenCV signals
(brightness, visual density and photo sharpness) and produces a short list of
practical suggestions. Every recommendation records the rule that triggered it
and the observed objects, so the UI can explain *why* it appears.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

GOALS = [
    {
        "id": "walkway",
        "label": "Easier to move around",
        "short_label": "Walkway",
        "description": "Look for possible obstacles in the routes through the room.",
        "icon": "route",
        "category_focus": "clearance",
    },
    {
        "id": "organise",
        "label": "More organised",
        "short_label": "Organise",
        "description": "Group everyday items and reduce visual clutter.",
        "icon": "basket",
        "category_focus": "organisation",
    },
    {
        "id": "study",
        "label": "A better study space",
        "short_label": "Study",
        "description": "Make a work surface calmer and easier to use.",
        "icon": "book",
        "category_focus": "study",
    },
    {
        "id": "space",
        "label": "Use space better",
        "short_label": "Space",
        "description": "Rethink furniture placement and storage.",
        "icon": "layout",
        "category_focus": "layout",
    },
    {
        "id": "general",
        "label": "A general refresh",
        "short_label": "Refresh",
        "description": "A balanced look at the whole room.",
        "icon": "sparkles",
        "category_focus": None,
    },
]
GOAL_BY_ID = {goal["id"]: goal for goal in GOALS}

RECOMMENDATION_CATEGORIES = [
    {"id": "clearance", "label": "Walking routes", "icon": "route"},
    {"id": "organisation", "label": "Organisation", "icon": "basket"},
    {"id": "study", "label": "Study space", "icon": "book"},
    {"id": "layout", "label": "Space & layout", "icon": "layout"},
    {"id": "lighting", "label": "Lighting", "icon": "bulb"},
    {"id": "scan", "label": "Scan quality", "icon": "scan"},
]
CATEGORY_LABEL = {category["id"]: category["label"] for category in RECOMMENDATION_CATEGORIES}

DISCLAIMER = (
    "RoomSense reviews one photo with simple, explainable rules. It cannot confirm "
    "that a room is safe, measure exact dimensions, or see objects that are hidden. "
    "Please treat every suggestion as something to review, not a professional assessment."
)

LARGE_FURNITURE = {"bed", "couch", "dining table", "bench"}
SEATING = {"chair", "couch", "bench"}
STUDY_ITEMS = {"laptop", "book", "keyboard", "mouse", "cell phone"}
BAGS = {"backpack", "handbag", "suitcase"}
SMALL_ITEMS = {
    "book",
    "cup",
    "bottle",
    "cell phone",
    "remote",
    "scissors",
    "toothbrush",
    "vase",
    "clock",
}
DECOR = {"potted plant", "vase", "clock", "teddy bear"}
WALKWAY_CANDIDATES = {"chair", "bench", "backpack", "handbag", "suitcase"}

NUMBER_WORDS = {
    1: "a",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
}


def get_goal(goal_id: str) -> dict[str, Any] | None:
    return GOAL_BY_ID.get(goal_id)


def _pluralise(label: str) -> str:
    lower = label.lower()
    if lower.endswith(("s", "x", "z", "ch", "sh")):
        return lower + "es"
    if lower.endswith("y") and len(lower) > 1 and lower[-2] not in "aeiou":
        return lower[:-1] + "ies"
    return lower + "s"


def _friendly_group(items: Iterable[dict[str, Any]], limit: int = 3) -> str:
    """'a chair and two bags' or 'a bed, a chair and a book'."""
    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    for item in items:
        label = str(item.get("label") or item.get("class_name") or "item")
        key = label.lower()
        counts[key] += 1
        display.setdefault(key, label)
    parts: list[str] = []
    for key, count in counts.most_common(limit):
        label = display[key]
        if count == 1:
            parts.append(f"a {label.lower()}")
        else:
            number = NUMBER_WORDS.get(count, str(count))
            parts.append(f"{number} {_pluralise(label)}")
    if not parts:
        return "a few items"
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _capitalise(text: str) -> str:
    return text[0].upper() + text[1:] if text else text


def _clamp(value: float, low: int = 0, high: int = 100) -> int:
    return int(round(max(low, min(high, value))))


def _prepare_items(detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    for detection in detections:
        try:
            x = float(detection.get("x", 0) or 0)
            y = float(detection.get("y", 0) or 0)
            width = float(detection.get("width", 0) or 0)
            height = float(detection.get("height", 0) or 0)
            confidence = float(detection.get("confidence", 1) or 1)
        except (TypeError, ValueError):
            continue
        class_name = str(detection.get("class_name") or "")
        label = str(detection.get("label") or class_name.replace("_", " ").title())
        has_box = width > 0.001 and height > 0.001
        prepared.append(
            {
                "class_name": class_name,
                "label": label,
                "confidence": confidence,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "cx": x + width / 2,
                "cy": y + height / 2,
                "bottom": y + height,
                "area": width * height,
                "has_box": has_box,
                "source": detection.get("source", "model"),
            }
        )
    return prepared


def _score_label(score: int) -> str:
    if score >= 80:
        return "A good foundation"
    if score >= 65:
        return "Room to improve"
    if score >= 50:
        return "Clear opportunities"
    return "Lots of opportunity"


def _component_hint(key: str, value: int) -> str:
    if key == "organisation":
        if value >= 80:
            return "The visible items are reasonably contained."
        if value >= 60:
            return "A few small groups are competing for attention."
        return "Several items and surfaces are visually busy."
    if key == "openness":
        if value >= 80:
            return "The floor line looks mostly open in this photo."
        if value >= 60:
            return "There may be one or two pinch points to check."
        return "Several items sit near a likely walking route."
    if key == "light":
        if value >= 80:
            return "Lighting looks balanced in this photo."
        if value >= 60:
            return "The room reads a little dim or uneven."
        return "The photo looks dark overall; add light for comfort."
    if key == "clarity":
        if value >= 80:
            return "The photo is sharp enough to read small items."
        if value >= 60:
            return "Some detail is soft, so small items may be missed."
        return "A sharper, brighter photo will give a better scan."
    return ""


def _build_analysis(
    items: list[dict[str, Any]],
    metrics: dict[str, Any],
    goal_id: str,
    detection_error: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    placed = [item for item in items if item["has_box"]]
    small_items = [
        item
        for item in placed
        if item["class_name"] in SMALL_ITEMS and item["area"] < 0.06
    ]
    lower_items = [item for item in placed if item["bottom"] >= 0.72 or item["cy"] >= 0.62]
    walkway_items = [
        item
        for item in placed
        if item["class_name"] in WALKWAY_CANDIDATES
        and 0.12 <= item["cx"] <= 0.88
        and (item["bottom"] >= 0.62 or item["cy"] >= 0.55)
    ]
    study_items = [item for item in items if item["class_name"] in STUDY_ITEMS]
    bag_items = [item for item in items if item["class_name"] in BAGS]
    large_furniture = [item for item in items if item["class_name"] in LARGE_FURNITURE]
    seating = [item for item in items if item["class_name"] in SEATING]

    edge_density = float(metrics.get("edge_density", 0) or 0)
    lower_edge_density = float(metrics.get("lower_edge_density", 0) or 0)
    brightness = float(metrics.get("brightness", 140) or 140)
    contrast = float(metrics.get("contrast", 35) or 35)
    bright_ratio = float(metrics.get("bright_ratio", 0) or 0)
    photo_quality = int(metrics.get("photo_quality", 70) or 70)
    light_level = str(metrics.get("light_level", "balanced"))
    sharpness_label = str(metrics.get("sharpness_label", "clear"))

    total = len(items)

    clutter_points = 0
    if total >= 4:
        clutter_points += 1
    if total >= 8:
        clutter_points += 1
    if len(small_items) >= 4:
        clutter_points += 1
    if len(lower_items) >= 4:
        clutter_points += 1
    if lower_edge_density >= 0.11:
        clutter_points += 1
    if lower_edge_density >= 0.18:
        clutter_points += 1
    if edge_density >= 0.17:
        clutter_points += 1
    if total <= 1:
        clutter_points = min(clutter_points, 1)
    if clutter_points >= 4:
        clutter_level = "high"
    elif clutter_points >= 2:
        clutter_level = "moderate"
    else:
        clutter_level = "low"

    if len(walkway_items) >= 2:
        walkway_risk = "high"
    elif len(walkway_items) == 1:
        walkway_risk = "moderate"
    else:
        walkway_risk = "low"

    organisation_score = _clamp(
        96 - clutter_points * 12 - max(0, total - 6) * 1.5, 32, 97
    )
    openness_score = _clamp(
        97
        - (34 if walkway_risk == "high" else 17 if walkway_risk == "moderate" else 0)
        - max(0, len(lower_items) - 3) * 3,
        28,
        97,
    )
    light_score = _clamp(
        100
        - abs(brightness - 148) * 0.48
        - (9 if brightness < 80 else 0)
        - (7 if bright_ratio > 0.25 else 0)
        - (5 if contrast < 22 else 0),
        32,
        98,
    )
    clarity_score = _clamp(photo_quality, 25, 98)

    score = _clamp(
        organisation_score * 0.34
        + openness_score * 0.34
        + light_score * 0.19
        + clarity_score * 0.13,
        20,
        97,
    )

    components = [
        {
            "key": "organisation",
            "label": "Organisation",
            "value": organisation_score,
            "hint": _component_hint("organisation", organisation_score),
        },
        {
            "key": "openness",
            "label": "Walkway openness",
            "value": openness_score,
            "hint": _component_hint("openness", openness_score),
        },
        {
            "key": "light",
            "label": "Light",
            "value": light_score,
            "hint": _component_hint("light", light_score),
        },
        {
            "key": "clarity",
            "label": "Photo clarity",
            "value": clarity_score,
            "hint": _component_hint("clarity", clarity_score),
        },
    ]

    findings: list[dict[str, str]] = []
    if detection_error:
        findings.append(
            {
                "tone": "attention",
                "title": "Object detection wasn't available",
                "text": "This report uses general image signals only. Check the app setup and try another scan for object-aware suggestions.",
            }
        )
    if walkway_risk == "high":
        findings.append(
            {
                "tone": "attention",
                "title": "Possible walkway pinch point",
                "text": f"{_capitalise(_friendly_group(walkway_items))} sit in the lower-central area of the photo, which may be part of a walking route.",
            }
        )
    elif walkway_risk == "moderate":
        findings.append(
            {
                "tone": "info",
                "title": "One object to check",
                "text": f"{_capitalise(_friendly_group(walkway_items))} appears in the lower-central area. It may be worth checking from the doorway.",
            }
        )
    if clutter_level == "high":
        findings.append(
            {
                "tone": "attention",
                "title": "The room reads visually busy",
                "text": f"{total} items are visible and several sit low in the frame. Grouping small items can make the space easier to scan at a glance.",
            }
        )
    if light_level in {"dim", "low"}:
        findings.append(
            {
                "tone": "attention",
                "title": "The photo looks dim",
                "text": "Brightness is approximate, but adding a task light or opening curtains may make the room easier to use.",
            }
        )
    if not items and not detection_error:
        findings.append(
            {
                "tone": "info",
                "title": "No supported objects recognised",
                "text": "Try a wider photo from the doorway with the lights on. The suggestions below focus on habits and photo quality.",
            }
        )
    if goal_id == "study" and study_items:
        findings.append(
            {
                "tone": "positive",
                "title": "Study items spotted",
                "text": f"{_capitalise(_friendly_group(study_items))} can be seen. A clear surface and one predictable home for supplies will make starting work easier.",
            }
        )
    if not findings:
        findings.append(
            {
                "tone": "positive",
                "title": "A calm starting point",
                "text": "The floor line looks fairly open and the light is balanced in this photo. Keep the habits that are working.",
            }
        )
    findings = findings[:3]

    warnings: list[str] = []
    if detection_error:
        warnings.append(detection_error)
    if sharpness_label == "soft":
        warnings.append(
            "This photo looks soft. Small objects may have been missed; a sharper scan will be more reliable."
        )
    if light_level == "dim":
        warnings.append(
            "The photo is quite dark. Lighting estimates from images are approximate, not a light-meter reading."
        )
    if brightness > 205 or bright_ratio > 0.3:
        warnings.append(
            "Large bright areas may hide detail near windows or lamps. Consider a second angle."
        )

    attention_bits: list[str] = []
    if walkway_risk == "high":
        attention_bits.append("a few possible walkway pinch points")
    elif walkway_risk == "moderate":
        attention_bits.append("one possible walkway item")
    if clutter_level == "high":
        attention_bits.append("some visual clutter")
    if light_level in {"dim", "low"}:
        attention_bits.append("dim lighting in the photo")

    if items:
        summary = (
            f"We spotted {total} room item{'s' if total != 1 else ''}, including "
            f"{_friendly_group(items)}."
        )
        if attention_bits:
            summary += " The photo also shows " + ", ".join(attention_bits) + "."
        if not attention_bits:
            summary += " The floor line and light look balanced in this photo; keep what is working."
    elif detection_error:
        summary = (
            "Automatic object detection wasn't available for this scan, so this report "
            "focuses on general room conditions and small habits."
        )
    else:
        summary = (
            "We couldn't confidently recognise furniture or objects in this photo. "
            "A wider angle from the doorway, with the lights on, should give a more useful scan."
        )

    category_counts = Counter(item["class_name"] for item in items)
    stats = {
        "objects": total,
        "small_items": len(small_items),
        "large_furniture": len(large_furniture),
        "walkway_items": len(walkway_items),
        "study_items": len(study_items),
        "seating": len(seating),
        "categories": dict(category_counts),
    }

    analysis = {
        "score": score,
        "score_label": _score_label(score),
        "components": components,
        "clutter": {
            "level": clutter_level,
            "label": {
                "low": "Low visual clutter",
                "moderate": "Some visual clutter",
                "high": "Visually busy",
            }[clutter_level],
        },
        "walkway": {
            "risk": walkway_risk,
            "count": len(walkway_items),
            "labels": [item["label"] for item in walkway_items],
            "label": {
                "low": "No obvious walkway items",
                "moderate": "One possible walkway item",
                "high": "Possible walkway pinch points",
            }[walkway_risk],
        },
        "light": {
            "level": light_level,
            "label": {
                "dim": "Dim in this photo",
                "low": "A little dim",
                "balanced": "Balanced in this photo",
                "bright": "Bright in this photo",
            }.get(light_level, "Balanced in this photo"),
        },
        "photo": {
            "quality": clarity_score,
            "sharpness": sharpness_label,
            "label": {
                "soft": "Soft focus",
                "clear": "Clear enough",
                "crisp": "Crisp",
            }.get(sharpness_label, "Clear enough"),
        },
        "summary": summary,
        "findings": findings,
        "warnings": warnings,
        "stats": stats,
        "metrics": metrics,
        "goal_id": goal_id,
        "detection_error": detection_error,
        "disclaimer": DISCLAIMER,
    }
    return analysis, findings, stats


def _candidate(
    *,
    rule_key: str,
    title: str,
    description: str,
    category: str,
    priority: str,
    effort: str,
    why: str,
    objects: list[str],
    base_score: int,
) -> dict[str, Any]:
    return {
        "rule_key": rule_key,
        "title": title,
        "description": description,
        "category": category,
        "priority": priority,
        "effort": effort,
        "why": why,
        "objects": list(dict.fromkeys(objects)),
        "_base_score": base_score,
    }


def _build_candidates(
    items: list[dict[str, Any]],
    metrics: dict[str, Any],
    goal_id: str,
    detection_error: str | None,
    analysis: dict[str, Any],
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    goal = GOAL_BY_ID[goal_id]
    placed = [item for item in items if item["has_box"]]
    walkway_items = [
        item
        for item in placed
        if item["class_name"] in WALKWAY_CANDIDATES
        and 0.12 <= item["cx"] <= 0.88
        and (item["bottom"] >= 0.62 or item["cy"] >= 0.55)
    ]
    lower_items = [item for item in placed if item["bottom"] >= 0.72 or item["cy"] >= 0.62]
    small_items = [
        item
        for item in items
        if item["class_name"] in SMALL_ITEMS and (not item["has_box"] or item["area"] < 0.06)
    ]
    study_items = [item for item in items if item["class_name"] in STUDY_ITEMS]
    bag_items = [item for item in items if item["class_name"] in BAGS]
    large_furniture = [item for item in items if item["class_name"] in LARGE_FURNITURE]
    seating = [item for item in items if item["class_name"] in SEATING]
    tv_items = [item for item in items if item["class_name"] == "tv"]
    bed_items = [item for item in items if item["class_name"] == "bed"]
    decor_items = [item for item in items if item["class_name"] in DECOR]
    light_level = str(metrics.get("light_level", "balanced"))
    brightness = float(metrics.get("brightness", 140) or 140)
    total = len(items)

    if walkway_items:
        count = len(walkway_items)
        phrase = _friendly_group(walkway_items)
        if count == 1:
            title = f"Move the {walkway_items[0]['label'].lower()} out of the walking route"
        else:
            title = "Open up the central walking route"
        description = (
            f"{_capitalise(phrase)} "
            f"{'sits' if count == 1 else 'sit'} in the lower-central part of the photo, "
            "which may be part of the path through the room. Try moving the item toward a wall "
            "or giving it a clearer home, then check that you can walk through without stepping around it."
        )
        candidates.append(
            _candidate(
                rule_key="walkway_corridor",
                title=title,
                description=description,
                category="clearance",
                priority="high" if count >= 2 else "medium",
                effort="quick",
                why=f"Based on the position of {phrase} in the lower-central area of this photo.",
                objects=[item["label"] for item in walkway_items],
                base_score=44 if count >= 2 else 30,
            )
        )

    if bag_items:
        phrase = _friendly_group(bag_items)
        candidates.append(
            _candidate(
                rule_key="bags_home",
                title="Give bags and cases a regular home",
                description=(
                    f"{_capitalise(phrase)} detected in the room. A hook by the door, a basket "
                    "under a desk or the bottom of a wardrobe can keep bags off the floor and make "
                    "the room feel calmer without buying new furniture."
                ),
                category="organisation",
                priority="medium",
                effort="quick",
                why=f"{_capitalise(phrase)} detected; bags are easy to move but often land on the floor.",
                objects=[item["label"] for item in bag_items],
                base_score=25,
            )
        )

    if len(small_items) >= 3:
        phrase = _friendly_group(small_items)
        candidates.append(
            _candidate(
                rule_key="small_items_group",
                title="Group small items into one landing spot",
                description=(
                    f"{_capitalise(phrase)} can be seen across the surfaces in this photo. "
                    "Choose one tray, drawer or basket near where you naturally put things down. "
                    "When every small item has one home, the room reads as calmer even if the same "
                    "number of things are still there."
                ),
                category="organisation",
                priority="medium",
                effort="quick",
                why=f"Based on {len(small_items)} small everyday items detected in the photo.",
                objects=[item["label"] for item in small_items],
                base_score=24,
            )
        )

    if study_items:
        phrase = _friendly_group(study_items)
        is_goal = goal_id == "study"
        candidates.append(
            _candidate(
                rule_key="study_zone",
                title=(
                    "Reset the study surface before your next session"
                    if is_goal
                    else "Give study items a dedicated zone"
                ),
                description=(
                    f"{_capitalise(phrase)} can be seen. Keep the work surface clear enough to "
                    "start in under a minute: leave out the tool for the current task, park supplies "
                    "in one tray, and move drinks to a spot where they cannot spill on electronics."
                ),
                category="study",
                priority="high" if is_goal else "medium",
                effort="quick",
                why=(
                    f"You chose a study-focused scan and {phrase} was detected."
                    if is_goal
                    else f"Triggered by study-related items detected: {phrase}."
                ),
                objects=[item["label"] for item in study_items],
                base_score=34 if is_goal else 24,
            )
        )
    elif goal_id == "study":
        candidates.append(
            _candidate(
                rule_key="study_setup",
                title="Choose one clear, focused study surface",
                description=(
                    "No desk, laptop or books were clearly recognised, so start by choosing the "
                    "surface you want to use. Clear it completely, add a lamp if needed, and keep "
                    "only the items for one task within reach. A consistent study spot is more useful "
                    "than a perfect-looking room."
                ),
                category="study",
                priority="medium",
                effort="medium",
                why="You selected a study-focused scan; no supported study objects were detected.",
                objects=[],
                base_score=22,
            )
        )

    if light_level in {"dim", "low"}:
        candidates.append(
            _candidate(
                rule_key="add_light",
                title="Layer in a little more light",
                description=(
                    "The photo looks dim overall. Open any curtains, then add a warm lamp near the "
                    "spot you use most. Aim light at the task (desk, reading chair or wardrobe) "
                    "rather than lighting the whole room evenly. Photo brightness is approximate, "
                    "not a calibrated measurement."
                ),
                category="lighting",
                priority="high" if brightness < 80 else "medium",
                effort="quick",
                why=f"The photo's average brightness is low (about {round(brightness)}/255).",
                objects=[],
                base_score=31 if brightness < 80 else 22,
            )
        )
    elif brightness > 205 or float(metrics.get("bright_ratio", 0) or 0) > 0.25:
        candidates.append(
            _candidate(
                rule_key="soften_light",
                title="Soften the brightest light source",
                description=(
                    "Large bright areas are visible in the photo. If a lamp or window creates glare "
                    "on a screen or work surface, angle the lamp away or add a translucent shade. "
                    "The goal is comfortable, even light rather than a darker room."
                ),
                category="lighting",
                priority="low",
                effort="quick",
                why="Bright, overexposed areas are present in this photo.",
                objects=[],
                base_score=17,
            )
        )

    if not walkway_items and len(lower_items) >= 2:
        candidates.append(
            _candidate(
                rule_key="floor_check",
                title="Check the floor line from the doorway",
                description=(
                    f"{len(lower_items)} items sit low in this photo, though none was flagged directly "
                    "in the central path. Stand at the doorway and look along the floor: anything you "
                    "would step around is a candidate to move, even if the photo missed it."
                ),
                category="clearance",
                priority="medium" if goal_id == "walkway" else "low",
                effort="quick",
                why=f"{len(lower_items)} detections sit in the lower part of the photo.",
                objects=[item["label"] for item in lower_items],
                base_score=23 if goal_id == "walkway" else 15,
            )
        )

    if len(large_furniture) >= 3 or (goal_id == "space" and total >= 3):
        phrase = _friendly_group(large_furniture) if large_furniture else "the larger pieces"
        candidates.append(
            _candidate(
                rule_key="furniture_space",
                title="Let the larger furniture breathe",
                description=(
                    f"{_capitalise(phrase)} visible in the room. If the space feels tight, try one "
                    "small layout experiment at a time: clear a route, then move a single piece a few "
                    "centimetres away from a wall or swap one seat for a stool. Keep what makes the "
                    "room easier to use, not just what looks tidier in a photo."
                ),
                category="layout",
                priority="high" if goal_id == "space" else "low",
                effort="medium",
                why=(
                    f"You selected a space-focused scan and {len(large_furniture)} larger furniture "
                    "items were detected."
                    if goal_id == "space"
                    else f"{len(large_furniture)} larger furniture items share this room."
                ),
                objects=[item["label"] for item in large_furniture],
                base_score=33 if goal_id == "space" else 14,
            )
        )

    if tv_items and seating:
        candidates.append(
            _candidate(
                rule_key="viewing_corner",
                title="Tidy the line between seating and screen",
                description=(
                    "A TV and seating are both visible. Check the floor between them and move low "
                    "tables, bags or charging cables out of the direct line. Keep remotes together in "
                    "one spot so the corner is easy to use without searching."
                ),
                category="layout",
                priority="low",
                effort="quick",
                why="A TV and seating were detected together in this photo.",
                objects=[item["label"] for item in [*tv_items, *seating]],
                base_score=18,
            )
        )

    if bed_items and (seating or len(large_furniture) >= 2):
        others = _friendly_group([item for item in [*seating, *large_furniture] if item["class_name"] != "bed"])
        candidates.append(
            _candidate(
                rule_key="bed_channel",
                title="Keep a clear channel beside the bed",
                description=(
                    f"A bed and {others} share the space. Leave the side you get out of most often "
                    "free of bags, clothes and boxes, even if the rest of the room needs a longer "
                    "reset. A predictable route beside the bed makes the whole room easier to use."
                ),
                category="clearance",
                priority="medium",
                effort="quick",
                why="A bed and additional seating or furniture were detected in this photo.",
                objects=[item["label"] for item in [*bed_items, *seating, *large_furniture]],
                base_score=25,
            )
        )

    if goal_id == "space" and (len(small_items) >= 2 or total >= 5):
        candidates.append(
            _candidate(
                rule_key="vertical_space",
                title="Look up for extra storage",
                description=(
                    "With several items visible, the wall above a desk or dresser may be more useful "
                    "than the floor. A shelf, pegboard or a few hooks can take bags, cables and "
                    "everyday tools off surfaces. Choose fittings suited to the wall and keep heavier "
                    "items low."
                ),
                category="layout",
                priority="medium",
                effort="medium",
                why="You chose a space-focused scan with several visible items.",
                objects=[item["label"] for item in small_items],
                base_score=27,
            )
        )

    if len(decor_items) >= 2:
        candidates.append(
            _candidate(
                rule_key="decor_cluster",
                title="Give decor one deliberate cluster",
                description=(
                    "Plants and small decor objects are visible. Try grouping two or three together "
                    "on one surface or shelf instead of spreading them across the room. A single "
                    "intentional cluster reads as calmer and is easier to dust."
                ),
                category="layout",
                priority="low",
                effort="quick",
                why=f"{len(decor_items)} decor items were detected in different parts of the photo.",
                objects=[item["label"] for item in decor_items],
                base_score=12,
            )
        )

    if not items and not detection_error:
        candidates.extend(
            [
                _candidate(
                    rule_key="rescan_angle",
                    title="Take one more angle from the doorway",
                    description=(
                        "No supported objects were clearly recognised, which usually means the photo "
                        "is too close, too dim, or the room is mostly out of frame. From the doorway, "
                        "hold the phone at chest height and include the floor, walls and as much of the "
                        "room as possible."
                    ),
                    category="scan",
                    priority="medium",
                    effort="quick",
                    why="No supported room objects were detected in this photo.",
                    objects=[],
                    base_score=26,
                ),
                _candidate(
                    rule_key="surface_reset",
                    title="Reset one surface",
                    description=(
                        "Pick the surface that bothers you most and clear it completely. Put back only "
                        "what you use there regularly. One completed zone gives you a reference point "
                        "for the rest of the room."
                    ),
                    category="organisation",
                    priority="medium",
                    effort="quick",
                    why="A general starting point when no specific objects were detected.",
                    objects=[],
                    base_score=20,
                ),
            ]
        )

    # Always-available small habits. These only make the cut when there are not
    # already three stronger, specific suggestions.
    fallbacks = [
        _candidate(
            rule_key="doorway_walkthrough",
            title="Try a doorway walk-through",
            description=(
                "Open the door and walk in as if seeing the room for the first time. Move anything "
                "you have to step around, then note the first three things that catch your eye. Those "
                "are your next small wins; no full redesign needed."
            ),
            category="clearance",
            priority="low",
            effort="quick",
            why="A practical general check that uses your own view of the room.",
            objects=[],
            base_score=13,
        ),
        _candidate(
            rule_key="one_zone",
            title="Finish one visible zone",
            description=(
                "Choose a drawer, shelf or corner that is currently bothering you. Empty it, wipe the "
                "surface, and return only what belongs there. A single finished zone makes the rest of "
                "the room easier to read."
            ),
            category="organisation",
            priority="low",
            effort="quick",
            why="A focused reset is easier to repeat than a whole-room clear-out.",
            objects=[],
            base_score=11,
        ),
        _candidate(
            rule_key="five_minute_reset",
            title="Make the reset five minutes long",
            description=(
                "Set a five-minute timer and return stray cups, books and bags to their homes. Stop "
                "when the timer ends. Small, repeatable resets keep the floor clearer than occasional "
                "big clear-outs."
            ),
            category="organisation",
            priority="low",
            effort="quick",
            why="A low-effort habit that supports the organisation goal.",
            objects=[],
            base_score=10,
        ),
    ]

    # Rank by priority, goal focus and how specific the finding is.
    focus = goal["category_focus"]
    for candidate in candidates:
        score = candidate["_base_score"]
        score += {"high": 30, "medium": 17, "low": 7}[candidate["priority"]]
        if focus and candidate["category"] == focus:
            score += 13
        if goal_id == "space" and candidate["category"] in {"layout", "clearance"}:
            score += 5
        if goal_id == "general":
            score += 2
        score += min(len(candidate["objects"]), 3)
        candidate["_rank"] = score

    ordered = sorted(candidates, key=lambda item: item["_rank"], reverse=True)
    selected: list[dict[str, Any]] = []
    for candidate in ordered:
        if len(selected) >= 5:
            break
        selected.append(candidate)

    existing_keys = {item["rule_key"] for item in selected}
    for fallback in fallbacks:
        if len(selected) >= 3:
            break
        if fallback["rule_key"] not in existing_keys:
            selected.append(fallback)
            existing_keys.add(fallback["rule_key"])

    # If the engine somehow produced fewer than three, top up with the remaining
    # fallbacks in order.
    if len(selected) < 3:
        for fallback in fallbacks:
            if fallback["rule_key"] not in existing_keys:
                selected.append(fallback)
                existing_keys.add(fallback["rule_key"])
            if len(selected) >= 3:
                break

    # Final order: rank score, with selected fallbacks naturally at the end.
    selected.sort(key=lambda item: item.get("_rank", 0), reverse=True)
    for item in selected:
        item.pop("_rank", None)
        item.pop("_base_score", None)
    return selected


def build_report(
    detections: list[dict[str, Any]],
    metrics: dict[str, Any],
    goal_id: str = "general",
    detection_error: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create the analysis payload and 3–5 prioritised recommendations.

    Returns ``(analysis, recommendations)``. Both are JSON serialisable and can
    be rebuilt later after the user corrects a detection.
    """
    if goal_id not in GOAL_BY_ID:
        raise ValueError(f"Unknown room goal: {goal_id}")
    items = _prepare_items(detections)
    analysis, _findings, _stats = _build_analysis(
        items, metrics, goal_id, detection_error
    )
    recommendations = _build_candidates(
        items, metrics, goal_id, detection_error, analysis
    )
    return analysis, recommendations
