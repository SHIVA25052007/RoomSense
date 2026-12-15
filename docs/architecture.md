# RoomSense architecture

This document explains how a room photo becomes an explainable report, where the data goes,
and which parts of the code are responsible. It is written for teammates who need to extend
or demo the project.

## 1. System overview

RoomSense is a single Python service with a static, mobile-first frontend. There is no build
step and no external AI API at scan time.

```text
┌─────────────────────────── browser ────────────────────────────┐
│  index.html + style.css + script.js                            │
│  hash router · capture · report · history · progress · privacy │
└───────────────────────────────┬────────────────────────────────┘
                                │ fetch / multipart
┌───────────────────────────────▼────────────────────────────────┐
│ Flask app (backend/app.py)                                      │
│                                                                 │
│  /api/scans ──► scan_service.create_scan_from_upload            │
│                    │                                            │
│                    ├─ image_utils.prepare_upload                │
│                    │    Pillow validation, EXIF strip, resize   │
│                    ├─ image_utils.store_image                   │
│                    │    JPEG + thumbnail, OpenCV metrics        │
│                    ├─ detector.get_detector().detect            │
│                    │    ONNX/OpenCV DNN (or Ultralytics)        │
│                    ├─ recommendations.build_report              │
│                    │    score, findings, 3–5 actions            │
│                    └─ database.create_scan                      │
│                                                                 │
│  /api/recommendations/<id> ──► database.set_recommendation_status
│  /api/stats ─────────────────► database.get_stats               │
└───────────────┬──────────────────────────────┬──────────────────┘
                │                              │
        instance/roomsense.sqlite3     instance/uploads/*.jpg
```

The service is deliberately boring: one process, one SQLite file, one upload folder. That
makes the prototype easy to run on a laptop and easy to reason about during a demo.

## 2. Request lifecycle: creating a scan

`POST /api/scans` accepts `multipart/form-data`:

| Field | Required | Notes |
| --- | --- | --- |
| `image` (or `photo`) | yes | JPEG, PNG or WebP; validated by content, not just extension |
| `goal` | yes | one of `walkway`, `organise`, `study`, `space`, `general` |
| `room_name` | no | trimmed to 60 characters; defaults to “My room” |
| `consent` | yes | truthy value; without it the request is rejected with 400 |

The route (`backend/app.py`) checks the goal and consent before doing expensive work, then
calls `create_scan_from_upload` (`backend/scan_service.py`). That function:

1. Creates a UUID scan ID.
2. Calls `prepare_upload` (`backend/image_utils.py`):
   - enforces the configured byte limit and pixel-count guard;
   - opens with Pillow and verifies the format is JPEG/PNG/WebP;
   - applies `ImageOps.exif_transpose`, normalises to RGB and resizes the longest edge to
     `IMAGE_MAX_DIM` (1600 px);
   - re-encodes as JPEG, which removes EXIF (including GPS) and other metadata.
3. Calls `store_image`:
   - writes the normalised JPEG and a thumbnail (`THUMBNAIL_MAX_DIM`, 560 px);
   - converts to BGR and computes visual metrics with OpenCV.
4. Runs detection. A `DetectorError` is captured, not raised: the scan continues with
   image-only guidance and a warning in the report.
5. Calls `build_report` with detections, metrics and the goal. The result is a JSON-safe
   analysis dictionary and a list of 3–5 recommendations.
6. Persists the scan, detections and recommendations in one transaction, then serialises
   the full report.

If anything fails after files were written, the service deletes both files before
re-raising. This prevents orphaned images when validation or database writes fail.

### Image metrics

`image_utils.py` computes:

- **brightness** — mean grayscale value;
- **contrast** — standard deviation of grayscale;
- **bright_ratio** — fraction of near-white pixels;
- **edge_density** — Canny edge fraction over the whole frame;
- **lower_edge_density** — the same signal over the lower band (from 62% down), where floor
  clutter is usually visible;
- **photo_quality / sharpness** — Laplacian variance mapped to a 0–100-style score;
- **light_level** and **sharpness_label** — human-readable bands used by the rules and UI.

These are intentionally simple and fast. They are signals, not measurements.

## 3. Detection

`backend/detector.py` exposes one `RoomDetector` class with two interchangeable backends.

### Default: ONNX + OpenCV DNN

- Model: `models/yolov8n.onnx`, about 12.3 MB.
- Input: letterboxed 640 × 640 RGB, scaled to 0–1.
- Output: `(1, 84, 8400)` — four box coordinates plus 80 COCO class scores.
- Post-processing: confidence filter (`0.35`), transpose when required, class-aware NMS
  (`0.45`), coordinate mapping back to the original image, normalised boxes.
- Mapping: only the curated 32-class `ROOM_CLASSES` catalogue is returned; `person` is
  excluded even though COCO contains it.
- Loading: lazy, guarded by a load lock; inference is serialised by an inference lock.
- Download: if weights are missing and auto-download is enabled, the file is fetched,
  size-checked and SHA-256 verified before being moved into place. A failed check deletes
  the partial file.

### Optional: Ultralytics

Set `ROOMSENSE_YOLO_BACKEND=ultralytics` and provide a `.pt` file. This is useful for
fine-tuning, but requires PyTorch. The same curated mapping and normalisation apply. The
`auto` mode prefers ONNX and falls back to Ultralytics when appropriate.

### Why ONNX is the default

- PyTorch is a large dependency and is blocked by Windows Application Control on at least
  one development machine (`WinError 4551` loading `torch_python.dll`).
- OpenCV DNN is already needed for image metrics, loads quickly on CPU and is adequate for
  a prototype.
- The ONNX file has a pinned checksum, so demos are reproducible.

## 4. Scoring and recommendations

`backend/recommendations.py` is the product’s brain. It is deliberately rule-based so every
output can be explained.

### Signals

Four components are computed from detections and metrics:

| Component | Inputs | Range |
| --- | --- | --- |
| Organisation | object count, small-item count, lower-frame density, overall edge density | 32–97 |
| Walkway openness | chairs/bags/suitcases in the lower-central region, lower-object count | 28–97 |
| Light | brightness distance from a balanced reference, contrast, bright ratio | 32–98 |
| Photo clarity | photo quality / Laplacian sharpness | 25–98 |

The overall score is:

```text
score = 0.34 × organisation
      + 0.34 × walkway openness
      + 0.19 × light
      + 0.13 × photo clarity
```

clamped to **20–97**. The goal does **not** change these weights; it changes which
recommendations rank first. This keeps the score comparable across goals and avoids the
illusion that the same room is “better” just because the user picked a different objective.

### Findings

The analysis includes tone-tagged findings (`attention`, `info`, `positive`) such as
“Possible walkway pinch point”, “Light looks dim” or “A clear, well-lit photo”. It also
includes warnings for low light, soft photos, a detector failure or a nearly empty frame.
The report UI renders these directly, so the explanation is not buried in prose.

### Recommendation selection

`_build_candidates` creates rule candidates with a category, priority, effort, objects and
an explanation. Selection:

1. Rank by base relevance + priority weight + goal-focus bonus + specificity.
2. Take the top **5**.
3. If fewer than **3** remain, add ordered fallbacks (for example a walk-through or a
   rescan-angle action).
4. Persist the final order and the `rule_key`, so the UI can explain and test each action.

Categories: walking routes, organisation, study space, space & layout, lighting and scan
quality. Each recommendation stores the objects that triggered it; the “Why this?” copy is
generated from those objects, not invented.

### Corrections

`recompute_scan` rebuilds the report from the stored metrics and the corrected detection
list. It replaces the recommendations for that scan in the database. This means a
correction can change the score, the findings and the plan — without re-running the model.

## 5. Database

SQLite is initialised in `backend/database.py` with foreign keys and WAL enabled where
supported. The schema has three main tables:

- **scans** — ID, timestamps, room name, goal, review status, image filenames and
  dimensions, score, serialised analysis, summary and consent timestamp.
- **detections** — class name, label, confidence, normalised box, source (`model` or
  `user`), linked to a scan with `ON DELETE CASCADE`.
- **recommendations** — rule key, copy, category, priority, effort, explanation, objects,
  status, order and completion timestamp.

`analysis_json` holds the full report payload (components, findings, metrics, warnings,
clutter/walkway/light summaries). Detections and recommendations stay normalised because
they are updated independently.

Progress is computed from recommendation statuses:

```text
percent = completed / total × 100
```

`skipped` and `not_applicable` remain in the denominator for transparency, but are not
counted as wins. `GET /api/stats` aggregates scans, actions, categories, recent wins and the
four most recent room summaries.

## 6. Frontend

The frontend is a static SPA served by Flask:

- **Routing:** hash routes (`#/home`, `#/scan`, `#/scanning`, `#/results/<id>`,
  `#/history`, `#/progress`, `#/privacy`). No server-side routing is required.
- **State:** a small in-memory `state` object (meta, goals, catalog, current scan, history,
  progress, camera stream, preview URL, route token).
- **Views:** sections with `data-view` attributes; the router toggles `hidden` and updates
  titles, nav states and focus.
- **Capture:** `getUserMedia` with `facingMode: environment`, canvas snapshot, native camera
  input fallback, upload validation, consent gate and a scanning screen with rotating status
  copy.
- **Report:** annotated photo with normalised boxes, score ring, signal bars, findings,
  3–5 recommendation cards, detection correction form, mark-reviewed and delete actions.
- **History/progress:** fetch summaries and stats, filter client-side by goal, render
  relative dates and progress bars.
- **Resilience:** route tokens prevent stale responses from overwriting a newer view; errors
  are shown as toasts and inline empty states.
- **Design:** self-hosted Fraunces/Manrope, responsive from 320 px up, fixed bottom nav on
  mobile, reduced-motion support and print styles.
- **PWA basics:** manifest, theme colour, SVG favicon and PNG icons. The app is installable
  but does not add a service worker, so it is not an offline scanner.

## 7. Security and privacy

- **Consent:** enforced server-side, not just in the UI.
- **Upload validation:** content-based format check, pixel-count guard, byte limit and
  re-encoding. Filenames are generated server-side; paths are resolved and checked before
  serving.
- **EXIF:** removed by re-encoding; GPS and camera metadata do not survive.
- **Headers:** CSP, `X-Content-Type-Options`, `X-Frame-Options: DENY`, referrer policy,
  permissions policy (camera for self only) and HSTS when served over HTTPS.
- **Errors:** API errors are JSON; unexpected exceptions are logged server-side and return
  a generic message.
- **Data deletion:** deletes database rows and both image files. “Delete all” does the same
  for every scan.
- **Retention:** optional startup cleanup; disabled by default.
- **No accounts:** this is a demo prototype. Public deployment needs authentication, HTTPS,
  a real secret key and a data policy. The README states this.

## 8. Failure modes and trade-offs

| Failure | Behaviour |
| --- | --- |
| Model missing and download disabled/failed | Scan still completes with image-only guidance and a visible warning |
| Corrupt or unsupported image | 400 with a user-facing message; no files left behind |
| Image too large | 413 from Flask’s limit handler, with the configured MB value |
| Detector throws during inference | Caught as `DetectorError`; scan continues with a warning |
| Duplicate/overlapping boxes | Class-aware NMS; people are dropped |
| User adds a missed object | Stored with source `user` and zero box; rules re-run |
| User removes a detection | Row deleted; rules re-run; score can change |
| Stale frontend request | Route token discards the old response |
| Database locked | WAL + busy timeout; one process per database recommended |

Deliberate trade-offs:

- **Single photo, not multi-view 3D.** Fast and explainable, but cannot measure the room.
- **COCO classes only.** No lamp/wardrobe labels; the correction flow mitigates this.
- **Rule-based recommendations.** Less “AI magic”, but far easier to justify to a judge and
  to debug when a suggestion is wrong.
- **SQLite.** Perfect for a demo and local privacy; not intended for multi-user scale.
- **No frontend framework.** Zero build step and small surface area, at the cost of manual
  DOM rendering.

## 9. Extending the project

- **Add a goal:** add an entry to `GOALS` and map its `category_focus`; the UI and API read
  the catalogue automatically.
- **Add a recommendation rule:** add a candidate in `_build_candidates` with a unique
  `rule_key`, evidence objects and a clear `why`. Add a unit test for the trigger.
- **Fine-tune detection:** train YOLOv8 on room photos, export to ONNX with the same output
  layout, place it in `models/` and point `ROOMSENSE_YOLO_ONNX` at it.
- **Add accounts:** introduce a user table and scope every query by user ID; do not ship the
  current global history to a public audience.
- **Add a service worker:** cache the shell and last report for offline viewing, but keep
  uploads online.

## 10. Verification

- 26 pytest tests cover the API and rules engine (fake detector for speed).
- `scripts/smoke_test.py` exercises the real ONNX model on the demo photo.
- The UI was checked in Chrome at desktop and mobile widths, including navigation, capture
  states, report interactions, history filters, progress and privacy.
- Screenshots in `screenshots/` were captured from the running app with Playwright.

See [`testing.md`](testing.md) for commands and the manual test matrix.
