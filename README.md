# RoomSense

**AI-powered room intelligence & improvement assistant**
Scan a room with your phone, understand what is actually in it, and leave with 3–5 practical things you can do next.

Built for the **iQOO Builders Cup · Smart Living** track. The product brief is in
[`RoomSense_iQOO_Builders_Cup_Submission_Blueprint.pdf`](RoomSense_iQOO_Builders_Cup_Submission_Blueprint.pdf).

![RoomSense home screen](screenshots/home-desktop.png)

## Why RoomSense?

Most room apps either give generic cleaning checklists or pretend to measure a space from
one photo. RoomSense takes a narrower, more honest approach:

- **One photo, a clear review.** YOLOv8n finds everyday room objects; OpenCV reads simple
  visual signals such as brightness, visual density and sharpness.
- **Explainable, not magical.** Every report shows what was detected and every suggestion
  says *why* it appeared and which objects triggered it.
- **Small actions, not a renovation.** Each scan returns **3–5 prioritised suggestions**
  with an effort estimate, so the user can start with something that takes 15 minutes.
- **The user stays in control.** They confirm consent, can correct the object list, mark
  actions done or skipped, and delete one scan or all data at any time.
- **Local by default.** Photos and the SQLite database live on the server running the app.
  No cloud vision API, no account, no smart-home hardware.

| Scan report | Progress tracking |
| --- | --- |
| ![Room report with annotated photo and plan](screenshots/results-desktop.png) | ![Progress page with room-by-room completion](screenshots/progress-desktop.png) |

| Mobile home | Mobile capture | Mobile report |
| --- | --- | --- |
| <img src="screenshots/home-mobile.png" width="260" alt="RoomSense mobile home screen"> | <img src="screenshots/capture-mobile.png" width="260" alt="RoomSense mobile capture screen"> | <img src="screenshots/results-mobile.png" width="260" alt="RoomSense mobile room report"> |

More screens in [`screenshots/`](screenshots).

## Quick start

Requirements: **Python 3.10–3.12** (tested on 3.11.9), a modern browser, and about 200 MB
of free disk space for the virtual environment and model.

```bash
git clone https://github.com/SHIVA25052007/RoomSense.git
cd RoomSense
```

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python run.py
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python run.py
```

Open **<http://127.0.0.1:5000>**.

The first scan downloads the YOLOv8n ONNX model (about 12.3 MB) into `models/` and verifies
its SHA-256 before use. Later scans start immediately. To pre-download it:

```bash
python scripts/download_model.py
```

> The default detector uses **OpenCV DNN + ONNX**, so PyTorch is not required. This is
> intentional: it installs quickly and works on Windows machines where Application Control
> blocks PyTorch DLLs.

## A 60-second demo

1. Open the app and choose **Scan a room**.
2. Pick a goal — walking routes, organisation, study space, layout or a general refresh.
3. Take a photo with the live camera, use the phone camera, or upload an image.
4. Confirm you have permission to analyse the room, then press **Analyse my room**.
5. Review the annotated photo, the four room signals and the 3–5 suggestions.
6. Correct the object list if the model missed something; the report and plan update.
7. Mark an action **done** and watch the room and overall progress change.

## Features

| Area | What is implemented |
| --- | --- |
| Guided capture | Live camera preview, native phone-camera fallback, image upload, goal selection, consent, client-side type/size checks |
| Object detection | YOLOv8n via OpenCV DNN ONNX; 32 curated COCO room classes; people excluded; confidence and class-aware NMS |
| Image analysis | EXIF stripping, phone-rotation correction, resizing, thumbnail generation, brightness/contrast/edge/sharpness metrics |
| Explainable report | RoomSense score, four signal bars, findings, warnings, annotated detection boxes, photo-quality feedback |
| Recommendations | Rule engine with 3–5 ranked actions, priority, effort, category, observed objects and a “Why this?” explanation |
| Corrections | Remove a false detection or add a missed supported object; rules are recomputed immediately |
| Action tracking | Mark done, skip, reopen; per-room progress and overall completion rate |
| History | Filter by goal, relative dates, scores, pending/reviewed status, delete one scan |
| Progress | Scans taken, actions completed, completion rate, average score, categories, recent wins, room-by-room progress |
| Privacy | Consent required per scan, local storage, EXIF removal, delete one/all scans with files, optional retention window |
| Mobile-first UI | Hash-routed single-page frontend, fixed bottom navigation, responsive layouts, reduced-motion and print styles, installable manifest |

## How it works

```text
Phone photo
    │
    ▼
Flask  POST /api/scans
    │
    ├── Pillow: validate, re-encode as JPEG, strip EXIF, fix rotation, resize to ≤1600 px
    ├── OpenCV: brightness, contrast, bright-pixel ratio, edge density, lower-frame density,
    │           Laplacian sharpness and photo-quality score
    └── YOLOv8n ONNX (OpenCV DNN): letterbox to 640 × 640, confidence 0.35, NMS 0.45,
            map 80 COCO classes to 32 room classes, drop people, normalise boxes
    │
    ▼
Rule engine
    ├── four signals: organisation, walkway openness, light, photo clarity
    ├── score = 34% organisation + 34% openness + 19% light + 13% clarity, bounded 20–97
    ├── findings and warnings written from the observed evidence
    └── 3–5 ranked recommendations; the chosen goal changes ranking, not the score formula
    │
    ▼
SQLite + JPEGs in instance/
    │
    ▼
Report UI + history + progress
```

### The four room signals

| Signal | What it looks at |
| --- | --- |
| **Organisation** | Number of detected objects, small-item density, lower-frame edge density and overall visual density |
| **Walkway openness** | Chairs, bags and similar objects in the lower-central part of the photo, where a walking route is likely |
| **Light** | Average brightness compared with a balanced reference, contrast, and blown-out highlights |
| **Photo clarity** | Laplacian sharpness and image quality, so the app can warn about a soft or dark photo |

The score is a **conversation starter, not a measurement**. A single photo cannot see behind
furniture, infer the full floor plan, or confirm that a route is legally accessible. The UI
and API say this explicitly.

### The recommendation engine

Each rule is a small, readable function with a `rule_key`, category, priority, effort,
observed objects and a human explanation. The engine:

- caps the plan at **5** suggestions and tops it up to at least **3** with useful fallbacks;
- boosts the category that matches the user’s goal, plus specificity and priority;
- never invents objects: the “Why this?” line cites the detections that triggered the rule;
- re-runs after every detection correction, so the plan stays consistent with the review;
- falls back to image-only guidance if the detector is unavailable, with a visible warning.

### Detection classes

RoomSense surfaces 32 COCO classes that make sense in a room: bed, chair, sofa, bench,
table, TV, laptop, book, keyboard, mouse, phone, cup, bottle, bowl, fridge, microwave,
oven, toaster, sink, toilet, backpack, handbag, suitcase, plant, vase, clock, soft toy,
remote, umbrella, scissors, toothbrush and hair dryer.

COCO has no labels for lamps, wardrobes, curtains, clothes or wall art. That limitation is
handled in the product: the user can add any missed **supported** object and the rules
update. People are deliberately filtered out of results.

## Project structure

```text
RoomSense/
├── backend/
│   ├── __init__.py
│   ├── app.py                 # Flask factory, API routes, security headers, error handling
│   ├── config.py              # Environment-driven configuration
│   ├── database.py            # SQLite schema, queries, stats, progress
│   ├── detector.py            # YOLOv8n ONNX/OpenCV DNN + optional Ultralytics backend
│   ├── image_utils.py         # Upload validation, EXIF stripping, storage, visual metrics
│   ├── recommendations.py     # Goals, scoring, findings and 3–5 recommendation rules
│   └── scan_service.py        # Scan orchestration, corrections, API serialisation
├── frontend/
│   ├── index.html             # All views, SVG icon sprite, dialogs
│   ├── style.css              # Design system and responsive layouts
│   ├── script.js              # Router, capture, report, history, progress
│   ├── manifest.webmanifest   # Installable web app metadata
│   └── assets/                # Fonts, icons, hero image and credits
├── models/README.md           # Model provenance, checksum and backend notes
├── scripts/
│   ├── download_model.py      # Verified ONNX/PT download
│   └── smoke_test.py          # Real-model detection smoke test
├── tests/                     # pytest API and recommendation tests
├── docs/
│   ├── architecture.md
│   └── testing.md
├── screenshots/               # Demo screenshots used in this README
├── instance/                  # Runtime SQLite + uploads (git-ignored)
├── run.py                     # Development entry point
├── requirements.txt
├── requirements-dev.txt
├── requirements-ultralytics.txt
└── .env.example
```

## API overview

All responses are JSON unless noted. Scan images are served as JPEGs.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | App, database and detector status |
| `GET` | `/api/meta` | Goals, categories, supported objects, upload limit, retention, detector status |
| `POST` | `/api/detector/warmup` | Load the model in the background |
| `POST` | `/api/scans` | Create a scan (`multipart/form-data`: `image`, `goal`, `room_name`, `consent`) |
| `GET` | `/api/scans?limit=30&goal=walkway` | List scan summaries, newest first |
| `GET` | `/api/scans/<scan_id>` | Full scan report |
| `POST` | `/api/scans/<scan_id>/confirm` | Mark the report reviewed |
| `DELETE` | `/api/scans/<scan_id>` | Delete a scan and its two image files |
| `DELETE` | `/api/scans` | Delete every scan and stored image |
| `GET` | `/api/scans/<scan_id>/image?size=thumb` | Full image or thumbnail |
| `POST` | `/api/scans/<scan_id>/detections` | Add a missed object (`{"class_name": "chair"}`) and recompute |
| `DELETE` | `/api/scans/<scan_id>/detections/<id>` | Remove a detection and recompute |
| `PATCH` | `/api/recommendations/<id>` | Set status: `open`, `completed`, `skipped`, `not_applicable` |
| `GET` | `/api/stats` | Overall scan/action statistics, categories, wins and recent scans |
| `GET` | `/api/goals` | Goal and category catalogue |

Example:

```bash
curl -X POST http://127.0.0.1:5000/api/scans \
  -F "image=@room.jpg" \
  -F "goal=walkway" \
  -F "room_name=Living room" \
  -F "consent=true"
```

The response is `{"scan": {...}}` with the full report. The frontend consumes the same
shape, so a teammate can test the API without opening the browser.

## Configuration

Copy `.env.example` to `.env` if you want to override defaults. Never commit `.env`.

| Variable | Default | Notes |
| --- | --- | --- |
| `ROOMSENSE_SECRET_KEY` | local dev key | Set a random value for any shared deployment |
| `ROOMSENSE_DATABASE` | `instance/roomsense.sqlite3` | SQLite path |
| `ROOMSENSE_UPLOAD_FOLDER` | `instance/uploads` | Full images and thumbnails |
| `ROOMSENSE_MAX_UPLOAD_MB` | `12` | Request/image limit |
| `ROOMSENSE_IMAGE_MAX_DIM` | `1600` | Longest stored image edge |
| `ROOMSENSE_THUMBNAIL_MAX_DIM` | `560` | Longest thumbnail edge |
| `ROOMSENSE_YOLO_BACKEND` | `auto` | `auto`, `opencv` or `ultralytics` |
| `ROOMSENSE_YOLO_ONNX` | `models/yolov8n.onnx` | Default weights path |
| `ROOMSENSE_YOLO_ONNX_URL` | Hugging Face URL | Download source |
| `ROOMSENSE_YOLO_ONNX_SHA256` | pinned checksum | Integrity check |
| `ROOMSENSE_YOLO_MODEL` | `models/yolov8n.pt` | Optional Ultralytics weights |
| `ROOMSENSE_YOLO_CONFIDENCE` | `0.35` | Detection threshold |
| `ROOMSENSE_YOLO_IOU` | `0.45` | NMS threshold |
| `ROOMSENSE_YOLO_IMAGE_SIZE` | `640` | Model input size |
| `ROOMSENSE_YOLO_DEVICE` | `cpu` | `cpu` or a CUDA device for Ultralytics |
| `ROOMSENSE_YOLO_AUTO_DOWNLOAD` | `1` | Download missing weights on first use |
| `ROOMSENSE_RETENTION_DAYS` | `0` | `0` keeps scans until the user deletes them |
| `PORT` | `5000` | Development server port |
| `FLASK_DEBUG` | `0` | `1` enables Flask debug mode |

### Optional Ultralytics backend

Only needed if you want to use a `.pt` model or fine-tune your own detector:

```bash
pip install -r requirements-ultralytics.txt
python scripts/download_model.py --pt
```

```env
ROOMSENSE_YOLO_BACKEND=ultralytics
ROOMSENSE_YOLO_MODEL=models/yolov8n.pt
```

On machines where Application Control blocks PyTorch, stay on the default ONNX backend.

## Privacy & data handling

- A scan cannot be created without the consent checkbox; the consent timestamp is stored.
- Uploaded photos are **re-encoded**, which strips EXIF metadata such as GPS location and
  camera details, and normalises phone rotation.
- The app writes a normalised JPEG and a thumbnail to `instance/uploads/` and structured
  results to `instance/roomsense.sqlite3`. No scan image is sent to a cloud AI service.
- The only network request is the one-time model download from Hugging Face.
- Users can delete a single scan (database rows **and** both image files) or delete
  everything from the Privacy page.
- Retention is off by default. Setting `ROOMSENSE_RETENTION_DAYS` removes older scans at
  startup, and the UI tells the user when that is configured.
- This is a prototype without accounts. If you deploy it publicly, add authentication,
  HTTPS and a clear data policy first. Camera access in the browser also requires HTTPS
  (or `localhost`), so use a tunnel when testing the live camera from a phone.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite covers the API flow, upload validation, consent, detector warm-up, image serving,
detection corrections, recommendation state changes, statistics, history filters, deletion,
EXIF stripping, security headers and the rule engine. It uses a deterministic fake detector,
so it is fast and does not need the model.

For a real-model check:

```bash
python scripts/smoke_test.py
```

This loads the ONNX model, runs it against the demo room photo and prints the detections.
See [`docs/testing.md`](docs/testing.md) for the full manual test matrix and
[`docs/architecture.md`](docs/architecture.md) for implementation details.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `OSError: [WinError 4551] ... torch_python.dll` | PyTorch is blocked by Windows Application Control. Use the default ONNX backend and do not install `requirements-ultralytics.txt`. |
| First scan is slow | The app is downloading and verifying the 12.3 MB model. Run `python scripts/download_model.py` beforehand. |
| Model download fails | Check the connection, then download `yolov8n.onnx` manually from the URL in [`models/README.md`](models/README.md) and place it in `models/`. |
| Live camera is blocked | Use `localhost`, or serve the app through an HTTPS tunnel. The phone-camera upload button is the fallback. |
| `ModuleNotFoundError` | Activate the virtual environment and run `pip install -r requirements.txt`. |
| Port 5000 is busy | `$env:PORT=5001; python run.py` (PowerShell) or `PORT=5001 python run.py` (macOS/Linux). |
| “That photo is larger than the 12 MB limit” | Use a smaller image or raise `ROOMSENSE_MAX_UPLOAD_MB`. |
| Report says object detection wasn’t available | Check `/api/health`, confirm `models/yolov8n.onnx` exists, then retry. Image-only guidance is still produced. |

## Limitations & responsible AI

- One photo is not a floor plan. Boxes are approximate and scores are heuristic.
- Detection is limited to 32 COCO classes; unsupported objects can be added only if they
  are in that catalogue.
- Lighting and clutter readings depend on camera exposure, angle and lens.
- RoomSense is **not** a safety inspection, accessibility audit, fire-code review or
  professional design service. The report says so in the UI.
- The model can be wrong. The correction flow exists so the user, not the model, has the
  final say.
- The app stores room photos locally; treat them as personal data when demonstrating or
  deploying it.

## Built with

- [Flask](https://flask.palletsprojects.com/) + SQLite
- [OpenCV](https://opencv.org/) DNN and image metrics
- [YOLOv8n](https://github.com/ultralytics/ultralytics) exported to ONNX
- Vanilla HTML, CSS and JavaScript — no frontend build step
- Self-hosted Fraunces and Manrope fonts

## Credits

- Demo room photo: **R ARCHITECTURE** on Unsplash — [source](https://unsplash.com/photos/2gDwlIim3Uw),
  used under the [Unsplash License](https://unsplash.com/license). It is an illustrative
  concept image, not a real RoomSense scan.
- Fraunces and Manrope are licensed under the SIL Open Font License; licence files are in
  `frontend/assets/fonts/`.
- YOLOv8 is developed by Ultralytics (AGPL-3.0). The ONNX export is fetched from the
  [`webml/yolov8n`](https://huggingface.co/webml/yolov8n) repository on Hugging Face.
  Review the licence before any public deployment.
- Product brief: [iQOO Builders Cup submission blueprint](RoomSense_iQOO_Builders_Cup_Submission_Blueprint.pdf).

---

RoomSense is a competition prototype. Add a licence and a deployment review before reusing
it as a commercial product.
