"""Pinned GGML weights for the app's local AMD Vulkan worker."""

import os
from pathlib import Path
import stat
import sys

from starter_assets import download_file, verify
from turbo import Turbo, pack_dir


REPO = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
MODELS = {
    "Ultra Fast English": ("ggml-tiny.en.bin", 77704715,
                           "921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f"),
    "Compact Multilingual": ("ggml-base.bin", 147951465,
                             "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"),
    "Fast": ("ggml-small.bin", 487601967,
             "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"),
    "Medium Quality": ("ggml-medium.bin", 1533763059,
                       "6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208"),
    "Balanced": ("ggml-large-v3-turbo.bin", 1624555275,
                 "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69"),
    "High Accuracy": ("ggml-large-v3.bin", 3095033483,
                      "64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2"),
    "Turbo Q5": ("ggml-large-v3-turbo-q5_0.bin", 574041195,
                 "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
}


def runtime_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "vulkan"
    return Path(__file__).resolve().parents[1] / "build" / "vulkan"


def _regular(path: Path, *, directory=False) -> bool:
    try:
        info = path.lstat()
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        return expected(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    except OSError:
        return False


def runtime_available() -> bool:
    loader = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vulkan-1.dll"
    return (loader.is_file() and _regular(runtime_dir(), directory=True)
            and _regular(runtime_dir() / "turbo-worker.exe"))


def model_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "Local Dictation Models" / "Vulkan"


def model_path(choice: str) -> Path:
    path = model_dir() / MODELS[choice][0]
    if choice == "Turbo Q5" and not path.exists():
        # The separate CUDA add-on contains the identical pinned weights.
        legacy = pack_dir() / "model.bin"
        if _regular(legacy) and legacy.stat().st_size == MODELS[choice][1]:
            return legacy
    return path


def available(choice: str) -> bool:
    try:
        path = model_path(choice)
        return (path.is_absolute() and _regular(path.parent.parent, directory=True)
                and _regular(path.parent, directory=True) and _regular(path)
                and path.stat().st_size == MODELS[choice][1])
    except (KeyError, OSError):
        return False


def download(choice: str) -> Path:
    """Fetch one explicitly selected data file. Never download executable code."""
    name, size, sha256 = MODELS[choice]
    existing = model_path(choice)
    if available(choice) and verify(existing, size, sha256):
        return existing
    folder = model_dir()
    for item in (folder.parent, folder):
        if not item.is_absolute():
            raise ValueError("Expected an absolute AMD model folder.")
        item.mkdir(exist_ok=True)
        if not _regular(item, directory=True):
            raise ValueError("Unsafe AMD model folder.")
    target = folder / name
    if target.is_symlink() or (target.exists() and not _regular(target)):
        raise ValueError("Unsafe AMD model file.")
    download_file(target, REPO + name, size, sha256)
    return target


class Vulkan(Turbo):
    label = "AMD Whisper"
    start_error = "AMD Whisper could not start. Check the AMD Vulkan driver and available GPU memory."

    def __init__(self, choice: str, *, allow_other_gpu=False):
        self.choice = choice
        self.test_args = ["--test-vulkan"] if allow_other_gpu else []
        super().__init__()

    def _start(self):
        if not runtime_available():
            raise ValueError("AMD Whisper requires the Vulkan worker and an up-to-date AMD graphics driver.")
        if not available(self.choice):
            raise ValueError("Download this model for AMD in Models before selecting it.")
        path = model_path(self.choice)
        if not verify(path, *MODELS[self.choice][1:]):
            raise ValueError("AMD model verification failed. Download the model again.")
        self._launch(runtime_dir(), str(path), *self.test_args)
