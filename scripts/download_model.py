"""Download the YOLO weights RoomSense uses.

The default model is YOLOv8n exported to ONNX. It runs with OpenCV DNN, so it
does not need PyTorch. The app can also download it automatically on the first
scan; this script is for pre-seeding the file (for example before a demo).

Usage
-----
    python scripts/download_model.py            # ONNX (recommended)
    python scripts/download_model.py --force    # re-download ONNX
    python scripts/download_model.py --pt       # optional Ultralytics .pt

The ONNX file is checked against the SHA-256 in ``backend/config.py`` after
download. A failed check deletes the partial file and exits with an error.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import Config  # noqa: E402

USER_AGENT = "RoomSense/1.0 (iQOO Builders Cup prototype)"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / 1024:.0f} KB"


def download(url: str, destination: Path, *, expected_sha256: str = "") -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    print(f"Downloading {destination.name} …")
    print(f"  from {url}")
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            total = int(response.headers.get("Content-Length") or 0)
            downloaded = 0
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        percent = downloaded / total * 100
                        print(
                            f"\r  {percent:5.1f}%  {human_size(downloaded)} / {human_size(total)}",
                            end="",
                            flush=True,
                        )
            if total:
                print()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        temporary.unlink(missing_ok=True)
        raise SystemExit(
            "Download failed. Check your internet connection, or copy a compatible "
            f"model to {destination} manually.\nDetails: {exc}"
        ) from exc

    if temporary.stat().st_size < 1_000_000:
        temporary.unlink(missing_ok=True)
        raise SystemExit("The downloaded file looks incomplete. Please try again.")

    if expected_sha256:
        print("Verifying SHA-256 …")
        actual = sha256(temporary)
        if actual.lower() != expected_sha256.lower():
            temporary.unlink(missing_ok=True)
            raise SystemExit(
                "Integrity check failed. The downloaded file does not match the "
                "expected checksum. Delete it and download again from a trusted source."
            )
        print("  checksum OK")

    temporary.replace(destination)
    print(f"Saved {destination} ({human_size(destination.stat().st_size)}).")
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description="Download RoomSense YOLO weights.")
    parser.add_argument(
        "--pt",
        action="store_true",
        help="download the optional Ultralytics PyTorch model instead of ONNX",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-download even if the destination file already exists",
    )
    args = parser.parse_args()

    if args.pt:
        destination = Path(Config.YOLO_MODEL_PATH)
        url = Config.YOLO_WEIGHTS_URL
        expected = ""
    else:
        destination = Path(Config.YOLO_ONNX_PATH)
        url = Config.YOLO_ONNX_URL
        expected = Config.YOLO_ONNX_SHA256

    if destination.exists() and not args.force:
        size = destination.stat().st_size
        print(f"{destination} already exists ({human_size(size)}).")
        if expected and sha256(destination).lower() != expected.lower():
            print(
                "Warning: the existing file does not match the configured checksum. "
                "Run with --force to replace it."
            )
        else:
            print("Use --force to download it again.")
        return 0

    download(url, destination, expected_sha256=expected)
    if not args.pt:
        print("\nDone. The OpenCV DNN backend will pick this file up automatically.")
    else:
        print(
            "\nDone. Set ROOMSENSE_YOLO_BACKEND=ultralytics and install "
            "requirements-ultralytics.txt to use the .pt model."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
