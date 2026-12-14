"""Pinned Starter English downloads shared by the installer and the model manager."""

import hashlib
import json
from pathlib import Path
from shutil import copyfile
from tempfile import NamedTemporaryFile
from urllib.request import HTTPRedirectHandler, build_opener


MODEL = "onnx-community/moonshine-tiny-ONNX"
REVISION = "a6da1241cd305dcd64eab1edbd615f2bb9aabb95"
BASE = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/"
ASSETS = {
    "config.json": (BASE + "config.json", 921,
                    "558e1e02069137c796ace1e50c48d8fe451f04a295929138e6bea885517f0edb"),
    "tokenizer.json": (BASE + "tokenizer.json", 3761754,
                       "7b913404bdd039af4756783218af4440bc07fb7d6d8258d677e34f95b3ec416f"),
    "encoder.onnx": (BASE + "onnx/encoder_model_quantized.onnx", 7937661,
                     "c6fc4b7bc5af75c0591fd157a1f3829b533d18e9769a888fd95a62e470dd4f4a"),
    "decoder.onnx": (BASE + "onnx/decoder_model_merged_quantized.onnx", 20243286,
                     "eed87831c3a6103534aae7d47a5d485025c659a1323901513961c39fe8a1a367"),
    "LICENSE-Moonshine.txt": (
        "https://raw.githubusercontent.com/moonshine-ai/moonshine/d8d8fa29d05ca67441a7719e70099f9f48917a93/LICENSE",
        14180, "fa7d1174dd8af6a7cd280be20b80d10095ed4c19b5b20b61a7715c3ad790dc5f"),
    "LICENSE-Silero.txt": (
        "https://raw.githubusercontent.com/snakers4/silero-vad/446da2ad95fc90d67a3b12e12ea3f5410b9b3ec4/LICENSE",
        1075, "2e63e9a38b6e8fc0c7bc37ce174caca1862870856c6daf5697cfb785e925520b"),
}


def verify(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == digest


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise ValueError("Model downloads require HTTPS.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_file(target, url, size, digest):
    with NamedTemporaryFile(dir=target.parent, prefix=target.name + ".", suffix=".incomplete", delete=False) as temp:
        part = Path(temp.name)
    try:
        with build_opener(SecureRedirect).open(url, timeout=90) as response, part.open("wb") as out:
            if not response.geturl().startswith("https://"):
                raise ValueError("Unexpected model download redirect")
            while chunk := response.read(1024 * 1024):
                if out.tell() + len(chunk) > size:
                    raise ValueError(f"Oversized model asset: {target.name}")
                out.write(chunk)
        if not verify(part, size, digest):
            raise ValueError(f"Model asset failed verification: {target.name}")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def stage(folder, download=False, cache=None):
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("The model staging folder must be a regular directory")
    for path in folder.iterdir():
        partial = any(path.match(name + ".*.incomplete") for name in ASSETS)
        if path.is_symlink() or not path.is_file() or (not partial and path.name not in (*ASSETS, "starter.json")):
            raise ValueError(f"Unexpected item in model staging folder: {path.name}")
    files = {}
    for name, (url, size, digest) in ASSETS.items():
        target = folder / name
        if not verify(target, size, digest):
            if cache:
                copyfile(cache / name, target)
                if not verify(target, size, digest):
                    raise ValueError(f"Invalid staged asset: {name}")
            elif download:
                download_file(target, url, size, digest)
            else:
                raise ValueError(f"Missing or damaged {name}. Run scripts/prepare-starter.py --download.")
        files[name] = {"url": url, "size": size, "sha256": digest}
    marker = {
        "id": MODEL, "revision": REVISION, "language": "en", "engine": "onnxruntime",
        "license": "MIT (English Tiny, section 1 of LICENSE-Moonshine.txt)",
        "source": "https://huggingface.co/moonshine-ai/moonshine-tiny",
        "files": files,
    }
    (folder / "starter.json").write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8", newline="\n")
