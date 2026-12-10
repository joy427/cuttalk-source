"""Download the OpenCV Zoo YuNet model used for face tracking."""

from hashlib import sha256
from pathlib import Path

import requests


DIRECTORY = Path(__file__).resolve().parent / "models" / "face-yunet"
MODEL = "face_detection_yunet_2023mar.onnx"
REVISION = "f12e12798e8314f7c074a6656816c048dcc95b7a"
DIGEST = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SOURCE = f"opencv/opencv_zoo/{REVISION}/models/face_detection_yunet/"


def get(url):
    response = requests.get(url, timeout=(10, 30))
    response.raise_for_status()
    return response.content


def main():
    model = DIRECTORY / MODEL
    if model.is_file() and sha256(model.read_bytes()).hexdigest() == DIGEST:
        return
    data = get(f"https://media.githubusercontent.com/media/{SOURCE}{MODEL}")
    if sha256(data).hexdigest() != DIGEST:
        raise RuntimeError("YuNet model checksum failed.")
    notice = get(f"https://raw.githubusercontent.com/{SOURCE}LICENSE")
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    (DIRECTORY / "LICENSE").write_bytes(notice)
    temporary = model.with_suffix(".pending")
    temporary.write_bytes(data)
    temporary.replace(model)
    print(f"YuNet verified: {model}")


if __name__ == "__main__":
    main()
