# Model weights

RoomSense ships no model weights inside git. The default detector downloads
**YOLOv8n in ONNX format** on first use and runs it with OpenCV DNN. This avoids
PyTorch and works well on a student laptop or a small demo server.

| Item | Value |
| --- | --- |
| Default file | `models/yolov8n.onnx` |
| Format | ONNX, YOLOv8 detection head |
| Input | 1 × 3 × 640 × 640, RGB, scaled to 0–1 |
| Output | `(1, 84, 8400)` — 4 box values + 80 COCO class scores |
| Size | about 12.3 MB |
| SHA-256 | `190ba5f1e61411a001683e349d6b2cdb0804c0dc67a5e34cd8ff6fd00ee54b4d` |
| Source | <https://huggingface.co/webml/yolov8n/resolve/main/onnx/yolov8n.onnx> |

The exact URL and checksum live in `backend/config.py`. Override them with
`ROOMSENSE_YOLO_ONNX_URL` and `ROOMSENSE_YOLO_ONNX_SHA256` if you host your own
copy.

## Download it yourself

```bash
python scripts/download_model.py          # ONNX, verifies the checksum
python scripts/download_model.py --force  # replace an existing file
```

Or simply start RoomSense and run a scan. The app downloads the model on first
use. A slow first scan is usually the download and initial load.

## Why ONNX + OpenCV by default?

- No PyTorch install, no multi-gigabyte dependency tree.
- Loads quickly and runs on CPU.
- Works on Windows machines where Application Control blocks PyTorch DLLs.
- The same detection code can still use Ultralytics if the team wants to
  fine-tune a room-specific model.

## Optional Ultralytics backend

If PyTorch is available, you can use an Ultralytics `.pt` model:

```bash
pip install -r requirements-ultralytics.txt
python scripts/download_model.py --pt
```

Then set:

```env
ROOMSENSE_YOLO_BACKEND=ultralytics
# ROOMSENSE_YOLO_MODEL=models/yolov8n.pt
```

To fine-tune on room photos, export your best weights to ONNX with the same
output layout and point `ROOMSENSE_YOLO_ONNX` at the file. Keep `imgsz=640` and
the standard YOLOv8 detection head. The backend expects `(1, 4 + classes, N)`
or `(1, N, 4 + classes)`; the current loader transposes when needed.

## Supported COCO classes

The app filters the 80 COCO classes to a curated room set (32 classes):
bed, chair, sofa/couch, bench, table, TV, laptop, book, keyboard, mouse, phone,
cup, bottle, bowl, fridge, microwave, oven, toaster, sink, toilet, backpack,
handbag, suitcase, plant, vase, clock, soft toy, remote, umbrella, scissors,
toothbrush and hair dryer. **People are intentionally excluded** from results.

COCO does not include lamps, wardrobes, curtains, clothes or wall art. The UI
lets the user add a missed supported object and re-runs the recommendations.

## Licensing and attribution

- YOLOv8 is developed by Ultralytics. The Ultralytics repository and the
  optional Python package are AGPL-3.0 licensed. If you deploy a modified
  version of this app publicly, review that licence with your team.
- The ONNX conversion is downloaded from the `webml/yolov8n` repository on
  Hugging Face. The model card and repository describe its provenance.
- The model is used here for a non-commercial competition prototype. Do not
  present its output as a safety inspection or a precise room measurement.

Place additional `.onnx` or `.pt` files in this folder. They are git-ignored;
commit only documentation and download scripts.
