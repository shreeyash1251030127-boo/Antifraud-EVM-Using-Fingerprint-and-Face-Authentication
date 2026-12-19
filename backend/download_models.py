"""Download the two OpenCV Zoo face models into data/models (needs internet once)."""
import sys
import urllib.request
from pathlib import Path

DEST = Path(__file__).resolve().parent.parent / "data" / "models"
BASE = "https://github.com/opencv/opencv_zoo/raw/main/models/"
FILES = {
    "face_detection_yunet_2023mar.onnx": BASE + "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": BASE + "face_recognition_sface/face_recognition_sface_2021dec.onnx",
}


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    failed = False
    for name, url in FILES.items():
        target = DEST / name
        if target.exists() and target.stat().st_size > 10_000:
            print(f"[ok] {name} already downloaded")
            continue
        print(f"[..] downloading {name}")
        try:
            urllib.request.urlretrieve(url, target)
            print(f"[ok] saved {target} ({target.stat().st_size // 1024} KB)")
        except Exception as exc:
            failed = True
            target.unlink(missing_ok=True)
            print(f"[!!] failed: {exc}\n     Download manually from:\n     {url}\n     and save it as {target}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
