"""Build the optional Windows Turbo Q5 pack from a pinned, offline source cache."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
REVISION = "5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec"
RAW = f"https://raw.githubusercontent.com/ggml-org/whisper.cpp/{REVISION}/"
ARCHIVE = "whisper-b5907.zip"
SOURCES = {
    ARCHIVE: (
        "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-win-cuda-12.4.0-x64.zip",
        735571214, "34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039"),
    "model.bin": (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
        "ggml-large-v3-turbo-q5_0.bin",
        574041195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
    "LICENSE-whisper.cpp.txt": (
        RAW + "LICENSE", 1078, "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"),
    "LICENSE-ggml.txt": (
        "https://raw.githubusercontent.com/ggml-org/ggml/4b326040f9303c302abf1ab9703261be2286b167/LICENSE",
        1078, "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"),
    "LICENSE-Whisper.txt": (
        "https://raw.githubusercontent.com/openai/whisper/86098128c0b4f24f0e2aa2994de830614b474227/LICENSE",
        1063, "b5d65a59060e68c4ff940e1eddfa6f94b2d68fdf58ed7f4dd57721c997e35e9d"),
}
HEADERS = {
    "whisper.h": (RAW + "include/whisper.h", 37439,
                  "a7d19f7feb5be52426628ff07e0602de28a30dc4312d0d0603e1e536753f76dd"),
    "ggml.h": (RAW + "ggml/include/ggml.h", 109072,
               "bdb0e75be8eeb1fc14a742015025505f5810d8200cbb40bda7e981101413440b"),
    "ggml-backend.h": (RAW + "ggml/include/ggml-backend.h", 29047,
                       "34464da4b46314c710cd634626578c6f2a6811431d41eddaf5e8aa77082fea2a"),
    "ggml-cpu.h": (RAW + "ggml/include/ggml-cpu.h", 7753,
                   "316279e004cdeb8e6ef78599acb602bf79a8abdf897fed9fd1914808c1518c6e"),
    "ggml-alloc.h": (RAW + "ggml/include/ggml-alloc.h", 3689,
                     "d114067f9099c4a0e2bbc0625c676d4894d9cf0ea27168ee072c7de0e71bb51d"),
}
LIBRARIES = {
    "whisper.dll": (1313792, "c7d9775804955884e1a12bb2cdefb92d66150e5ddd15fee9d665737cc380c842"),
    "ggml.dll": (60416, "2f78d9b76139cec82e8b6e039e5e79167bd3f51382fd69032969b8b0d701fffe"),
    "ggml-base.dll": (698880, "b54a7ed111effca72ed1b9b06b826a246441539f05c54077c2358d32201ac25c"),
    "ggml-cuda.dll": (681573376, "8d3577a656c3cee098d59f607feb979f88b92512a7c07d58c928db40a92fcdff"),
    "ggml-cpu-x64.dll": (844288, "62e8f400b01dcaba5a4ec263dff7d225a290d2b6c487fbb8f180c8788bd409b8"),
    "ggml-cpu-alderlake.dll": (983552, "fcbab62541129821c4012312f82928e6545d61444d6edd674bc75384a02a2432"),
}
ATTRIBUTION = {
    "whisper.cpp and ggml": "Copyright (c) 2023-2026 The ggml authors. MIT.",
    "Whisper large-v3-turbo": "Copyright (c) 2022 OpenAI. MIT. https://huggingface.co/openai/whisper-large-v3-turbo",
    "GGML Q5_0 conversion": "Georgi Gerganov. https://huggingface.co/ggerganov/whisper.cpp",
}


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise ValueError("Turbo downloads require HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_path(path, directory=False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Unsafe staging path: {path.name}")


def check_folder(folder, allowed):
    folder.mkdir(exist_ok=True)
    check_path(folder, directory=True)
    for path in folder.iterdir():
        if path.name not in allowed:
            raise ValueError(f"Unexpected file in {folder.name}: {path.name}")
        check_path(path)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download_file(target, url, size, sha256):
    if not url.startswith("https://"):
        raise ValueError("Turbo downloads require HTTPS")
    with build_opener(SecureRedirect).open(url, timeout=120) as response, target.open("xb") as out:
        while block := response.read(1024 * 1024):
            if out.tell() + len(block) > size:
                raise ValueError(f"Oversized download: {target.name}")
            out.write(block)
    if target.stat().st_size != size or digest(target) != sha256:
        raise ValueError(f"Invalid download: {target.name}")


def build_worker(include, folder):
    subprocess.run([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", ROOT / "scripts/build-turbo-worker.ps1", "-IncludeDir", include, "-OutputDir", folder,
    ], check=True)


def install_pack(source, parent, files):
    parent.mkdir(exist_ok=True)
    check_path(parent, directory=True)
    target = parent / "Turbo Q5"
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Will not overwrite the existing add-on: {target}")
    with TemporaryDirectory(dir=parent) as scratch:
        folder = Path(scratch) / "pack"
        folder.mkdir()
        for name in [*files, "pack.json"]:
            item = folder / name
            shutil.copyfile(source / name, item)
            check_path(item)
            if name in files:
                if item.stat().st_size != files[name]["size"] or digest(item) != files[name]["sha256"]:
                    raise ValueError(f"Invalid installed file: {name}")
            elif digest(item) != digest(source / name):
                raise ValueError("Invalid installed manifest")
        check_folder(folder, files.keys() | {"pack.json"})
        folder.rename(target)
    return target


def stage(build, download=False, install=False):
    build.mkdir(exist_ok=True)
    check_path(build, directory=True)
    cache, headers, target = (build / name for name in ("turbo-cache", "turbo-headers", "turbo-q5"))
    inputs = SOURCES | HEADERS
    payload = SOURCES.keys() - {ARCHIVE}
    allowed = payload | LIBRARIES.keys() | {"turbo-worker.exe", "NOTICE.txt", "pack.json"}
    check_folder(cache, inputs)
    check_folder(headers, HEADERS)
    check_folder(target, allowed)

    with TemporaryDirectory(dir=build) as scratch:
        work = Path(scratch)
        for name, (url, size, sha256) in inputs.items():
            path = cache / name
            if path.is_file() and path.stat().st_size == size and digest(path) == sha256:
                continue
            if not download:
                raise ValueError(f"Missing or damaged {name}. Run scripts/prepare-turbo.py --download.")
            download_file(work / name, url, size, sha256)
            (work / name).replace(path)

        # Compile and verify everything in private directories before replacing any staged files.
        include, pack = work / "include", work / "pack"
        include.mkdir()
        pack.mkdir()
        for name, (_, size, sha256) in HEADERS.items():
            shutil.copyfile(cache / name, include / name)
            if (include / name).stat().st_size != size or digest(include / name) != sha256:
                raise ValueError(f"Invalid header: {name}")
        build_worker(include, pack)
        check_folder(pack, {"turbo-worker.exe"})
        if not (pack / "turbo-worker.exe").stat().st_size:
            raise ValueError("Empty Turbo worker")
        for name in payload:
            shutil.copyfile(cache / name, pack / name)
        with ZipFile(cache / ARCHIVE) as archive:
            for name, (size, _) in LIBRARIES.items():
                # Only use fixed basenames as output paths. Never extract arbitrary archive entries.
                member = "Release/" + name
                if archive.namelist().count(member) != 1:
                    raise ValueError(f"Missing or duplicate archive member: {name}")
                entry = archive.getinfo(member)
                if (entry.file_size != size or stat.S_ISLNK(entry.external_attr >> 16)
                        or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    raise ValueError(f"Invalid archive member: {name}")
                with archive.open(entry) as src, (pack / name).open("xb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)

        notice = "\n".join(f"{k} — {v}" for k, v in ATTRIBUTION.items())
        notice += "\nSee the three accompanying MIT license files and pack.json for the pinned sources.\n"
        notice += "Requires the NVIDIA driver, Local Dictation CUDA libraries and Microsoft Visual C++ x64 runtime.\n"
        (pack / "NOTICE.txt").write_text(notice, encoding="utf-8", newline="\n")
        files = {}
        for name in sorted(allowed - {"pack.json"}):
            path = pack / name
            size, sha256 = path.stat().st_size, digest(path)
            expected = SOURCES[name][1:] if name in payload else LIBRARIES.get(name)
            if expected and expected != (size, sha256):
                raise ValueError(f"Invalid pack file: {name}")
            files[name] = {"size": size, "sha256": sha256}
        marker = {
            "id": "turbo-q5-b5907",
            "sources": {k: {"url": u, "size": s, "sha256": h} for k, (u, s, h) in inputs.items()},
            "attribution": ATTRIBUTION, "files": files,
        }
        (pack / "pack.json").write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8", newline="\n")
        for source, destination in ((include, headers), (pack, target)):
            for path in sorted(source.iterdir(), key=lambda p: p.name == "pack.json"):
                path.replace(destination / path.name)
        if install:
            home = Path(os.environ["LOCALAPPDATA"])
            if not home.is_absolute():
                raise ValueError("Expected an absolute LOCALAPPDATA folder")
            install_pack(target, home / "Local Dictation Models", files)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing or damaged pinned inputs via HTTPS")
    parser.add_argument("--install", action="store_true", help="Install a new verified pack for the current user")
    args = parser.parse_args()
    print("Verified optional Turbo Q5 pack in", stage(ROOT / "build", args.download, args.install))
    if args.install:
        print("Installed Turbo Q5. Open Settings to select it.")
