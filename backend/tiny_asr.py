"""Optional TinyASR packs for the input languages offered in Settings."""

import os
from pathlib import Path
import sys

import tiny_asr_fp32
from starter_assets import download_file, verify
from turbo import Turbo


REVISION = "fd84d0d9d53869464859e521b7e783ddae89f056"
BASE = f"https://huggingface.co/TelegramMessenger/TinyASR/resolve/{REVISION}"
VAD = ("silero_vad.onnx.gz", 1936861, "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13")
ENGLISH_FULL = "TinyASR English Full"
KURDISH = "TinyASR Kurdish"
KURDISH_FULL = "TinyASR Kurdish Full"
DIALECTS = {"Kurdish (Sorani)": "ckb", "Kurdish (Kurmanji)": "kmr"}
PACKS = {
    "TinyASR English + Persian": ("en-fa.tzf.gz", 30111631, "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411"),
    "TinyASR Arabic": ("ar.tzf.gz", 31288180, "ab77dcb6a17fd2b4b0d0ecf1534f6b1147ab28dbabcd6e5a4c4340bdd5eeb4e3"),
    KURDISH: ("ku.tzf.gz", 36787158, "142e1985f19571e75761fecd7d40d27d67f6c21090e4245cdebbb28205b08ae8"),
    ENGLISH_FULL: ("en.tzf", 252129325, "c09e91f1276bdd898192562681f2fc6a1102dd5c9a6c640b97fc61f780bb767f"),
    KURDISH_FULL: ("ku.tzf", 257640167, "eb888ae1e469b8cc5b21c3872368d0bccac19bc9a25e46a1d5f5e7b9dbaaeaad"),
}
LANGUAGES = {"en": "English (US)", "fa": "Persian", "ar": "Arabic", "ku": "Kurdish"}


def download_size(choice):
    name, size, _ = PACKS[choice]
    if name in tiny_asr_fp32.SOURCES:
        size = sum(length for _, length, _ in tiny_asr_fp32.SOURCES[name][1])
    return size + VAD[1]


def languages(choice):
    if choice in (KURDISH, KURDISH_FULL):
        return ["Kurdish", *DIALECTS]
    return [LANGUAGES[key] for key in PACKS[choice][0].split(".")[0].split("-")]


def model_dir(choice):
    return Path(os.environ["LOCALAPPDATA"]) / "Local Dictation Models" / choice


def runtime_dir():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "tinyasr"
    return Path(__file__).resolve().parents[1] / "build" / "tinyasr" / "release"


def available(choice, *, check=False):
    folder = model_dir(choice)
    try:
        for name, size, digest in (PACKS[choice], VAD):
            file = folder / name
            if not file.is_file() or file.stat().st_size != size or (check and not verify(file, size, digest)):
                return False
        return True
    except OSError:
        return False


def download(choice):
    pack = PACKS[choice]
    folder = model_dir(choice)
    if not folder.is_absolute():
        raise ValueError("Expected an absolute TinyASR folder.")
    for path in (folder.parent, folder):
        path.mkdir(exist_ok=True)
        if path.is_symlink() or path.is_junction():
            raise ValueError("Unsafe TinyASR model folder.")
    for name, size, digest in (VAD, pack):
        file = folder / name
        if file.is_symlink() or file.is_junction():
            raise ValueError("Unsafe TinyASR model file.")
        if not verify(file, size, digest):
            if name in tiny_asr_fp32.SOURCES:
                tiny_asr_fp32.download(file, BASE, size, digest)
            else:
                download_file(file, f"{BASE}/models/{name}", size, digest)
    return folder


class TinyASR(Turbo):
    executable = "tinyasr-worker.exe"
    label = "TinyASR"
    start_error = "TinyASR could not start. Check the installation and model files."

    def __init__(self, choice, language=None):
        self.choice = choice
        self.dialect = DIALECTS.get(language)
        super().__init__()

    def transcribe(self, samples, language, *, warmup=False):
        if self.choice == ENGLISH_FULL:
            language = "en"
        return super().transcribe(samples, language, warmup=warmup)

    def _start(self):
        if not available(self.choice, check=True):
            raise ValueError("Download the TinyASR pack again from Models.")
        folder = model_dir(self.choice)
        self._launch(runtime_dir(), folder / PACKS[self.choice][0], folder / VAD[0], self.dialect or "auto")
