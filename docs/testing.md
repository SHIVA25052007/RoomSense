# Testing RoomSense

This page records what is automated, what was checked manually, and what still needs a
physical-device or deployment pass.

## Test environment

| Item | Value |
| --- | --- |
| OS | Windows 11 |
| Python | 3.11.9 (virtual environment in `.venv`) |
| Flask | 3.1.x |
| OpenCV | 5.1.x |
| NumPy | 2.4.x |
| Pillow | 13.x |
| pytest | 9.2.x |
| Browser | Google Chrome (headless via Playwright for UI checks) |

The project targets Python 3.10–3.12. The versions above are the ones used for the recorded
run; `requirements.txt` intentionally uses compatible ranges rather than exact pins.

## Automated tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Recorded result:

```text
..........................                                               [100%]
26 passed in 1.16s
```

The API tests replace the real detector with a deterministic `FakeDetector`, so they run in
about a second and never download a model. The fake returns a fixed set of chair, backpack,
table, laptop and cup detections; the real image validation, OpenCV metrics, rule engine,
SQLite persistence and file handling are still exercised.

### What is covered

| Area | Tests |
| --- | --- |
| Health and metadata | `/api/health`, `/api/meta`, five goals, object catalogue, warm-up endpoint |
| Input validation | missing photo, missing consent, invalid bytes, unknown goal, oversized request |
| Scan creation | full report shape, score bounds, detections, 3–5 recommendations, progress, image URLs |
| Image handling | full image and thumbnail served as JPEG, resized to the configured limits |
| Metadata privacy | EXIF tags (camera, model, orientation) are absent after storage |
| Security headers | CSP, frame denial, nosniff, referrer policy, camera permissions, API no-store |
| Corrections | add a supported object, remove a detection, reject an unsupported class |
| Action state | completed/open transitions, invalid status rejected, reviewed timestamp |
| Statistics | totals, completion percent, recent wins, recent scans, goal catalogue |
| History | list, goal filter, invalid filter, summary fields |
| Deletion | single scan removes both files; delete-all removes everything; 404s are JSON |
| Rule engine | goals, empty detections, walkway risk, study priority, clutter, dim light, malformed rows, score bounds |

Run a single file or test:

```bash
python -m pytest tests/test_recommendations.py -q
python -m pytest tests/test_api.py -q
python -m pytest tests/test_api.py::test_create_scan_returns_a_complete_report -q
```

## Real-model smoke test

The automated suite cannot prove that the ONNX file, OpenCV DNN and class mapping work
together. This script does:

```bash
python scripts/smoke_test.py
```

Recorded run on the bundled demo photo (1200 × 800, `frontend/assets/hero-room.jpg`):

```text
Configured backend: auto
Active backend: YOLOv8n ONNX · OpenCV DNN
Model: yolov8n.onnx (present: True)
Detections: 6
  Chair      0.88
  Sofa       0.87
  Chair      0.64
  Chair      0.57
  Table      0.48
  Sink       0.48
Smoke test passed.
```

The checksum of the model used was:

```text
190ba5f1e61411a001683e349d6b2cdb0804c0dc67a5e34cd8ff6fd00ee54b4d
```

You can point the script at another photo:

```bash
python scripts/smoke_test.py --image C:\path\to\room.jpg
```

Exit codes: `0` success, `1` model/image failure, `2` model ran but found no supported
objects.

## Manual browser checks

These checks were performed against the running app with Playwright/Chrome. The dev server
was `python run.py` on `http://127.0.0.1:5000`.

### Core flow

| Check | Result |
| --- | --- |
| Invalid file type shows an inline error and keeps Analyse disabled | Pass |
| Selecting a JPEG shows the preview | Pass |
| Analyse is disabled until consent is checked | Pass |
| Consent enables Analyse | Pass |
| Upload through the real UI creates a report and navigates to `#/results/<id>` | Pass |
| Report shows annotated boxes, score, four signals, findings and 3–5 actions | Pass |
| Add a missed object updates the detection list and plan | Pass |
| Remove a detection restores the list and recomputes the report | Pass |
| Mark an action done updates the “x of y done” chip | Pass |
| Mark reviewed adds the Reviewed chip | Pass |
| History goal filter narrows the card list | Pass |
| Progress page renders stats and room-by-room rows | Pass |
| Delete from the report opens the confirmation dialog, deletes the scan, returns to history | Pass |
| Deleted scan’s API returns 404 | Pass |
| Browser console and page errors during the flow | None |

### Routes and viewport widths

Routes checked: `#/home`, `#/scan`, `#/results/<id>`, `#/history`, `#/progress`, `#/privacy`.

Widths checked: **320, 360, 390, 430, 768 and 1440 px**.

- No horizontal overflow at any width.
- No element extended past the viewport.
- The mobile header fits: logo + privacy icon + icon-only scan button below 420 px, full
  scan label above it.
- The fixed bottom navigation stays inside the viewport and its labels are visible.
- At 768 px the desktop-style top navigation is hidden and the bottom navigation is shown;
  at 1440 px the desktop navigation is shown and the bottom navigation is hidden.
- No JavaScript console errors on any route.
- Screenshots were captured for home, capture, report, history, progress and privacy.

### Responsive layout notes

- The hero’s decorative gold panel originally extended 10 px past the mobile viewport. It
  was pulled inside at ≤720 px and `overflow-x: clip` was added to the body as a guard.
- The mobile top-bar scan label was originally overflowing its 38 px circular button because
  the label was not wrapped in a span. The markup now wraps the label and exposes an
  accessible `aria-label`.
- Body bottom padding was increased from 72 px to 96 px so the fixed bottom navigation no
  longer overlaps the footer at the end of a page.

## Privacy and data checks

| Check | Result |
| --- | --- |
| Consent is required server-side (not only in JS) | Pass (automated) |
| EXIF camera/model/orientation tags removed | Pass (automated) |
| Full image and thumbnail are deleted with a scan | Pass (automated) |
| Delete-all removes every row and file | Pass (automated) |
| Image paths are resolved inside the upload folder | Reviewed in code |
| API responses are `no-store` except images | Pass (automated) |
| Optional retention window removes old scans at startup | Code reviewed; not covered by an automated test |

## Accessibility and UX checks

Implemented and visually checked:

- semantic landmarks (`header`, `nav`, `main`), one `h1` per visible view, skip link;
- labelled form controls, visible focus styles, `aria-current` on navigation;
- `aria-live` toast region and modal confirmation dialog;
- alt text for room images and descriptive labels for icon-only buttons;
- reduced-motion media query and print styles;
- minimum supported width of 320 px.

Not yet audited:

- screen-reader walkthrough (NVDA/VoiceOver);
- automated axe/Lighthouse accessibility score;
- colour-contrast measurement for every state;
- keyboard-only end-to-end pass for the file picker (browser-dependent by nature).

Run these before presenting the project as accessibility-compliant.

## Physical-device checks still recommended

- Live camera preview on an Android phone over an HTTPS tunnel.
- iPhone/Safari camera capture, rotation and upload.
- Large phone photos (12 MP+) against the 12 MB upload limit.
- Slow network/model-download behaviour on a fresh machine.
- Public deployment behind a reverse proxy with HTTPS, authentication and a non-default
  secret key.

## Known limitations confirmed by testing

- The detector is a COCO model; lamps, wardrobes, curtains, clothes and wall art are not
  supported labels. The UI correction flow only accepts the curated 32-class catalogue.
- A single photo cannot measure a room or verify safety. Scores are heuristic and can change
  with framing, exposure and phone rotation before upload.
- The model may detect a sink or table in an unusual scene; users can remove false positives.
- No service worker is registered, so the app is not an offline scanner.
- The prototype has no accounts; all data on one server is shared by anyone who can open it.
  Do not expose it publicly without adding authentication.
