"""Install pinned Chinese-CLIP ONNX weights. The running application stays offline."""
from pathlib import Path
from hashlib import sha256, sha1
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
import time
import requests

ROOT = Path(os.environ.get("SHOTBENCH_MODELS") or Path(__file__).resolve().parent / "models") / "chinese-clip"
REVISION = "f26904860903e70e050b8f48255e5f48401816e9"
FILES = {
    "onnx/model_quantized.onnx": (190842404, "a2c2849329eafb24100acec5a9421a39f8cb445296444c5c98855b69e5e7a751"),
    "tokenizer.json": (439124, "15df791881f91e7963c9e0d704de2f2037baa002"),
    "preprocessor_config.json": (546, "cdc557cad20f138ea0becfa9b147722836aabbad"),
}

def digest(path, size, oid):
    hasher = sha256() if len(oid) == 64 else sha1(f"blob {size}\0".encode())
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()

def install():
    ROOT.mkdir(parents=True, exist_ok=True)
    for filename, (size, oid) in FILES.items():
        dest = ROOT / Path(filename).name
        if dest.exists() and dest.stat().st_size == size and digest(dest, size, oid) == oid:
            continue
        url = f"https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/{REVISION}/{filename}"
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as f:
            tmp = Path(f.name)
        try:
            if size > 32 * 1024**2:
                chunk = 4 * 1024**2
                with tmp.open("wb") as f:
                    f.truncate(size)
                def fetch(start):
                    end = min(start + chunk, size) - 1
                    for attempt in range(3):
                        try:
                            with requests.get(url, params={"part":start,"download":"true"}, headers={"Range":f"bytes={start}-{end}"}, timeout=(12,35), stream=True) as r:
                                r.raise_for_status()
                                if r.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                                    raise ValueError("Server did not confirm requested byte range")
                                with tmp.open("r+b") as dest_file:
                                    dest_file.seek(start)
                                    for block in r.iter_content(256 * 1024):
                                        dest_file.write(block)
                                    if dest_file.tell() != end + 1:
                                        raise ValueError("Incomplete model download")
                            return
                        except (requests.RequestException, ValueError):
                            if attempt == 2:
                                raise
                            time.sleep(1 + attempt)
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for _ in pool.map(fetch, range(0, size, chunk)):
                        pass
            else:
                for attempt in range(3):
                    try:
                        with requests.get(url.replace("/resolve/", "/raw/"), timeout=(12, 30)) as r:
                            r.raise_for_status()
                            tmp.write_bytes(r.content)
                        break
                    except requests.RequestException:
                        if attempt == 2:raise
                        time.sleep(1+attempt)
            if tmp.stat().st_size != size or digest(tmp, size, oid) != oid:
                raise ValueError(f"Model integrity check failed: {filename}")
            os.replace(tmp, dest)
            print(f"Verified {dest.name} ({size:,} bytes)", flush=True)
        finally:
            tmp.unlink(missing_ok=True)

if __name__ == "__main__":
    install()
