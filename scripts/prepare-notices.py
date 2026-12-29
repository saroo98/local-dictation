"""Collect dependency notices from the locked packages, without copying local paths."""

import argparse
import hashlib
import zipfile
from importlib import metadata
import json
import os
from pathlib import Path
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
NOTICES = ("license", "licence", "copying", "notice", "thirdpartynotices")


def worker_source(output):
    root = ROOT / "scripts/tinyasr"
    cache = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/cache"
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("Cargo.toml", "Cargo.lock", "src/main.rs"):
            archive.write(root / name, name)
        for package in tomllib.loads((root / "Cargo.lock").read_text())["package"]:
            if "checksum" in package:
                name = f"{package['name']}-{package['version']}.crate"
                crate = next(cache.glob("index.crates.io-*/" + name))
                if hashlib.sha256(crate.read_bytes()).hexdigest() != package["checksum"]:
                    raise RuntimeError(f"Unexpected source for {name}")
                archive.write(crate, "crates/" + name)


def collect(cuda):
    texts = {}

    def add(label, path):
        body = path.read_text(encoding="utf-8-sig", errors="replace").strip()
        if body:
            texts.setdefault(body, set()).add(label)

    def folder(label, directory):
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.name.lower().startswith(NOTICES):
                add(label, path)

    add("Python", Path(sys.base_prefix) / "LICENSE.txt")
    folder("ONNX Runtime DirectML", ROOT / "build/directml/onnxruntime")
    for name in ["CTranslate2", "tqdm", "Apache-2.0"]:
        label = "Tokenizers and FlatBuffers" if name == "Apache-2.0" else name
        add(label, ROOT / "scripts/licenses" / (name + ".txt"))
    locks = ["requirements-lock.txt"]
    if cuda:
        locks.append("requirements-cuda-lock.txt")
    for lock in locks:
        for entry in (ROOT / "backend" / lock).read_text().splitlines():
            package = metadata.distribution(entry.split("==")[0])
            for file in package.files or []:
                if file.name.lower().startswith(NOTICES) and file.suffix.lower() not in (".py", ".pyc"):
                    add(package.name, file.locate())

    desktop = ROOT / "desktop"
    packages = json.loads((desktop / "package-lock.json").read_bytes())["packages"]
    for name, info in packages.items():
        if name and not info.get("dev") and (desktop / name).is_dir():
            folder(name.split("node_modules/")[-1], desktop / name)

    registry = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/src"
    crates = tomllib.loads((desktop / "src-tauri/Cargo.lock").read_text(encoding="utf-8"))["package"]
    crates += tomllib.loads((ROOT / "scripts/tinyasr/Cargo.lock").read_text(encoding="utf-8"))["package"]
    for index in registry.glob("index.crates.io-*"):
        for crate in crates:
            directory = index / (crate["name"] + "-" + crate["version"])
            if directory.is_dir():
                folder(crate["name"], directory)
    texts.setdefault("TinyASR worker (GPL-3.0-or-later). See tinyasr/source.zip. Build with cargo build --release --locked.\nhttps://github.com/saroo98/local-dictation/tree/master/scripts/tinyasr\nhttps://github.com/dkaraush/tinyasr", set()).add("TinyASR worker")
    return "\n\n".join(" + ".join(sorted(names)) + "\n\n" + text for text, names in texts.items())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuda", action="store_true")
    args = parser.parse_args()
    contents = collect(args.cuda)
    for name in ["CTranslate2", "onnxruntime", "tinyasr", "react", "@fontsource-variable/geist"]:
        if name not in contents:
            raise RuntimeError(f"Missing dependency notice for {name}")
    if ("nvidia-cublas-cu12" in contents) != args.cuda:
        raise RuntimeError("Unexpected CUDA notice selection")
    output = ROOT / "desktop/src-tauri/binaries/_internal/THIRD-PARTY-NOTICES.txt"
    worker_source(output.parent / "tinyasr/source.zip")
    output.write_text(contents + "\n", encoding="utf-8", newline="\n")
