"""Private whisper.cpp pipe protocol and optional NVIDIA Turbo Q5 pack."""

import codecs
from contextlib import contextmanager, suppress
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import weakref

import numpy as np


REQUIRED_FILES = (
    "model.bin", "turbo-worker.exe", "whisper.dll", "ggml.dll", "ggml-base.dll",
    "ggml-cuda.dll", "ggml-cpu-x64.dll", "ggml-cpu-alderlake.dll",
)


def pack_dir() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "Local Dictation Models" / "Turbo Q5"


def cuda_dir() -> Path:
    override = Path(os.environ.get("LOCAL_DICTATION_CUDA_DIR", ""))
    if override.is_absolute():
        return override
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "cuda"
    return Path(__file__).resolve().parents[1] / "build" / "cuda"


def available(*, launching=False) -> bool:
    """Only recognize the separately installed pack. Never run a custom model path."""
    try:
        folder = pack_dir()
        marker = folder / "pack.json"
        if not folder.is_absolute() or marker.is_symlink() or not marker.is_file():
            return False
        if any(p.is_symlink() or p.is_junction() for p in (folder, folder.parent)):
            return False
        if not all((cuda_dir() / name).is_file()
                   for name in ("cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll")):
            return False
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        if metadata["id"] != "turbo-q5-b5907":
            return False
        if launching:
            names = set(REQUIRED_FILES) | {"pack.json", "NOTICE.txt", "LICENSE-ggml.txt",
                                           "LICENSE-whisper.cpp.txt", "LICENSE-Whisper.txt"}
            if any(p.name not in names for p in folder.iterdir()):
                return False
            verified_at = marker.stat().st_mtime_ns
        for name in REQUIRED_FILES:
            size = metadata["files"][name]["size"]
            path = folder / name
            if type(size) is not int or size <= 0 or path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                return False
            # The installer hashes the entire pack and writes its manifest last.
            if launching and (name == "turbo-worker.exe" or path.stat().st_mtime_ns > verified_at):
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != metadata["files"][name]["sha256"]:
                        return False
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _close(worker):
    try:
        if worker.poll() is None:
            worker.kill()
        worker.wait(timeout=5)
    finally:
        with suppress(BrokenPipeError):
            worker.stdin.close()
        worker.stdout.close()


class Turbo:
    """Private pipe to a process that keeps one GPU model resident between utterances."""

    label = "Turbo Q5"
    start_error = "Turbo Q5 could not start. Check the NVIDIA driver, GPU memory and Visual C++ runtime."

    def __init__(self):
        self._start()

    def _start(self):
        if not available(launching=True):
            raise ValueError("Restore the Turbo Q5 add-on and CUDA installation or select another model.")
        folder = pack_dir()
        self._launch(folder, str(cuda_dir()))

    executable = "turbo-worker.exe"

    def _launch(self, folder, *args):
        self.worker = subprocess.Popen(
            [str(folder / self.executable), *args], cwd=folder,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.close = weakref.finalize(self, _close, self.worker)
        try:
            with self._deadline(90):
                if self.worker.stdout.read(4) != b"OKAY":
                    raise RuntimeError(self.start_error)
        except Exception:
            self.close()
            raise

    def alive(self) -> bool:
        return self.worker.poll() is None

    @contextmanager
    def _deadline(self, timeout):
        timer = threading.Timer(timeout, self.worker.kill)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()

    def transcribe(self, samples: np.ndarray, language: str | None, *, warmup=False) -> str:
        audio = np.ascontiguousarray(samples, dtype="<f4").reshape(-1)
        if audio.size == 0:
            return ""
        # The app serializes recordings and model switches. Each response has a
        # length prefix so that empty speech and a crashed worker are distinct.
        try:
            if not self.alive():
                # It exited between pressing Record and Stop. Keep the captured audio.
                if warmup:
                    raise ValueError(f"{self.label} failed during initialization")
                self.close()
                self._start()
            with self._deadline(15 if warmup else max(60, 2 * audio.size / 16000)):
                self.worker.stdin.write(struct.pack("<I8s", audio.size, (language or "auto").encode("ascii")))
                self.worker.stdin.write(memoryview(audio).cast("B"))
                self.worker.stdin.flush()
                length, = struct.unpack("<I", self.worker.stdout.read(4))
                if length > 16 * 1024**2:
                    raise ValueError("Invalid transcript size")
                data = self.worker.stdout.read(length)
            if len(data) != length:
                raise ValueError("Incomplete transcript")
            # A segment hitting Whisper's token limit can end partway through a code point.
            decode = codecs.getincrementaldecoder("utf-8")
            parts = (decode(errors="replace").decode(line).strip() for line in data.splitlines())
            return " ".join(filter(None, parts))
        except (OSError, ValueError, struct.error) as exc:
            self.close()
            raise RuntimeError(f"{self.label} stopped. Retry resources or select another model.") from exc
