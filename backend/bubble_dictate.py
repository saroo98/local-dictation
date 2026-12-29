from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import queue
import re
import site
import socket
import subprocess
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence

# ---------------------------------------------------------------------
# NVIDIA CUDA DLL discovery
# ---------------------------------------------------------------------
# These paths are needed when CUDA/cuDNN/cuBLAS are installed through pip:
#   nvidia-cublas-cu12
#   nvidia-cudnn-cu12
#   nvidia-cuda-runtime-cu12
#   nvidia-cuda-nvrtc-cu12
#
# This must run before faster_whisper / ctranslate2 tries to load CUDA.
# ---------------------------------------------------------------------

_nvidia_dll_handles = []


def add_nvidia_dll_dirs() -> None:
    candidate_subdirs = [
        r"nvidia\cublas\bin",
        r"nvidia\cublas\lib",
        r"nvidia\cudnn\bin",
        r"nvidia\cudnn\lib",
        r"nvidia\cuda_runtime\bin",
        r"nvidia\cuda_runtime\lib",
        r"nvidia\cuda_nvrtc\bin",
        r"nvidia\cuda_nvrtc\lib",
    ]

    directories = [Path(site_dir) / subdir for site_dir in site.getsitepackages() for subdir in candidate_subdirs]
    if getattr(sys, 'frozen', False):
        directories.extend([Path(sys.executable).parent / 'cuda', Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent)) / 'cuda'])
    if os.environ.get('LOCAL_DICTATION_CUDA_DIR'):
        directories.append(Path(os.environ['LOCAL_DICTATION_CUDA_DIR']))
    for dll_dir in directories:
        if dll_dir.is_dir():
            try:
                _nvidia_dll_handles.append(os.add_dll_directory(str(dll_dir)))
            except (AttributeError, OSError):
                pass
            os.environ['PATH'] = str(dll_dir) + os.pathsep + os.environ.get('PATH', '')


add_nvidia_dll_dirs()


def cpu_cache_mb() -> int:
    """Allow a full Whisper encoder workspace only on Windows hosts with RAM to spare."""
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD), ("load_percent", wintypes.DWORD),
            ("total_physical", ctypes.c_uint64), ("available_physical", ctypes.c_uint64),
            ("total_pagefile", ctypes.c_uint64), ("available_pagefile", ctypes.c_uint64),
            ("total_virtual", ctypes.c_uint64), ("available_virtual", ctypes.c_uint64),
            ("available_extended", ctypes.c_uint64),
        ]

    status = MemoryStatus(ctypes.sizeof(MemoryStatus))
    try:
        if (ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
                and status.available_physical >= 8 * 1024**3 and status.load_percent < 70):
            return 512
    except (AttributeError, OSError):
        pass
    return 64


# Bound worker spin after inference and reuse short-lived CPU buffers.
os.environ.setdefault("KMP_BLOCKTIME", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("CT2_CPU_ALLOCATOR_CACHE_MB", str(cpu_cache_mb()))


import config
from control_bridge import ControlCommandRouter
import icons
import settings
import persistence
import model_removal
from mic_levels import MicLevels
import whisper_vulkan
import tiny_asr
from starter import StarterEnglish, graphics_vendors
from turbo import Turbo
import numpy as np
import pyautogui
import pyperclip
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk

from pynput import keyboard, mouse

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

# comtypes initializes the importing thread. Keep worker apartments independent.
try:
    import comtypes
except (ImportError, OSError):
    comtypes = None

try:
    import pystray
except Exception as exc:  # pragma: no cover - depends on local environment
    pystray = None
    PYSTRAY_IMPORT_ERROR = exc
else:
    PYSTRAY_IMPORT_ERROR = None


# Console may be cp1252 on Windows; render UTF-8 glyphs without crashing.
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        try:
            _reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------

@dataclass
class PasteTarget:
    session_id: int
    click_point: Optional[tuple[int, int]] = None
    ready_at: float = 0.0
    identity: Optional[tuple[int, tuple[int, ...]]] = None
    explicit: bool = False


recording = False
# A paused upgrade can relaunch without opening the microphone, even briefly.
# This is a launch option, not a change to the user's saved preferences.
dictation_paused = os.environ.pop("LOCAL_DICTATION_START_PAUSED", "") == "1"
transcribing = False
no_speech = False
speech_unrecognized = False
waiting_for_target_click = False
paste_after_transcription: Optional[PasteTarget] = None
pending_clipboard_sequence: Optional[int] = None
pending_clipboard_retry = False

audio_chunks: List[np.ndarray] = []
latest_transcript: Optional[str] = None
latest_transcript_at: Optional[str] = None

state_lock = threading.Lock()
state_changed = threading.Condition()
state_revision = 0
recording_action_lock = threading.Lock()
log_write_lock = threading.RLock()
_api_logs: dict[Path, RotatingFileHandler] = {}
loading = False
operation_error = ""
history_lock = threading.RLock()
history_revision = 0
history_write_error = ""
settings_operation_lock = threading.Lock()
microphone_lock = threading.Lock()

root: Optional[tk.Tk] = None
bubble: Optional[tk.Canvas] = None
bubble_layered = False
current_bubble_text = config.READY_LABEL
current_bubble_bg = config.READY_BG

drag_start_x = 0
drag_start_y = 0
drag_moved = False
drag_press_time = 0.0
left_button_down = False
long_press_quit_triggered = False

active_device = "unknown"
model: Optional[WhisperModel | StarterEnglish | Turbo] = None
control_stop_event: Optional[threading.Event] = None
history_panel: Optional[tk.Toplevel] = None
quick_history_popover: Optional[tk.Toplevel] = None
settings_panel: Optional[tk.Toplevel] = None
active_hit_target_size = config.HIT_TARGET_SIZE
ignore_global_left_click_until = 0.0
last_bubble_release_at: Optional[float] = None
last_quick_history_request_at = 0.0
single_instance_mutex: Optional[int] = None
session_log_file: Optional[Path] = None

SETTINGS = settings.load_settings()
hotkey_listener = None  # pynput GlobalHotKeys listener, set at startup
hotkey_events = queue.SimpleQueue()
mouse_listener = None   # pynput mouse.Listener, set at startup
audio_stream = None     # sounddevice InputStream, set at startup
tray_icon = None        # pystray.Icon, set at startup when pystray is installed
tray_state = "ready"
shutting_down = False
CONTROL_MAX_COMMAND_BYTES = 65536
BACKEND_PROTOCOL_VERSION = 4
BACKEND_VERSION = "0.4.0-backend-manager"
backend_owner = "not-started"
backend_launch_id = os.environ.get('LOCAL_DICTATION_LAUNCH_ID', '')
removal_token = os.environ.pop("LOCAL_DICTATION_MODEL_TOKEN", "")
try:
    native_owner_pid = int(os.environ.get('LOCAL_DICTATION_OWNER_PID', '0'))
except ValueError:
    native_owner_pid = 0
backend_started_monotonic = time.monotonic()
model_download_status: Dict[str, Dict[str, str]] = {}
model_download_status_lock = threading.Lock()
model_download_locks: Dict[str, threading.Lock] = {}

recording_session_counter = 0
current_recording_session_id = 0
recording_started_monotonic: Optional[float] = None
recording_callback_chunks = 0
recording_callback_frames = 0
recording_first_audio_monotonic: Optional[float] = None
recording_last_audio_monotonic: Optional[float] = None
recording_status_events: List[str] = []
recording_adc_start: Optional[float] = None
recording_adc_end: Optional[float] = None
# Only the transcription worker may wait for an in-flight microphone packet.
pending_tail: Optional[tuple[float, List[np.ndarray], threading.Event]] = None


@dataclass(frozen=True)
class ShortcutSpec:
    name: str
    shortcut_path: Path
    target_path: Path
    arguments: str
    working_directory: Path
    description: str


@dataclass(frozen=True)
class TranscriptHistoryEntry:
    text: str
    created_at: Optional[str] = None

    @property
    def display_time(self) -> str:
        if not self.created_at:
            return "Earlier"

        try:
            timestamp = datetime.fromisoformat(self.created_at)
        except ValueError:
            return "Earlier"

        return timestamp.strftime("%I:%M %p").lstrip("0")


# ---------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------

def session_log_path(log_dir: Path, started_at: datetime, pid: int) -> Path:
    timestamp = started_at.strftime("%Y%m%d_%H%M%S")
    return log_dir / f"dictation_{timestamp}_pid{pid}.log"


def format_log_line(
    message: str,
    timestamp: Optional[datetime] = None,
    pid: Optional[int] = None,
) -> str:
    current_timestamp = timestamp or datetime.now()
    current_pid = os.getpid() if pid is None else pid
    return f"[{current_timestamp.isoformat(timespec='seconds')} pid={current_pid}] {message}"


def append_text(path: Path, text: str) -> None:
    try:
        with log_write_lock:
            # Keep only the two resident logs open. Each emit still flushes and checks rotation.
            resident = backend_owner == "api" and session_log_file is not None and path in (config.LOG_FILE, session_log_file)
            handler = _api_logs.get(path) if resident else None
            if handler is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                is_session = path.name.startswith('dictation_') and path.name != 'dictation_debug.log'
                handler = RotatingFileHandler(
                    path, maxBytes=config.SESSION_LOG_MAX_BYTES if is_session else config.LOG_MAX_BYTES,
                    backupCount=1 if is_session else config.LOG_BACKUP_COUNT, encoding="utf-8",
                )
                if resident:
                    _api_logs[path] = handler
            try:
                handler.emit(logging.LogRecord('dictation', logging.INFO, '', 0, text.rstrip('\n'), (), None))
            finally:
                if not resident:
                    handler.close()
    except Exception:
        pass


def prune_old_session_logs(log_dir: Path, keep_count: int) -> None:
    if keep_count < 1 or not log_dir.exists():
        return

    session_logs = sorted(
        log_dir.glob("dictation_*.log"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    for old_log in session_logs[keep_count:]:
        try:
            old_log.unlink()
            for backup in old_log.parent.glob(old_log.name + '.[0-9]'):
                backup.unlink()
        except OSError:
            pass


def initialize_logging(
    log_dir: Path = config.LOG_DIR,
    legacy_log_file: Path = config.LOG_FILE,
    started_at: Optional[datetime] = None,
    pid: Optional[int] = None,
) -> Path:
    global session_log_file

    current_started_at = started_at or datetime.now()
    current_pid = os.getpid() if pid is None else pid
    log_dir.mkdir(parents=True, exist_ok=True)
    session_log_file = session_log_path(log_dir, current_started_at, current_pid)
    session_log_file.touch(exist_ok=True)
    prune_old_session_logs(log_dir, config.SESSION_LOG_KEEP_COUNT)

    header = format_log_line(
        f"Log session started. session_log={session_log_file} aggregate_log={legacy_log_file}",
        current_started_at,
        current_pid,
    )
    append_text(legacy_log_file, header + "\n")
    append_text(session_log_file, header + "\n")
    return session_log_file


def safe_console_print(line: str) -> None:
    """Print to the console without ever raising.

    The Windows console is often cp1252, which cannot encode glyphs like the
    paste check mark (U+2713). A print crash here must never escape into a
    caller's control flow (it previously flipped the bubble into the error
    state right after a successful paste).
    """
    try:
        print(line, flush=True)
    except (UnicodeEncodeError, ValueError, OSError, AttributeError):
        stream = getattr(sys, "stdout", None)
        buffer = getattr(stream, "buffer", None)
        if buffer is None:
            return
        try:
            buffer.write((line + "\n").encode("utf-8", errors="replace"))
            buffer.flush()
        except Exception:
            pass


def log(
    message: str,
    timestamp: Optional[datetime] = None,
    pid: Optional[int] = None,
    legacy_log_file: Path = config.LOG_FILE,
) -> None:
    line = format_log_line(message, timestamp=timestamp, pid=pid)
    safe_console_print(line)

    append_text(legacy_log_file, line + "\n")

    if session_log_file is not None:
        append_text(session_log_file, line + "\n")


def log_exception(prefix: str, exc: BaseException) -> None:
    log(f"{prefix}: {exc}")

    traceback_text = traceback.format_exc() + "\n"
    append_text(config.LOG_FILE, traceback_text)

    if session_log_file is not None:
        append_text(session_log_file, traceback_text)


def log_app_environment(initial_action: str) -> None:
    log(
        "App environment: "
        f"action={initial_action} pid={os.getpid()} exe={sys.executable} "
        f"argv={sys.argv} cwd={Path.cwd()}"
    )
    log(
        "Config: "
        f"model={config.MODEL_NAME} language={config.LANGUAGE} "
        f"prefer_cuda={config.PREFER_CUDA} local_files_only={config.LOCAL_FILES_ONLY} "
        f"sample_rate={config.SAMPLE_RATE} channels={config.CHANNELS} "
        f"min_audio_seconds={config.MIN_AUDIO_SECONDS} min_audio_rms={config.MIN_AUDIO_RMS}"
    )


# ---------------------------------------------------------------------
# CLI and local control
# ---------------------------------------------------------------------

def parse_cli_action(argv: Sequence[str]) -> str:
    if not argv:
        return "run-app"

    if len(argv) == 2 and argv[0] == "--transcribe-wav" and argv[1]:
        return "transcribe-wav"

    if len(argv) == 1 and argv[0] == "--toggle-record":
        return "toggle-record"

    if len(argv) == 1 and argv[0] == "--start-recording":
        return "start-recording"

    if len(argv) == 1 and argv[0] == "--resident":
        return "resident"

    if len(argv) == 1 and argv[0] == "--api":
        return "api"

    if len(argv) == 1 and argv[0] == "--show-history":
        return "show-history"

    raise ValueError(f"Unknown argument(s): {' '.join(argv)}")


def control_command_for_existing_instance(initial_action: str) -> Optional[str]:
    if initial_action == "start-recording":
        return "toggle-record"

    if initial_action == "show-history":
        return "show-history"

    if initial_action == "api":
        return json.dumps({"cmd": "health", "args": {}})

    return None


def visual_shell_enabled(initial_action: str) -> bool:
    return initial_action != "api"


def python_tray_enabled(initial_action: str) -> bool:
    return visual_shell_enabled(initial_action)


def startup_error_dialog_enabled(initial_action: str) -> bool:
    return visual_shell_enabled(initial_action)


def quote_argument(path: Path) -> str:
    return f'"{path}"'


def build_shortcut_specs(
    project_dir: Path,
    desktop_dir: Path,
    programs_dir: Path,
    startup_dir: Path,
    pythonw_path: Path,
) -> List[ShortcutSpec]:
    script_path = project_dir / "bubble_dictate.py"
    start_menu_dir = programs_dir / "Local Dictation"

    return [
        ShortcutSpec(
            name="desktop-toggle",
            shortcut_path=desktop_dir / "Local Dictation Toggle.lnk",
            target_path=pythonw_path,
            arguments=f"{quote_argument(script_path)} --toggle-record",
            working_directory=project_dir,
            description="Toggle local dictation recording",
        ),
        ShortcutSpec(
            name="desktop-history",
            shortcut_path=desktop_dir / "Local Dictation History.lnk",
            target_path=pythonw_path,
            arguments=f"{quote_argument(script_path)} --show-history",
            working_directory=project_dir,
            description="Show local dictation history",
        ),
        ShortcutSpec(
            name="start-menu-toggle",
            shortcut_path=start_menu_dir / "Local Dictation Toggle.lnk",
            target_path=pythonw_path,
            arguments=f"{quote_argument(script_path)} --toggle-record",
            working_directory=project_dir,
            description="Toggle local dictation recording",
        ),
        ShortcutSpec(
            name="start-menu-history",
            shortcut_path=start_menu_dir / "Local Dictation History.lnk",
            target_path=pythonw_path,
            arguments=f"{quote_argument(script_path)} --show-history",
            working_directory=project_dir,
            description="Show local dictation history",
        ),
        ShortcutSpec(
            name="startup-resident",
            shortcut_path=startup_dir / "Local Dictation Resident.lnk",
            target_path=pythonw_path,
            arguments=f"{quote_argument(script_path)} --resident",
            working_directory=project_dir,
            description="Start local dictation in resident mode",
        ),
    ]


def windows_kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool
    return kernel32


def acquire_single_instance_lock() -> bool:
    global single_instance_mutex

    if os.name != "nt":
        return True

    if single_instance_mutex is not None:
        return True

    try:
        kernel32 = windows_kernel32()
        handle = kernel32.CreateMutexW(None, False, config.SINGLE_INSTANCE_MUTEX_NAME)
        last_error = ctypes.get_last_error()

        if not handle:
            log("Single-instance lock unavailable; continuing.")
            return True

        if last_error == 183:
            kernel32.CloseHandle(handle)
            return False

        single_instance_mutex = handle
        return True
    except Exception as exc:
        log_exception("Single-instance lock failed", exc)
        return True


def release_single_instance_lock() -> None:
    global single_instance_mutex

    if os.name != "nt" or single_instance_mutex is None:
        return

    try:
        windows_kernel32().CloseHandle(single_instance_mutex)
    except Exception:
        pass

    single_instance_mutex = None


def launch_lock_created_at(lock_path: Path) -> Optional[float]:
    try:
        content = lock_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    match = re.search(r"created_at=([0-9.]+)", content)

    if not match:
        return None

    try:
        return float(match.group(1))
    except ValueError:
        return None


def try_create_launch_lock(
    lock_path: Path = config.LAUNCH_LOCK_FILE,
    now: Optional[float] = None,
    pid: Optional[int] = None,
) -> bool:
    current_time = time.time() if now is None else now
    current_pid = os.getpid() if pid is None else pid
    lock_text = f"pid={current_pid} created_at={current_time:.3f}\n"

    try:
        if lock_path.exists():
            created_at = launch_lock_created_at(lock_path)
            lock_age = current_time - (created_at if created_at is not None else lock_path.stat().st_mtime)

            if lock_age <= config.LAUNCH_LOCK_STALE_SECONDS:
                return False

            lock_path.unlink()

        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL)

        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(lock_text)

        return True
    except FileExistsError:
        return False
    except OSError as exc:
        log_exception("Launch lock failed open; allowing launch", exc)
        return True


def release_launch_lock(lock_path: Path = config.LAUNCH_LOCK_FILE) -> None:
    try:
        if lock_path.exists():
            lock_path.unlink()
    except OSError:
        pass


def send_control_command(command: str) -> bool:
    log(f"Sending control command: {command}")

    try:
        with socket.create_connection(
            (config.CONTROL_HOST, config.CONTROL_PORT),
            timeout=config.CONTROL_TIMEOUT_SECONDS,
        ) as client:
            client.settimeout(config.CONTROL_TIMEOUT_SECONDS)
            client.sendall(command.encode("utf-8") + b"\n")
            response_chunks = bytearray()
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    break
                response_chunks.extend(chunk)
                if b"\n" in chunk or len(response_chunks) > CONTROL_MAX_COMMAND_BYTES:
                    break
            response = bytes(response_chunks).decode("utf-8", errors="replace").strip()
            log(f"Control command response: command={command} response={response}")
            if response == "ok":
                return True
            if response.startswith("{"):
                try:
                    parsed = json.loads(response)
                except json.JSONDecodeError:
                    return False
                return bool(isinstance(parsed, dict) and parsed.get("ok") is True)
            return False
    except OSError as exc:
        log(f"Control command failed: command={command} error={exc}")
        return False


def read_control_command(client, max_bytes: int = CONTROL_MAX_COMMAND_BYTES) -> str:
    data = bytearray()
    deadline = time.monotonic() + config.CONTROL_CLIENT_TIMEOUT_SECONDS

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Control request deadline exceeded.")
        client.settimeout(remaining)
        chunk = client.recv(4096)
        if not chunk:
            break

        data.extend(chunk)
        if len(data) > max_bytes:
            raise ValueError("Control command too large.")

        newline_index = data.find(b"\n")
        if newline_index != -1:
            data = data[:newline_index]
            break

    return data.decode("utf-8", errors="replace").strip()


def resolve_pythonw_path(current_python: Path, project_dir: Path) -> Path:
    project_pythonw = project_dir / ".venv" / "Scripts" / "pythonw.exe"

    if project_pythonw.exists():
        return project_pythonw

    candidate = current_python.with_name("pythonw.exe")

    if candidate.exists():
        return candidate

    return current_python


def pythonw_path() -> Path:
    return resolve_pythonw_path(
        current_python=Path(sys.executable),
        project_dir=Path(__file__).resolve().parent,
    )


def start_app_detached(initial_action: str) -> None:
    if not try_create_launch_lock():
        log(f"Detached launch suppressed by fresh launch lock. action={initial_action}")
        return

    command = [
        str(pythonw_path()),
        str(Path(__file__).resolve()),
        f"--{initial_action}",
    ]

    creationflags = 0
    startupinfo = None

    if os.name == "nt":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0

    log(f"Starting detached app: command={command}")

    subprocess.Popen(
        command,
        cwd=str(Path(__file__).resolve().parent),
        close_fds=True,
        creationflags=creationflags,
        startupinfo=startupinfo,
    )


def show_bubble_window() -> None:
    if root is None:
        return

    root.deiconify()
    root.lift()
    root.attributes("-topmost", True)

    if bubble_layered:
        render_layered_bubble(root, current_bubble_text, current_bubble_bg)

    update_tray_menu()


def bubble_window_is_visible() -> bool:
    if root is None:
        return False

    try:
        return root.state() != "withdrawn" and bool(root.winfo_viewable())
    except tk.TclError:
        return False


def hide_bubble_window() -> None:
    if root is None:
        return

    try:
        root.withdraw()
    except tk.TclError:
        return

    update_tray_menu()


def toggle_bubble_window() -> None:
    if bubble_window_is_visible():
        hide_bubble_window()
    else:
        show_bubble_window()


def schedule_on_tk(callback) -> bool:
    if shutting_down or root is None:
        return False

    try:
        root.after(0, callback)
        return True
    except tk.TclError as exc:
        log(f"Tray callback skipped because Tk is unavailable: {exc}")
        return False


def tray_state_from_bubble(text: str, bg: str) -> str:
    if text == config.RECORDING_LABEL or bg == config.RECORDING_BG:
        return "recording"
    if text == config.TRANSCRIBING_LABEL or bg == config.TRANSCRIBING_BG:
        return "transcribing"
    if text == config.PASTE_READY_LABEL or bg == config.PASTE_READY_BG:
        return "paste-ready"
    if text == config.ERROR_LABEL or bg == config.ERROR_BG:
        return "error"
    return "ready"


def tray_status_for_state(state: str) -> dict:
    statuses = {
        "ready": {
            "glyph": "play",
            "bg": config.READY_BG,
            "title": "Local Dictation - Ready",
        },
        "recording": {
            "glyph": "stop",
            "bg": config.RECORDING_BG,
            "title": "Local Dictation - Recording",
        },
        "transcribing": {
            "glyph": "ellipsis",
            "bg": config.TRANSCRIBING_BG,
            "title": "Local Dictation - Transcribing",
        },
        "paste-ready": {
            "glyph": "paste",
            "bg": config.PASTE_READY_BG,
            "title": "Local Dictation - Paste ready",
        },
        "error": {
            "glyph": "error",
            "bg": config.ERROR_BG,
            "title": "Local Dictation - Error",
        },
    }
    return statuses.get(state, statuses["ready"])


def make_tray_image(state: str):
    if not icons.PIL_AVAILABLE:
        return None

    status = tray_status_for_state(state)
    return icons.render_bubble_rgba(
        status["glyph"],
        status["bg"],
        lighten_color(status["bg"]),
        window_size=64,
        circle_size=56,
    )


def tray_recording_menu_text(_item=None) -> str:
    with state_lock:
        is_recording = recording
        is_transcribing = transcribing

    if is_recording:
        return "Stop Recording"
    if is_transcribing:
        return "Transcribing..."
    return "Start Recording"


def tray_recording_menu_enabled(_item=None) -> bool:
    with state_lock:
        return not transcribing


def tray_bubble_menu_text(_item=None) -> str:
    return "Hide Bubble" if bubble_window_is_visible() else "Show Bubble"


def on_tray_toggle_recording(_icon=None, _item=None) -> None:
    schedule_on_tk(toggle_recording_from_shortcut)


def on_tray_toggle_bubble(_icon=None, _item=None) -> None:
    schedule_on_tk(toggle_bubble_window)


def on_tray_show_history(_icon=None, _item=None) -> None:
    schedule_on_tk(show_history_panel)


def on_tray_show_settings(_icon=None, _item=None) -> None:
    schedule_on_tk(show_settings_panel)


def on_tray_quit(_icon=None, _item=None) -> None:
    schedule_on_tk(quit_app)


def build_tray_menu():
    if pystray is None:
        return None

    item = pystray.MenuItem
    menu = pystray.Menu

    return menu(
        item(
            tray_recording_menu_text,
            on_tray_toggle_recording,
            default=True,
            visible=False,
            enabled=tray_recording_menu_enabled,
        ),
        item(tray_bubble_menu_text, on_tray_toggle_bubble),
        item(
            tray_recording_menu_text,
            on_tray_toggle_recording,
            enabled=tray_recording_menu_enabled,
        ),
        item("History", on_tray_show_history),
        item("Settings", on_tray_show_settings),
        menu.SEPARATOR,
        item("Quit", on_tray_quit),
    )


def update_tray_menu() -> None:
    if tray_icon is None:
        return

    try:
        tray_icon.update_menu()
    except Exception as exc:
        log(f"Tray menu update failed: {exc}")


def update_tray_state(state: str) -> None:
    global tray_state

    tray_state = state

    if tray_icon is None:
        return

    status = tray_status_for_state(state)

    try:
        tray_icon.icon = make_tray_image(state)
        tray_icon.title = status["title"]
        tray_icon.update_menu()
    except Exception as exc:
        log(f"Tray state update failed: {exc}")


def start_tray_icon() -> bool:
    global tray_icon

    if tray_icon is not None:
        return True

    if pystray is None:
        log(f"Tray icon unavailable: pystray import failed ({PYSTRAY_IMPORT_ERROR}).")
        return False

    if not icons.PIL_AVAILABLE:
        log("Tray icon unavailable: Pillow is not available.")
        return False

    state = tray_state_from_bubble(current_bubble_text, current_bubble_bg)
    status = tray_status_for_state(state)

    try:
        tray_icon = pystray.Icon(
            "local-dictation",
            icon=make_tray_image(state),
            title=status["title"],
            menu=build_tray_menu(),
        )
        tray_icon.run_detached()
        update_tray_state(state)
        log("Tray icon started.")
        return True
    except Exception as exc:
        tray_icon = None
        log_exception("Tray icon failed to start", exc)
        return False


def stop_tray_icon() -> None:
    global tray_icon

    icon = tray_icon
    tray_icon = None

    if icon is None:
        return

    try:
        icon.stop()
    except Exception:
        pass


def toggle_recording_from_shortcut() -> bool:
    with state_lock:
        is_recording = recording
        is_transcribing = transcribing

    if is_transcribing:
        log("Shortcut ignored while transcribing.")
        return False

    if is_recording:
        stop_recording(reason="shortcut-toggle")
    elif not start_recording(source="shortcut-toggle"):
        return False
    if visual_shell_enabled(backend_owner):
        show_bubble_window()
    return True


def control_state_status(
    *,
    is_recording: bool,
    is_transcribing: bool,
    is_waiting: bool,
) -> str:
    if is_recording:
        return "recording"
    if is_transcribing:
        return "transcribing"
    if is_waiting:
        return "paste-ready"
    return "idle"


def control_settings_data() -> dict:
    return dict(SETTINGS)


def control_history_data() -> List[dict]:
    entries = load_transcript_history_entries()
    return [
        {"text": entry.text, "created_at": entry.created_at}
        for entry in reversed(entries)
    ]


def control_model_rank(choice: str, ordered_choices: List[str]) -> int:
    try:
        return ordered_choices.index(choice) + 1
    except ValueError:
        return len(ordered_choices) + 1


def control_models_data(args: dict) -> List[dict]:
    current_settings = settings.load_settings()
    custom_models = current_settings.get("custom_models", [])
    order = args.get("order") if isinstance(args, dict) else None
    if order not in settings.MODEL_ORDER_CHOICES:
        order = current_settings.get("model_order", settings.DEFAULT_SETTINGS["model_order"])

    speed_choices = settings.model_choices(custom_models, order="Speed", include_downloads=True)
    accuracy_choices = settings.model_choices(custom_models, order="Accuracy", include_downloads=True)
    selected_choices = list(speed_choices if order == "Speed" else accuracy_choices)
    if settings.STARTER_MODEL not in selected_choices:
        selected_choices.append(settings.STARTER_MODEL)
    if settings.TURBO_MODEL not in selected_choices and whisper_vulkan.runtime_available():
        selected_choices.insert(selected_choices.index("Balanced") + 1, settings.TURBO_MODEL)

    has_amd = 0x1002 in (detected_gpus() or ())
    models = []
    for choice in selected_choices:
        details = dict(settings.model_tier_details(choice, custom_models=custom_models))
        if not details["custom"] and choice == settings.STARTER_MODEL:
            details["amd_available"] = details["available"]
            details["description"] = "Offline English dictation with Moonshine Tiny on CPU or AMD DirectML."
        elif not details["custom"] and choice in whisper_vulkan.MODELS and whisper_vulkan.runtime_available():
            details["amd_available"] = whisper_vulkan.available(choice)
            details["amd_size_text"] = settings.format_size(whisper_vulkan.MODELS[choice][1])
            if details["amd_available"] and (current_settings.get("device_mode") == "amd" or not details["available"]):
                details["cache_dir"] = str(whisper_vulkan.model_path(choice).parent)
            if choice == settings.TURBO_MODEL:
                details["description"] = "Whisper Turbo for NVIDIA CUDA or AMD Vulkan."
        if details.get("amd_available") and has_amd:
            details["auto_amd"] = True
        targets = model_removal.locations(choice, custom_models)
        details["unregister_only"] = details["custom"] and not targets
        details["removable"] = details["custom"] or any(path.exists() for path, _ in targets)
        if not details['available']:
            details['size_text'] = settings.MODEL_TIER_EXPECTED_SIZE_TEXT.get(choice, details['size_text'])
        details["speed_rank"] = control_model_rank(choice, speed_choices)
        details["accuracy_rank"] = control_model_rank(choice, accuracy_choices)
        with model_download_status_lock:
            status = dict(model_download_status.get(choice, {}))
        if details["available"] and status.get("status") not in ("downloading", "error"):
            details["download_status"] = "installed"
            details["download_error"] = ""
        elif status.get("status"):
            details["download_status"] = status["status"]
            details["download_error"] = status.get("error", "")
        else:
            details["download_status"] = "idle"
            details["download_error"] = ""
        models.append(details)
    return models


def model_ready() -> bool:
    current = model
    return current is not None and (not isinstance(current, Turbo) or current.alive())


def microphone_active() -> bool:
    stream = audio_stream
    try:
        return stream is not None and bool(getattr(stream, "active", True))
    except Exception:
        # PortAudio can raise if the default device was unplugged.
        return False


@cache
def _wasapi_get_device(library: str):
    return ctypes.CDLL(library).PaWasapi_GetIMMDevice


def _wasapi_endpoint_id(sd, index: int) -> str:
    # Use the same PortAudio DLL as sounddevice. Windows can assign identical names to two mics.
    library = getattr(sd, "_libname", None)
    if not isinstance(library, str) or not os.path.isabs(library):
        return ""
    device = ctypes.c_void_p()
    try:
        if _wasapi_get_device(library)(index, ctypes.byref(device)) or not device:
            return ""
        # PortAudio owns the IMMDevice pointer. The caller owns the string from IMMDevice::GetId.
        value = ctypes.c_wchar_p()
        get_id = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.POINTER(ctypes.c_wchar_p))(5, "GetId")
        get_id(device, ctypes.byref(value))
        try:
            return value.value or ""
        finally:
            ctypes.windll.ole32.CoTaskMemFree(value)
    except (OSError, AttributeError):
        return ""


def _microphones(sd) -> dict:
    import hashlib

    hosts = sd.query_hostapis()
    inputs = [d for d in sd.query_devices() if d["max_input_channels"] >= config.CHANNELS]
    # Prefer shared Windows capture over duplicate legacy driver entries.
    priority = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2}
    inputs.sort(key=lambda d: priority.get(hosts[d["hostapi"]]["name"], 3))
    devices = {}
    seen = {}
    for device in inputs:
        name = device["name"].strip()
        host = hosts[device["hostapi"]]["name"]
        if not name or name in ("Microsoft Sound Mapper - Input", "Primary Sound Capture Driver"):
            continue
        if name in seen and seen[name][0] != host:
            continue
        # MME truncates long device names to 31 characters.
        if host == "MME" and len(name) == 31 and any(n.startswith(name) and h != host for n, (h, _) in seen.items()):
            continue
        options = {"device": device["index"]}
        if host == "Windows WASAPI":
            options["extra_settings"] = sd.WasapiSettings(auto_convert=True)
        try:
            sd.check_input_settings(samplerate=config.SAMPLE_RATE, channels=config.CHANNELS, dtype="float32", **options)
        except (sd.PortAudioError, ValueError):
            continue
        # PortAudio renumbers devices across boots and USB changes.
        ordinal = seen.get(name, (host, 0))[1] + 1
        seen[name] = host, ordinal
        endpoint = _wasapi_endpoint_id(sd, device["index"]) if host == "Windows WASAPI" else ""
        key = hashlib.sha256((endpoint or f"{host}\0{name}\0{ordinal}").encode()).hexdigest()
        devices[key] = (name if ordinal == 1 else f"{name} ({ordinal})", options)
    return devices


@contextmanager
def _microphone_driver(sd=None, *, refresh=False):
    # WASAPI requires COM on each request thread, including subsequent switches.
    global meter_devices
    with microphone_lock:
        ole32 = ctypes.windll.ole32
        initialized = ole32.CoInitializeEx(None, 0) >= 0
        try:
            if refresh:
                meters.close()
                meter_devices = None
            if sd is None:
                loaded = "sounddevice" in sys.modules
                import sounddevice as sd
                # PortAudio caches the input list. Only refresh with no streams open.
                if refresh and loaded and audio_stream is None:
                    if sd._initialized:
                        sd._terminate()
                    sd._initialize()
            yield sd
        finally:
            if initialized:
                ole32.CoUninitialize()


def _expire_meters() -> None:
    with _microphone_driver():
        meters.expire()


meters = MicLevels(_expire_meters)
meter_devices = None


def _close_meters() -> None:
    if meters.monitoring:
        with _microphone_driver():
            meters.close()


def _meter_scale(peak: float) -> float:
    # Map -72 to 0 dBFS to the full bar so quiet speech remains visible.
    return min(1.0, max(0.0, 1 + 20 * math.log10(peak) / 72)) if peak > 0 else 0.0


def control_microphone_levels(args: dict) -> dict[str, float]:
    global meter_devices
    if not removal_token or args.get("token") != removal_token:
        raise ValueError("Only the managing desktop can monitor microphones.")
    if type(args.get("all")) is not bool:
        raise ValueError("all must be a boolean.")
    if dictation_paused:
        return {}
    if args["all"] and not (loading or shutting_down or recording or transcribing):
        with _microphone_driver() as sd:
            if not (dictation_paused or loading or shutting_down or recording or transcribing):
                if meter_devices is None:
                    meter_devices = _microphones(sd)
                selected = SETTINGS["microphone"] if microphone_active() else None
                levels = meters.poll(sd, meter_devices, selected)
                return {key: _meter_scale(peak) for key, peak in levels.items()}
    _close_meters()
    peak = meters.current() if audio_stream is not None and not shutting_down else None
    return {"selected": _meter_scale(peak)} if peak is not None else {}


def control_list_microphones(*, refresh: bool = False) -> list[dict[str, str]]:
    global audio_stream, loading, operation_error, meter_devices
    previous = None
    if refresh:
        with state_lock:
            if loading or recording or transcribing or shutting_down:
                raise ValueError("Cannot refresh microphones while resources are busy.")
            loading = True
            previous, audio_stream = audio_stream, None
        notify_state_changed()
    try:
        if previous is not None:
            _close_microphone(previous)
            try:
                audio_stream = _open_microphone(SETTINGS["microphone"])
            except Exception as exc:
                # Still return the new list so a removed microphone can be replaced.
                operation_error = f"Recording unavailable: {exc}"
        with _microphone_driver(refresh=refresh and previous is None) as sd:
            meter_devices = _microphones(sd)
            return [{"id": key, "name": name} for key, (name, _) in meter_devices.items()]
    finally:
        if refresh:
            with state_lock:
                loading = False
            notify_state_changed()


def _close_microphone(stream) -> None:
    try:
        stream.close()
    except Exception as exc:
        log_exception("Microphone cleanup failed", exc)
    finally:
        meters.reset()


def _open_microphone(choice: str, sd=None, *, activate: bool = True):
    global audio_stream
    if audio_stream is not None and not microphone_active():
        stale, audio_stream = audio_stream, None
        _close_microphone(stale)
    with _microphone_driver(sd, refresh=True) as sd:
        options = {}
        if choice:
            device = _microphones(sd).get(choice)
            if device is None:
                raise ValueError("Selected microphone unavailable. Reconnect it and retry or choose another input.")
            options = device[1]
        if not activate:
            return None
        if shutting_down:
            raise RuntimeError("Cannot open the microphone while shutting down.")
        options = dict(options, samplerate=config.SAMPLE_RATE, channels=config.CHANNELS,
                       dtype="float32", callback=audio_callback)

        def open_stream(**buffer):
            stream = sd.InputStream(**options, **buffer)
            try:
                if not shutting_down:
                    stream.start()
                    if not shutting_down and stream.active:
                        return stream
                    stream.stop()
                raise RuntimeError("The microphone did not start. Check the input device and try again.")
            except Exception:
                _close_microphone(stream)
                raise

        try:
            return open_stream(latency="low")
        except (sd.PortAudioError, ValueError):
            # Some drivers reject smaller buffers only when the stream starts.
            if shutting_down:
                raise
            return open_stream()


def notify_state_changed() -> None:
    global state_revision
    with state_changed:
        state_revision += 1
        state_changed.notify_all()


def control_state_data(*, include_transcript: bool = True, after_revision: int | None = None) -> dict:
    # Return changes immediately while staying below the bridge's 2 s deadline.
    with state_changed:
        if after_revision == state_revision:
            state_changed.wait_for(lambda: after_revision != state_revision, timeout=1.2)
        revision = state_revision
    with state_lock:
        is_recording = recording
        is_transcribing = transcribing
        is_waiting = waiting_for_target_click
        last_was_empty = no_speech
        unrecognized = speech_unrecognized
        transcript = latest_transcript if include_transcript else None
        transcript_at = latest_transcript_at if transcript else None
        is_loading = loading
        paused = dictation_paused
        ready = is_recording or (not paused and not is_loading and model_ready() and microphone_active())
        error = " ".join(filter(None, (operation_error, history_write_error)))
        error = error or persistence.read_errors.get(config.SETTINGS_FILE, "") or persistence.read_errors.get(config.TRANSCRIPT_HISTORY_FILE, "")
        if not paused and not ready and not is_loading and not is_transcribing and model is not None and not error:
            error = ("Microphone unavailable. Check the input device and retry recording resources."
                     if model_ready() else f"{model.label} stopped. Retry recording resources or select another model.")

    return {
        "state_revision": revision,
        "paused": paused,
        "recording": is_recording,
        "transcribing": is_transcribing,
        "waiting_for_target_click": is_waiting,
        "no_speech": last_was_empty,
        "speech_unrecognized": unrecognized,
        "status": "error" if error and not (is_recording or is_transcribing or is_waiting) else control_state_status(
            is_recording=is_recording,
            is_transcribing=is_transcribing,
            is_waiting=is_waiting,
        ),
        "latestTranscript": transcript or "",
        "latestTranscriptAt": transcript_at,
        "loading": is_loading,
        "error": error,
        "recording_ready": ready,
        "history_revision": history_revision,
        "settings_error": persistence.read_errors.get(config.SETTINGS_FILE, ""),
        "history_error": persistence.read_errors.get(config.TRANSCRIPT_HISTORY_FILE, ""),
        "activeModel": SETTINGS.get("model", settings.DEFAULT_SETTINGS["model"]),
        "activeLanguage": SETTINGS.get("language", settings.DEFAULT_SETTINGS["language"]),
    }


def control_health_data() -> dict:
    state = control_state_data(include_transcript=False)
    uptime_seconds = max(time.monotonic() - backend_started_monotonic, 0.0)
    return {
        "version": BACKEND_VERSION,
        "pid": os.getpid(),
        "status": state["status"],
        "protocol_version": BACKEND_PROTOCOL_VERSION,
        "backend_owner": backend_owner,
        "model": SETTINGS.get("model", settings.DEFAULT_SETTINGS["model"]),
        "language": SETTINGS.get("language", settings.DEFAULT_SETTINGS["language"]),
        "device": active_device,
        "uptime_seconds": uptime_seconds,
        "launch_id": backend_launch_id or None,
        "loading": state['loading'],
        "recording_ready": state['recording_ready'],
        "error": state['error'],
    }


def control_shutdown_backend() -> dict:
    if root is None:
        raise ValueError("Tk root is not ready.")

    root.after(0, quit_app)
    return {"accepted": True}


def control_shutdown_owned_backend(args: dict) -> dict:
    if not backend_launch_id or args.get('launch_id') != backend_launch_id:
        raise ValueError("This backend does not belong to that launch. It was left running.")
    return control_shutdown_backend()


def control_retry_resources() -> dict:
    global loading
    if root is None:
        raise ValueError("Event loop is not ready.")
    with state_lock:
        if dictation_paused:
            raise ValueError("Resume dictation first.")
        if loading or recording or transcribing:
            raise ValueError("Resources are busy. Please wait.")
        loading = True
    notify_state_changed()
    try:
        threading.Thread(target=initialize_resources, daemon=True).start()
    except RuntimeError:
        with state_lock:
            loading = False
        notify_state_changed()
        raise
    return {'accepted': True}


def control_set_settings(args: dict) -> dict:
    global SETTINGS, model, active_device, loading, operation_error
    global hotkey_listener, audio_stream

    requested = args.get("settings") if isinstance(args, dict) else None
    if not isinstance(requested, dict):
        raise ValueError("Settings payload is required.")
    recover = args.get('recover', False)
    if not isinstance(recover, bool):
        raise ValueError("Settings recovery must be explicitly requested as a boolean.")

    if not settings_operation_lock.acquire(blocking=False):
        raise ValueError("Another settings operation is in progress. Please wait.")
    reserved_reload = False
    listener_prepared = False
    prepared_listener = None
    stream_to_close = None
    try:
        previous = dict(SETTINGS)
        cleaned = settings.merge_settings(previous, requested)
        for key, value in requested.items():
            if key not in settings.DEFAULT_SETTINGS or cleaned[key] != value:
                raise ValueError(f"Invalid setting: {key}")
        settings.validate_model_language(cleaned)
        if cleaned['hotkey'] and not is_valid_hotkey(cleaned['hotkey']):
            raise ValueError("Invalid global shortcut.")
        hotkey_changed = cleaned['hotkey'] != previous['hotkey']
        model_changed = cleaned['model'] != previous['model'] or (
            settings.custom_model_source(cleaned['model'], cleaned['custom_models']) !=
            settings.custom_model_source(previous['model'], previous['custom_models'])
        )
        mode = cleaned['device_mode']
        device_changed = mode != previous['device_mode'] and not (
            model is not None and (
                mode == active_device or (mode == 'auto' and (active_device == 'cuda' or
                    (active_device == 'cpu' and isinstance(model, StarterEnglish) and 0x1002 not in (detected_gpus() or ()))))
            )
        )
        reload_needed = model_changed or device_changed or ('model' in requested and not model_ready())
        if (mode != 'amd' and cleaned['model'] != previous['model']
                and not settings.model_is_available_locally(cleaned['model'], custom_models=cleaned.get('custom_models'))
                and not (mode == 'auto' and amd_weights(cleaned))):
            raise ValueError(f"Model is not installed locally: {cleaned['model']}")
        with state_lock:
            switch_microphone = cleaned["microphone"] != previous["microphone"]
            change_resources = reload_needed or hotkey_changed or switch_microphone
            if loading or (change_resources and (recording or transcribing or shutting_down)):
                raise ValueError("Cannot change settings while resources are busy.")
            if change_resources:
                loading = True
                reserved_reload = True
        candidate, device = model, active_device
        if reserved_reload:
            notify_state_changed()
        if reload_needed:
            candidate, device = build_model(cleaned)
        if hotkey_changed:
            prepared_listener = start_hotkey_listener(cleaned['hotkey'], strict=True)
            listener_prepared = True
        if switch_microphone:
            stream_to_close = _open_microphone(cleaned["microphone"], activate=not dictation_paused and (reload_needed or model_ready()))
        settings.save_settings(cleaned, recover=recover)
        with state_lock:
            SETTINGS = cleaned
            model, active_device = candidate, device
            if switch_microphone:
                audio_stream, stream_to_close = stream_to_close, audio_stream
            if reload_needed or (switch_microphone and model_ready()):
                operation_error = "" if dictation_paused or microphone_active() else "Recording unavailable: microphone is not initialized. Retry recording resources."
        if hotkey_changed:
            previous_listener, hotkey_listener = hotkey_listener, prepared_listener
            listener_prepared = False
            if previous_listener is not None:
                try:
                    previous_listener.stop()
                except Exception as exc:
                    log_exception('Previous shortcut listener cleanup failed', exc)
                    operation_error = f"Shortcut changed, but previous listener cleanup failed: {exc}"
        if root is not None and not visual_shell_enabled(backend_owner):
            if reload_needed and not dictation_paused and not microphone_active():
                initialize_resources()
        elif root is not None:
            root.after(0, redraw_bubble_current_state)
            root.after(0, refresh_settings_panel)
        else:
            redraw_bubble_current_state()
            refresh_settings_panel()
        return dict(cleaned)
    except Exception as exc:
        with state_lock:
            # The requesting control already reports failed edits. Keep a
            # working engine usable when a candidate device or model fails.
            if not model_ready() or not microphone_active():
                operation_error = str(exc)
        raise
    finally:
        # Close the old input after publication, or just the candidate on rollback.
        if stream_to_close is not None:
            _close_microphone(stream_to_close)
        if listener_prepared and prepared_listener is not None:
            try:
                prepared_listener.stop()
            except Exception as exc:
                log_exception('Candidate shortcut listener cleanup failed', exc)
        if reserved_reload:
            with state_lock:
                loading = False
        settings_operation_lock.release()
        if reserved_reload or set(requested) != {"bubble_position"}:
            notify_state_changed()


def set_dictation_paused(pause: bool) -> None:
    """Release capture while keeping the model and history available."""
    global dictation_paused, audio_stream, loading, operation_error
    global waiting_for_target_click, paste_after_transcription, current_recording_session_id
    global pending_clipboard_sequence, pending_clipboard_retry
    with state_lock:
        if recording or transcribing or loading or shutting_down:
            raise ValueError("Finish the current recording or wait for dictation to be ready.")
        if dictation_paused == pause:
            return
        loading = True
        if pause:
            dictation_paused = True
            stream, audio_stream = audio_stream, None
            current_recording_session_id = 0
            waiting_for_target_click = pending_clipboard_retry = False
            paste_after_transcription = pending_clipboard_sequence = None
            if operation_error in (PASTE_ERROR, CLIPBOARD_ERROR):
                operation_error = ""
    try:
        if pause:
            with _microphone_driver():
                meters.close()
                if stream is not None:
                    _close_microphone(stream)
        else:
            stream = _open_microphone(SETTINGS["microphone"], activate=model_ready())
            with state_lock:
                audio_stream = stream
                dictation_paused = False
                if stream is not None:
                    operation_error = ""
    finally:
        with state_lock:
            loading = False
        notify_state_changed()


def control_schedule_recording_action(command: str) -> dict:
    if root is None:
        raise ValueError("Tk root is not ready.")

    # API commands and shortcuts share a single order without waiting on Tk.
    with recording_action_lock:
        if command in ("pause-dictation", "resume-dictation"):
            set_dictation_paused(command == "pause-dictation")
            return {"accepted": True, "state": control_state_data(include_transcript=False)}
        with state_lock:
            if dictation_paused:
                raise ValueError("Resume dictation first.")
            if loading:
                raise ValueError("Resources are loading. Please wait.")
            if not recording and command != "stop-recording" and (not model_ready() or not microphone_active()):
                raise ValueError(operation_error or "Model or microphone is unavailable. Retry initialization.")
            if command == "start-recording":
                if transcribing:
                    raise ValueError("Cannot start recording while transcribing.")
                if recording:
                    raise ValueError("Already recording.")
                callback = lambda: start_recording(source="tauri-bridge")
            elif command == "stop-recording":
                if not recording:
                    raise ValueError("Not recording.")
                callback = lambda: stop_recording(reason="tauri-bridge")
            elif command == "toggle-recording":
                if transcribing:
                    raise ValueError("Cannot toggle recording while transcribing.")
                callback = toggle_recording_from_shortcut
            else:
                raise ValueError(f"Unknown recording command: {command}")

        if visual_shell_enabled(backend_owner):
            root.after(0, callback)
        elif callback() is False:
            raise ValueError(operation_error or "Recording is unavailable. Please retry.")
        return {"accepted": True, "state": control_state_data()}


def control_clear_history(expected_revision: int | None = None) -> List[dict]:
    global latest_transcript_at
    global history_revision, history_write_error, latest_transcript, waiting_for_target_click, no_speech
    global speech_unrecognized
    global current_recording_session_id, operation_error, pending_clipboard_sequence
    global paste_after_transcription, pending_clipboard_retry
    history_path = config.TRANSCRIPT_HISTORY_FILE
    with history_lock:
        if expected_revision is not None and expected_revision != history_revision:
            raise ValueError("History changed. Review the latest transcripts before clearing.")
        persistence.atomic_write_json(history_path, [], recover=True)
        with state_lock:
            history_revision += 1
            history_write_error = ""
            latest_transcript = None
            latest_transcript_at = None
            no_speech = False
            speech_unrecognized = False
            waiting_for_target_click = False
            paste_after_transcription = None
            pending_clipboard_sequence = None
            pending_clipboard_retry = False
            if not recording and not transcribing:
                current_recording_session_id = 0  # Invalidate queued delivery of the cleared result.
            if operation_error in (CLIPBOARD_ERROR, PASTE_ERROR):
                operation_error = ""
    if visual_shell_enabled(backend_owner):
        schedule_on_tk(redraw_bubble_current_state)
    notify_state_changed()
    log("Transcript history cleared from local bridge.")
    return []


def control_export_history(args: dict) -> str:
    raw_format = args.get("format") if isinstance(args, dict) else None
    if raw_format not in {"txt", "md"}:
        raise ValueError("Export format must be txt or md.")

    entries = list(reversed(load_transcript_history_entries()))
    if not entries:
        raise ValueError("No history to export.")

    text_format = "Markdown (.md)" if raw_format == "md" else "Plain Text"
    content = settings.format_history_export(entries, text_format)
    if not content:
        raise ValueError("No history to export.")

    out_path = write_history_export(content, text_format)
    log(f"Exported {len(entries)} transcripts from local bridge -> {out_path}")
    return str(out_path)


def set_model_download_status(choice: str, status: str, error: str = "") -> None:
    with model_download_status_lock:
        model_download_status[choice] = {"status": status, "error": error}


def control_delete_model(args: dict) -> dict:
    global SETTINGS
    if not removal_token or args.get("token") != removal_token:
        raise ValueError("Remove models from the desktop app that started this session.")
    choice = args.get("choice")
    if not isinstance(choice, str) or not choice:
        raise ValueError("Choose a model to remove.")
    if not settings_operation_lock.acquire(blocking=False):
        raise ValueError("Wait for Settings to finish saving.")
    try:
        with model_download_status_lock:
            if any(entry.get("status") == "downloading" for entry in model_download_status.values()):
                raise ValueError("Wait for the current download to finish.")
            with state_lock:
                if recording or loading or transcribing:
                    raise ValueError("Wait for dictation to finish.")
            model_removal.remove(choice, SETTINGS)
            custom = SETTINGS["custom_models"]
            if settings.custom_model_source(choice, custom):
                updated = dict(SETTINGS, custom_models=[item for item in custom if item["name"] != choice])
                settings.save_settings(updated)
                SETTINGS = updated
            model_download_status.pop(choice, None)
    finally:
        settings_operation_lock.release()
    notify_state_changed()
    return {"removed": True}


def control_download_model(args: dict) -> dict:
    choice = str(args.get("choice", "")).strip() if isinstance(args, dict) else ""
    with model_download_status_lock:
        if type(args.get("amd", False)) is not bool:
            raise ValueError("Invalid AMD download option.")
        amd = args.get("amd", False)
        custom = SETTINGS.get("custom_models")
        starter = settings.is_starter_model(choice, custom)
        if amd and (choice not in whisper_vulkan.MODELS or settings.custom_model_source(choice, custom)
                    or not whisper_vulkan.runtime_available()):
            raise ValueError("This model does not have an AMD download.")
        if not (starter or amd or choice in tiny_asr.PACKS) and choice not in settings.model_choices(custom):
            raise ValueError("Unknown model choice.")
        if starter and settings._starter_metadata() is not None:
            raise ValueError("Starter English is included with the app.")
        if not amd and settings.is_turbo_model(choice, custom):
            raise ValueError("Turbo Q5 is a separately installed local add-on.")
        if model_download_status.get(choice, {}).get('status') == 'downloading':
            return {"choice": choice, "status": "downloading"}
        model_download_status[choice] = {"status": "downloading", "error": ""}

    def worker() -> None:
        try:
            if amd:
                whisper_vulkan.download(choice)
            elif starter:
                import starter_assets
                starter_assets.stage(settings.starter_model_dir(), download=True)
            else:
                # Admission and status are already owned by this worker.
                _download_model_for_choice(choice, custom_models=custom)
        except Exception as exc:
            log_exception("Model download failed from local bridge", exc)
            set_model_download_status(choice, "error", str(exc))
            return

        log(f"Model downloaded from local bridge: {choice}")
        set_model_download_status(choice, "idle")

    try:
        threading.Thread(target=worker, daemon=True).start()
    except RuntimeError as exc:
        set_model_download_status(choice, "error", str(exc))
        raise
    return {"choice": choice, "status": "downloading"}


def model_path_for_choice(choice: str, *, for_open: bool = False) -> str:
    custom = SETTINGS.get("custom_models")
    if (choice in whisper_vulkan.MODELS and not settings.custom_model_source(choice, custom)
            and whisper_vulkan.available(choice)
            and (SETTINGS.get("device_mode") == "amd" or not settings.model_is_available_locally(choice, custom_models=custom))):
        return str(whisper_vulkan.model_path(choice).parent)
    if choice in tiny_asr.PACKS and not settings.custom_model_source(choice, custom):
        folder = tiny_asr.model_dir(choice)
        if for_open and not folder.is_dir():
            raise ValueError("Download this TinyASR pack first.")
        return str(folder)
    if choice not in settings.model_choices(custom):
        raise ValueError("Unknown model choice.")
    if settings.is_starter_model(choice, custom) or settings.is_turbo_model(choice, custom):
        return str(settings.local_model_path(choice, custom))
    source = settings.custom_model_source(choice, custom)
    if source and not settings.is_hugging_face_repo_id(source):
        path = Path(source)
        if for_open and not path.is_dir():
            raise ValueError("Local model folder unavailable. Reconnect the drive or restore the folder.")
    else:
        path = settings.repo_cache_dir(settings.model_tier_to_repo(choice, custom))
        if for_open:
            path.mkdir(parents=True, exist_ok=True)
    return str(path)


def control_open_model_folder(args: dict) -> str:
    choice = str(args.get("choice", "")).strip() if isinstance(args, dict) else ""

    path = model_path_for_choice(choice, for_open=True)
    os.startfile(path)
    log(f"Model folder opened from local bridge: {path}")
    return path


def control_copy_model_path(args: dict) -> str:
    choice = str(args.get("choice", "")).strip() if isinstance(args, dict) else ""

    path = model_path_for_choice(choice)
    pyperclip.copy(path)
    log("Model path copied from local bridge.")
    return path


def control_add_custom_model(args: dict) -> dict:
    global SETTINGS

    name = str(args.get("name", "")).strip() if isinstance(args, dict) else ""
    source = str(args.get("source", "")).strip() if isinstance(args, dict) else ""
    if not name or not source:
        raise ValueError("Custom model name and source are required.")

    current_custom = list(SETTINGS.get("custom_models", []))
    normalized = settings.normalize_custom_models(
        current_custom + [{"name": name, "source": source}], registered=current_custom
    )
    if len(normalized) == len(current_custom):
        raise ValueError("Use a unique name and a valid Hugging Face repo ID or faster-whisper model folder.")

    control_set_settings({'settings': {'custom_models': normalized}})
    log(f"Custom model added from local bridge: {name}")
    return dict(SETTINGS)


class BubbleControlActions:
    def health(self):
        return control_health_data()

    def backend_owner(self):
        return backend_owner

    def shutdown_backend(self):
        return control_shutdown_backend()

    def shutdown_owned_backend(self, args: dict):
        return control_shutdown_owned_backend(args)

    def retry_resources(self):
        return control_retry_resources()

    def get_settings(self):
        return control_settings_data()

    def get_history(self):
        return control_history_data()

    def list_microphones(self, refresh=False):
        return control_list_microphones(refresh=refresh)

    def microphone_levels(self, args: dict):
        return control_microphone_levels(args)

    def delete_model(self, args: dict):
        return control_delete_model(args)

    def list_models(self, args: dict):
        return control_models_data(args)

    def get_state(self, *, include_transcript=True, after_revision=None):
        return control_state_data(include_transcript=include_transcript, after_revision=after_revision)

    def set_settings(self, args: dict):
        return control_set_settings(args)

    def recording_action(self, command: str):
        return control_schedule_recording_action(command)

    def clear_history(self, expected_revision=None):
        return control_clear_history(expected_revision)

    def export_history(self, args: dict):
        return control_export_history(args)

    def download_model(self, args: dict):
        return control_download_model(args)

    def open_model_folder(self, args: dict):
        return control_open_model_folder(args)

    def copy_model_path(self, args: dict):
        return control_copy_model_path(args)

    def add_custom_model(self, args: dict):
        return control_add_custom_model(args)

    def legacy_action(self, command: str) -> bool:
        if root is None:
            log(f"Control command rejected because root is not ready: {command}")
            return False

        if command == "toggle-record":
            if visual_shell_enabled(backend_owner):
                root.after(0, toggle_recording_from_shortcut)
            else:
                on_hotkey_toggle()
            return True
        if command == "show-history":
            root.after(0, show_history_panel)
            return True
        return False


def control_exception_logger(command: str, exc: BaseException) -> None:
    log_exception(f"JSON control command failed: {command}", exc)


def handle_control_command(command: str) -> str:
    # Never log raw request arguments, which can contain private paths/content.

    if (
        not command.lstrip().startswith(("{", "["))
        and command not in {"toggle-record", "show-history"}
    ):
        log("Unsupported legacy control command rejected.")
        return "error"

    router = ControlCommandRouter(
        BubbleControlActions(),
        exception_logger=control_exception_logger,
    )
    return router.handle(command)


def serve_control_client(client, slots) -> None:
    try:
        with client:
            client.settimeout(config.CONTROL_CLIENT_TIMEOUT_SECONDS)
            try:
                response = handle_control_command(read_control_command(client))
            except Exception as exc:
                response = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
            try:
                client.sendall(response.encode('utf-8') + b'\n')
            except OSError:
                pass
    finally:
        slots.release()


def control_server_loop(stop_event: threading.Event) -> None:
    slots = threading.BoundedSemaphore(8)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((config.CONTROL_HOST, config.CONTROL_PORT))
            server.listen(5)
            server.settimeout(0.5)
            log(f"Control server listening on {config.CONTROL_HOST}:{config.CONTROL_PORT}.")

            while not stop_event.is_set():
                try:
                    client, _address = server.accept()
                except socket.timeout:
                    continue

                if not slots.acquire(blocking=False):
                    client.close()
                    continue
                threading.Thread(target=serve_control_client, args=(client, slots), daemon=True).start()
    except Exception as exc:
        log_exception("Control server failed", exc)


def start_control_server() -> threading.Event:
    stop_event = threading.Event()
    thread = threading.Thread(
        target=control_server_loop,
        args=(stop_event,),
        daemon=True,
    )
    thread.start()
    return stop_event


# ---------------------------------------------------------------------
# Transcript history
# ---------------------------------------------------------------------

def load_transcript_history_entries(
    history_path: Path = config.TRANSCRIPT_HISTORY_FILE,
) -> List[TranscriptHistoryEntry]:
    with history_lock:
        try:
            data = persistence.read_json(history_path, list)
        except ValueError:
            return []

    if not isinstance(data, list):
        return []

    entries: List[TranscriptHistoryEntry] = []

    for item in data:
        if isinstance(item, str) and item.strip():
            entries.append(TranscriptHistoryEntry(text=item.strip()))
        elif isinstance(item, dict):
            text = item.get("text")
            created_at = item.get("created_at")

            if isinstance(text, str) and text.strip():
                entries.append(
                    TranscriptHistoryEntry(
                        text=text.strip(),
                        created_at=created_at if isinstance(created_at, str) else None,
                    )
                )

    return entries


def load_transcript_history(history_path: Path = config.TRANSCRIPT_HISTORY_FILE) -> List[str]:
    return [entry.text for entry in load_transcript_history_entries(history_path)]


def save_transcript_history(history: List[str], history_path: Path) -> None:
    with history_lock:
        persistence.atomic_write_json(history_path, history)


def save_transcript_history_entries(
    entries: List[TranscriptHistoryEntry],
    history_path: Path,
) -> None:
    with history_lock:
        data = [
            {"text": entry.text, "created_at": entry.created_at}
            for entry in entries
        ]
        persistence.atomic_write_json(history_path, data)


def add_transcript_to_history(
    text: str,
    history_path: Path = config.TRANSCRIPT_HISTORY_FILE,
    limit: int = config.TRANSCRIPT_HISTORY_LIMIT,
) -> List[str]:
    global history_revision
    cleaned = text.strip()
    with history_lock:
        entries = load_transcript_history_entries(history_path)
        if not cleaned:
            return [entry.text for entry in entries]
        entries.append(
            TranscriptHistoryEntry(
                text=cleaned,
                created_at=datetime.now().isoformat(timespec="seconds"),
            )
        )
        entries = entries[-limit:]
        save_transcript_history_entries(entries, history_path)
        history_revision += 1
    return [entry.text for entry in entries]


def history_items_for_display(
    history_path: Path = config.TRANSCRIPT_HISTORY_FILE,
    limit: int = config.TRANSCRIPT_HISTORY_LIMIT,
) -> List[str]:
    history = load_transcript_history(history_path)
    return list(reversed(history[-limit:]))


def quick_history_items_for_display(
    history_path: Path = config.TRANSCRIPT_HISTORY_FILE,
    limit: int = 3,
) -> List[TranscriptHistoryEntry]:
    entries = load_transcript_history_entries(history_path)
    return list(reversed(entries[-limit:]))


# ---------------------------------------------------------------------
# Text cleanup
# ---------------------------------------------------------------------

def capitalize_line_starts(text: str) -> str:
    chars = list(text)
    capitalize_next = True

    for index, char in enumerate(chars):
        if char == "\n":
            capitalize_next = True
            continue

        if capitalize_next and char.isalpha():
            chars[index] = char.upper()
            capitalize_next = False
        elif not char.isspace():
            capitalize_next = False

    return "".join(chars)


def clean_transcript_text(text: str, language: Optional[str] = "en", *, spoken_punctuation: bool = False) -> str:
    cleaned = text.strip()

    if not cleaned:
        return ""

    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    if not spoken_punctuation:
        return cleaned

    if language == "en":
        replacements = [
            (r"\bnew paragraph\b", "\n\n"),
            (r"\bnew line\b", "\n"),
            (r"\bquestion mark\b", "?"),
            (r"\bexclamation mark\b", "!"),
            (r"\bfull stop\b", "."),
            (r"\bperiod\b", "."),
            (r"\bcomma\b", ","),
        ]

        for pattern, replacement in replacements:
            cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"\s+([,.?!])", r"\1", cleaned)
    cleaned = re.sub(r"([,.?!])\1+", r"\1", cleaned)
    cleaned = re.sub(r"([,.?!])(?=[^\s\n])", r"\1 ", cleaned)
    cleaned = re.sub(r" *\n *", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ ]{2,}", " ", cleaned)
    cleaned = cleaned.strip()

    if language == "en":
        return capitalize_line_starts(cleaned)
    return cleaned


# ---------------------------------------------------------------------
# Runtime settings accessors
# ---------------------------------------------------------------------

def effective_model_name() -> str:
    return settings.model_tier_to_name(
        SETTINGS["model"],
        custom_models=SETTINGS.get("custom_models"),
    )


def effective_language() -> Optional[str]:
    language = SETTINGS["language"]
    return tiny_asr.DIALECTS.get(language) or settings.language_to_whisper_code(language)


def current_palette() -> dict:
    return settings.palette_for(SETTINGS["theme"])


def current_alpha() -> float:
    return SETTINGS["opacity"] / 100.0


def effective_device_mode() -> str:
    device_mode = SETTINGS.get("device_mode", settings.DEFAULT_SETTINGS["device_mode"])
    if device_mode in settings.DEVICE_MODE_CHOICES:
        return device_mode
    return "auto" if config.PREFER_CUDA else "cpu"


# ---------------------------------------------------------------------
# Model loading
# ---------------------------------------------------------------------

def make_model(values, device: str, compute_type: str, **options) -> WhisperModel:
    values = SETTINGS if values is None else values
    path = settings.local_model_path(values['model'], values.get('custom_models'))
    # Keep the control service usable while native libraries load, or if one fails.
    from faster_whisper import WhisperModel

    return WhisperModel(
        str(path), device=device, compute_type=compute_type,
        download_root=config.MODEL_DOWNLOAD_ROOT,
        local_files_only=config.LOCAL_FILES_ONLY,
        num_workers=config.MODEL_NUM_WORKERS,
        **options,
    )


def make_cuda_model(values=None) -> WhisperModel:
    return make_model(values, "cuda", config.CUDA_COMPUTE_TYPE)


def make_cpu_model(values=None) -> WhisperModel:
    threads = min(config.CPU_THREADS, os.cpu_count() or 1)
    return make_model(values, "cpu", config.CPU_COMPUTE_TYPE, cpu_threads=threads)


def warm_up_model(loaded_model: WhisperModel, values=None) -> None:
    """Exercise both native inference stages without decoding 30 seconds of padding."""
    from faster_whisper.tokenizer import Tokenizer

    language = settings.language_to_whisper_code((values or SETTINGS)["language"])
    tokenizer = Tokenizer(loaded_model.hf_tokenizer, loaded_model.model.is_multilingual,
                          task="transcribe", language=language or "en")
    features = loaded_model.feature_extractor(np.zeros(config.SAMPLE_RATE // 4, dtype=np.float32))
    encoded = loaded_model.encode(features)
    if language is None and loaded_model.model.is_multilingual:
        loaded_model.model.detect_language(encoded)
    prompt = tokenizer.sot_sequence
    loaded_model.model.generate(
        encoded, [prompt], beam_size=1, max_length=len(prompt) + 1,
        return_scores=True, return_no_speech_prob=True,
    )


def memory_exhausted(exc: Exception) -> bool:
    return isinstance(exc, MemoryError) or "out of memory" in str(exc).lower()


def detected_gpus():
    try:
        return graphics_vendors()
    except Exception as exc:
        # Keep CUDA discovery on machines where DXGI enumeration is unavailable.
        log(f"GPU detection unavailable ({type(exc).__name__}).")
        return None


def amd_weights(values):
    choice = values["model"]
    return (choice in whisper_vulkan.MODELS and not settings.custom_model_source(choice, values.get("custom_models"))
            and whisper_vulkan.available(choice) and whisper_vulkan.runtime_available())


def build_model(values: dict) -> tuple:
    settings.validate_model_language(values)
    choice, custom = values["model"], values.get("custom_models")
    if choice in tiny_asr.PACKS and not settings.custom_model_source(choice, custom):
        return tiny_asr.TinyASR(choice, values["language"]), "cpu"
    device_mode = values['device_mode']
    starter = settings.is_starter_model(choice, custom)
    turbo = settings.is_turbo_model(choice, custom)
    if device_mode == "auto":
        vendors = detected_gpus()
        nvidia = vendors is None or 0x10DE in vendors
        if vendors and 0x1002 in vendors and (starter or amd_weights(values)) and (
            starter or not nvidia or not settings.model_is_available_locally(choice, custom_models=custom)
        ):
            try:
                return build_model({**values, "device_mode": "amd"})
            except Exception as exc:
                if not settings.model_is_available_locally(choice, custom_models=custom) or (turbo and not nvidia):
                    raise
                log(f"AMD initialization failed ({type(exc).__name__}). Trying the standard model.")
        if not nvidia and not starter:
            if turbo:
                raise ValueError("Turbo Q5 needs NVIDIA or a downloaded AMD version on an AMD GPU.")
            device_mode = "cpu"
    amd = device_mode == 'amd'
    if starter:
        path = settings.local_model_path(values["model"], values.get("custom_models"))
        if amd:
            return StarterEnglish(path, threads=min(4, os.cpu_count() or 1), amd=True), "amd"
        return StarterEnglish(path, threads=min(4, os.cpu_count() or 1)), "cpu"
    if amd or turbo:
        if amd:
            from whisper_vulkan import Vulkan
            candidate = Vulkan(values["model"])
        else:
            candidate = Turbo()
        # Check the GPU kernels before committing a model switch.
        try:
            candidate.transcribe(np.zeros(config.SAMPLE_RATE // 4, dtype=np.float32), "en", warmup=True)
        except Exception:
            candidate.close()
            raise
        return candidate, "amd" if amd else "cuda"
    log(f"Loading model on device mode {device_mode}")

    if device_mode in {"auto", "cuda"}:
        try:
            log(f"Trying CUDA {config.CUDA_COMPUTE_TYPE}...")
            loaded_model = make_cuda_model(values)
            warm_up_model(loaded_model, values)
            log("Model loaded and warmed up on CUDA.")
            return loaded_model, 'cuda'
        except Exception as exc:
            if device_mode == "cuda":
                log_exception("CUDA model load failed and CPU fallback is disabled", exc)
                raise
            low_memory = memory_exhausted(exc)
            log_exception("CUDA model failed", exc)
            loaded_model = None  # Release the failed GPU candidate before loading CPU weights.
        if low_memory:
            try:
                log("CUDA memory exhausted. Trying smaller int8_float16 weights.")
                loaded_model = make_model(values, "cuda", "int8_float16")
                warm_up_model(loaded_model, values)
                return loaded_model, 'cuda'
            except Exception as exc:
                loaded_model = None
                log_exception("Reduced-memory CUDA failed; falling back to CPU", exc)

    log(f"Using CPU {config.CPU_COMPUTE_TYPE}.")
    loaded_model = make_cpu_model(values)
    warm_up_model(loaded_model, values)
    log("Model loaded and warmed up on CPU.")
    return loaded_model, 'cpu'


def load_model() -> WhisperModel | StarterEnglish | Turbo:
    global active_device
    loaded_model, device = build_model(dict(SETTINGS))
    active_device = device
    return loaded_model


# ---------------------------------------------------------------------
# Bubble UI helpers
# ---------------------------------------------------------------------

def bubble_icon_for_state(text: str) -> str:
    if text == config.READY_LABEL:
        return "play"
    if text == config.RECORDING_LABEL:
        return "stop"
    if text == config.TRANSCRIBING_LABEL:
        return "ellipsis"
    if text == config.PASTE_READY_LABEL:
        return "paste"
    if text == config.PASTED_LABEL:
        return "check"
    return "text"


def lighten_color(hex_color: str, amount: float = 0.18) -> str:
    try:
        r = int(hex_color[1:3], 16)
        g = int(hex_color[3:5], 16)
        b = int(hex_color[5:7], 16)
    except (ValueError, IndexError):
        return hex_color

    r = int(r + (255 - r) * amount)
    g = int(g + (255 - g) * amount)
    b = int(b + (255 - b) * amount)
    return f"#{r:02x}{g:02x}{b:02x}"


_glyph_photo_cache: dict = {}


def glyph_photo(name: str, color: str, size: int):
    key = (name, color, size)
    photo = _glyph_photo_cache.get(key)
    if photo is None:
        from PIL import ImageTk

        image = icons.render_glyph(name, color, size)
        photo = ImageTk.PhotoImage(image)
        _glyph_photo_cache[key] = photo
    return photo


def draw_bubble_state(canvas: tk.Canvas, text: str, bg: str) -> None:
    # Vector fallback only. The smooth, halo-free bubble is drawn by the layered
    # window (render_layered_bubble); this path runs when that is unavailable.
    canvas.delete("all")
    size = config.BUBBLE_SIZE
    icon = bubble_icon_for_state(text)
    cx = size / 2

    canvas.create_oval(1, 1, size - 1, size - 1, fill=bg, outline=bg)
    canvas.create_oval(1, 1, size - 1, size - 1, outline=lighten_color(bg), width=1)

    if icon == "play":
        canvas.create_polygon(13, 10, 13, 22, 23, 16, fill="white", outline="")
    elif icon == "stop":
        canvas.create_rectangle(12, 12, 20, 20, fill="white", outline="")
    elif icon == "ellipsis":
        for x in (11, 16, 21):
            canvas.create_oval(x - 1.5, 14.5, x + 1.5, 17.5, fill="white", outline="")
    elif icon == "paste":
        # Downward arrow into a tray: "click a field to drop the text".
        canvas.create_line(cx, 8, cx, 18, fill="white", width=2, capstyle="round")
        canvas.create_line(cx - 4, 14, cx, 18, fill="white", width=2, capstyle="round", joinstyle="round")
        canvas.create_line(cx + 4, 14, cx, 18, fill="white", width=2, capstyle="round", joinstyle="round")
        canvas.create_line(cx - 5, 23, cx + 5, 23, fill="white", width=2, capstyle="round")
    elif icon == "check":
        canvas.create_line(9, 16, 14, 21, 23, 11, fill="white", width=2, capstyle="round", joinstyle="round")
    elif text == config.ERROR_LABEL:
        # Clean exclamation glyph (calmer than a bold red "!").
        canvas.create_line(cx, 9, cx, 18, fill="white", width=2, capstyle="round")
        canvas.create_oval(cx - 1.3, 21, cx + 1.3, 23.6, fill="white", outline="")
    else:
        canvas.create_text(
            size // 2,
            size // 2,
            anchor="center",
            fill="white",
            font=(config.BUBBLE_FONT_FAMILY, config.BUBBLE_FONT_SIZE, config.BUBBLE_FONT_WEIGHT),
            text=text,
        )


def set_bubble(text: str, bg: str) -> None:
    global current_bubble_text, current_bubble_bg

    notify_state_changed()
    if root is None or not visual_shell_enabled(backend_owner):
        return

    if config.DEBUG_LOG_BUBBLE_STATES:
        log(f"Bubble state requested: text={text} bg={bg}")

    current_bubble_text = text
    current_bubble_bg = bg

    def update() -> None:
        if bubble_layered:
            render_layered_bubble(root, text, bg)
        elif bubble is not None:
            draw_bubble_state(bubble, text, bg)
        update_tray_state(tray_state_from_bubble(text, bg))

    root.after(0, update)


def should_quit_from_left_hold(
    hold_seconds: float,
    moved: bool,
    still_pressed: bool,
) -> bool:
    return (
        still_pressed
        and not moved
        and hold_seconds >= config.LEFT_HOLD_QUIT_SECONDS
    )


def recording_stop_diagnostic_summary(
    session_id: int,
    stop_reason: str,
    duration_seconds: float,
    chunks_captured: int,
    callback_chunks: int,
    callback_frames: int,
    first_audio_delay: Optional[float],
    last_audio_age: Optional[float],
    status_events: Sequence[str],
) -> str:
    if chunks_captured == 0 and duration_seconds < config.BUBBLE_GLOBAL_CLICK_IGNORE_SECONDS:
        diagnosis = "likely-immediate-stop"
    elif chunks_captured == 0 and callback_chunks == 0:
        diagnosis = "stream-delivered-no-callbacks"
    elif chunks_captured == 0:
        diagnosis = "callbacks-seen-but-no-chunks-copied"
    else:
        diagnosis = "audio-captured"

    first_delay = "none" if first_audio_delay is None else f"{first_audio_delay:.3f}s"
    last_age = "none" if last_audio_age is None else f"{last_audio_age:.3f}s"
    statuses = "none" if not status_events else " | ".join(status_events[-5:])

    return (
        f"Recording stop diagnostics: session={session_id} reason={stop_reason} "
        f"duration={duration_seconds:.2f}s chunks={chunks_captured} "
        f"callback_chunks={callback_chunks} callback_frames={callback_frames} "
        f"first_audio_delay={first_delay} last_audio_age={last_age} "
        f"status_events={statuses} diagnosis={diagnosis}"
    )


# ---------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------

def _stream_time() -> Optional[float]:
    # PortAudio stream time and inputBufferAdcTime share a clock. Wall time does not.
    try:
        value = audio_stream.time
        return value if isinstance(value, (int, float)) and math.isfinite(value) and value > 0 else None
    except Exception:
        return None


def audio_callback(indata, frames, time_info, status) -> None:
    global recording_callback_chunks, recording_callback_frames
    global recording_first_audio_monotonic, recording_last_audio_monotonic
    global recording_adc_start, recording_adc_end, pending_tail

    meters.feed(indata)
    if not recording and pending_tail is None:
        return

    with state_lock:
        adc = getattr(time_info, "inputBufferAdcTime", 0)
        now = getattr(time_info, "currentTime", 0)
        timed = 0 < adc < now and frames - 1 <= (now - adc) * config.SAMPLE_RATE <= config.SAMPLE_RATE // 4
        if not recording:
            # Only accept contiguous driver packets captured before Stop.
            if pending_tail is not None:
                cutoff, chunks, done = pending_tail
                if timed and not status and abs(adc - recording_adc_end) * config.SAMPLE_RATE < 0.5:
                    remaining = round((cutoff - adc) * config.SAMPLE_RATE)
                    if remaining > 0:
                        chunks.append(indata[:remaining].copy())
                    if remaining > frames:
                        recording_adc_end = adc + frames / config.SAMPLE_RATE
                        return
                pending_tail = None
                done.set()
            return
        if timed and not audio_chunks and recording_adc_start is not None and abs(now - recording_adc_start) > 0.25:
            # Some drivers report unrelated clocks. Fall back to whole packets.
            recording_adc_start = None
        recording_adc_end = adc + frames / config.SAMPLE_RATE if timed and not status else None
        if timed and not audio_chunks and recording_adc_start is not None and adc < recording_adc_start:
            skip = round((recording_adc_start - adc) * config.SAMPLE_RATE)
            if skip >= frames:
                return
            indata = indata[skip:]
            frames -= skip
        audio_chunks.append(indata.copy())
        recording_callback_chunks += 1
        recording_callback_frames += frames
        recording_last_audio_monotonic = time.monotonic()
        if recording_first_audio_monotonic is None:
            recording_first_audio_monotonic = recording_last_audio_monotonic

        # Flush bounded diagnostics on stop, never from PortAudio's callback.
        if len(recording_status_events) < 20:
            if status:
                recording_status_events.append(str(status))
            elif config.DEBUG_LOG_AUDIO_FIRST_CALLBACK and recording_callback_chunks == 1:
                recording_status_events.append(f"first chunk: frames={frames}")
            elif (config.DEBUG_LOG_AUDIO_EVERY_N_CALLBACKS > 0
                  and recording_callback_chunks % config.DEBUG_LOG_AUDIO_EVERY_N_CALLBACKS == 0):
                recording_status_events.append(f"heartbeat: frames={frames} callback_chunks={recording_callback_chunks}")


def prepare_speech(audio: np.ndarray) -> Optional[np.ndarray]:
    """Leave normal recordings alone and check faint speech before discarding it."""
    if audio.size == 0:
        return None

    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    # Accumulate in double precision without allocating a second recording.
    energy = np.einsum("i,i->", samples, samples, dtype=np.float64)
    rms = math.sqrt(energy / samples.size)
    log(f"Audio RMS: {rms:.6f}")

    if not math.isfinite(rms) or rms < 1 / 32768:
        return None
    if rms >= config.MIN_AUDIO_RMS:
        return samples

    # Low microphone gain and pauses can put clear speech under the RMS floor.
    # Only this path loads the bundled detector. Check bounded windows and
    # keep the entire recording, including pauses, if we find any speech.
    from faster_whisper.vad import get_speech_timestamps

    peak = max(abs(float(samples.min())), abs(float(samples.max())))
    gain = np.float32(min(0.03 / rms, 0.95 / peak))
    window = config.SAMPLE_RATE * 15
    overlap = config.SAMPLE_RATE // 2
    for offset in range(0, samples.size, window):
        block = samples[max(0, offset - overlap):offset + window] * gain
        if get_speech_timestamps(block, min_speech_duration_ms=100, min_silence_duration_ms=150):
            return block if block.size == samples.size else samples * gain
    return None


def transcribe_audio(audio: np.ndarray, *, diagnostics=None) -> str:
    global model, active_device
    if model is None:
        raise RuntimeError("Model is not loaded.")

    if audio.size == 0:
        return ""

    audio = np.asarray(audio, dtype=np.float32).reshape(-1)

    duration_seconds = len(audio) / config.SAMPLE_RATE
    log(f"Audio duration: {duration_seconds:.2f} seconds")

    if duration_seconds < config.MIN_AUDIO_SECONDS:
        log("Audio too short; ignoring.")
        return ""

    current = model
    if isinstance(current, StarterEnglish):
        return current.transcribe(audio, prepare_speech, log=log, diagnostics=diagnostics)
    audio = prepare_speech(audio)
    if audio is None:
        log("Audio too quiet; ignoring.")
        return ""

    if isinstance(current, Turbo):
        try:
            return current.transcribe(audio, effective_language())
        except RuntimeError:
            with state_lock:
                if model is current:
                    model, active_device = None, "unknown"
            raise

    try:
        return decode_transcript(current, audio)
    except (RuntimeError, MemoryError) as exc:
        if active_device != "cuda" or effective_device_mode() != "auto" or not memory_exhausted(exc):
            raise
        log_exception("CUDA memory exhausted during transcription. Retrying this recording on CPU", exc)

    # Full speech can need more workspace than the startup probe. Retry the
    # entire clip, including any segments already yielded before the failure.
    candidate = make_cpu_model(dict(SETTINGS))
    text = decode_transcript(candidate, audio)
    with state_lock:
        if model is current and effective_device_mode() == "auto" and not shutting_down:
            model, active_device = candidate, "cpu"
    return text


def with_shared_first_window(loaded_model: WhisperModel) -> WhisperModel:
    """Share the first encoder pass between detection and decoding for this call only."""
    from faster_whisper.audio import pad_or_trim

    # A shallow copy shares the native model. Keep both the temporary hooks and
    # their encoder output local to one transcription, including lazy segments.
    decoder = copy(loaded_model)
    first = None

    def detect_language(*, features, **options):
        nonlocal first
        # faster-whisper 1.2.1 excludes the final analysis frame when decoding.
        window = pad_or_trim(features[..., :-1])
        encoded = loaded_model.encode(window)
        first = (window, encoded)
        scores = loaded_model.model.detect_language(encoded)[0]
        token, probability = scores[0]
        # For uncertain short speech keep the original detector's extra frame.
        if probability < 0.95 and features.shape[-1] <= window.shape[-1]:
            return loaded_model.detect_language(features=features, **options)
        return token[2:-2], probability, [(t[2:-2], p) for t, p in scores]

    def encode(window):
        nonlocal first
        cached, first = first, None
        if cached is not None and np.array_equal(window, cached[0]):
            return cached[1]
        return loaded_model.encode(window)

    decoder.detect_language = detect_language
    decoder.encode = encode
    return decoder


def decode_transcript(loaded_model: WhisperModel, audio: np.ndarray) -> str:
    language = effective_language()
    if language is None and loaded_model.model.is_multilingual:
        loaded_model = with_shared_first_window(loaded_model)
    segments, _info = loaded_model.transcribe(
        audio,
        language=language,
        task="transcribe",
        beam_size=1,
        best_of=1,
        vad_filter=False,
        condition_on_previous_text=False,
        temperature=0.0,
    )

    parts: List[str] = []

    for segment in segments:
        text = segment.text.strip()
        if text:
            parts.append(text)

    return " ".join(parts).strip()


# ---------------------------------------------------------------------
# Recording flow
# ---------------------------------------------------------------------

def start_recording(source: str = "unknown") -> bool:
    global recording, audio_chunks, waiting_for_target_click, no_speech
    global speech_unrecognized
    global paste_after_transcription, pending_clipboard_sequence, pending_clipboard_retry
    global recording_session_counter, current_recording_session_id
    global recording_started_monotonic, recording_callback_chunks
    global recording_callback_frames, recording_first_audio_monotonic
    global recording_last_audio_monotonic, recording_status_events
    global recording_adc_start, recording_adc_end, operation_error

    with state_lock:
        if dictation_paused or recording or transcribing or loading or shutting_down:
            return False
        if not model_ready() or not microphone_active():
            operation_error = operation_error or "Recording is unavailable. Check the model and microphone, then retry initialization."
            return False

        recording_session_counter += 1
        current_recording_session_id = recording_session_counter
        recording_started_monotonic = time.monotonic()
        recording_adc_start = _stream_time()
        recording_adc_end = None
        recording_callback_chunks = 0
        recording_callback_frames = 0
        recording_first_audio_monotonic = None
        recording_last_audio_monotonic = None
        recording_status_events = []
        audio_chunks = []
        operation_error = ""
        no_speech = False
        speech_unrecognized = False
        waiting_for_target_click = False
        paste_after_transcription = None
        pending_clipboard_sequence = None
        pending_clipboard_retry = False
        recording = True
        session_id = current_recording_session_id

    set_bubble(config.RECORDING_LABEL, config.RECORDING_BG)
    log(f"Recording started. session={session_id} source={source}")
    return True


def stop_recording(reason: str = "unknown") -> None:
    global recording, transcribing, audio_chunks, audio_stream, operation_error, pending_tail

    with state_lock:
        if not recording:
            return

        recording = False
        transcribing = True
        chunks, audio_chunks = audio_chunks, []
        if chunks and recording_adc_end is not None and recording_adc_start is not None:
            cutoff = _stream_time()
            if cutoff is not None and 0 < round((cutoff - recording_adc_end) * config.SAMPLE_RATE) <= config.SAMPLE_RATE // 50:
                pending_tail = (cutoff, chunks, threading.Event())
        session_id = current_recording_session_id
        started_at = recording_started_monotonic
        callback_chunks = recording_callback_chunks
        callback_frames = recording_callback_frames
        first_audio_at = recording_first_audio_monotonic
        last_audio_at = recording_last_audio_monotonic
        statuses = list(recording_status_events)

    stopped_at = time.monotonic()
    duration_seconds = 0.0 if started_at is None else stopped_at - started_at
    first_audio_delay = None if started_at is None or first_audio_at is None else first_audio_at - started_at
    last_audio_age = None if last_audio_at is None else stopped_at - last_audio_at

    summary = recording_stop_diagnostic_summary(
        session_id=session_id,
        stop_reason=reason,
        duration_seconds=duration_seconds,
        chunks_captured=len(chunks),
        callback_chunks=callback_chunks,
        callback_frames=callback_frames,
        first_audio_delay=first_audio_delay,
        last_audio_age=last_audio_age,
        status_events=statuses,
    )

    if not chunks and duration_seconds >= config.MIN_AUDIO_SECONDS:
        with state_lock:
            stream, audio_stream = audio_stream, None
        if stream is not None:
            _close_microphone(stream)
        with state_lock:
            transcribing = False
            operation_error = "No audio received from the microphone. Check the input device and retry recording resources."
        set_bubble(config.ERROR_LABEL, config.ERROR_BG)
    else:
        set_bubble(config.TRANSCRIBING_LABEL, config.TRANSCRIBING_BG)
        try:
            threading.Thread(target=process_recording, args=(chunks, session_id), daemon=True).start()
        except RuntimeError as exc:
            # Keep the recording if Windows cannot allocate another worker.
            log_exception("Processing on the current thread after worker startup failed", exc)
            process_recording(chunks, session_id, allow_paste=False)
    log(summary)


def process_recording(chunks: List[np.ndarray], session_id: int, *, allow_paste: bool = True) -> None:
    global transcribing, latest_transcript, latest_transcript_at, waiting_for_target_click, no_speech
    global speech_unrecognized, pending_tail
    global paste_after_transcription, operation_error, history_write_error, pending_clipboard_sequence
    global pending_clipboard_retry
    initial = None
    with state_lock:
        if current_recording_session_id != session_id:
            chunks.clear()
            return
        tail = pending_tail
        if chunks and allow_paste and not paste_after_transcription:
            initial = paste_after_transcription = PasteTarget(session_id)
    if initial and config.AUTO_PASTE_WHEN_EDITABLE:
        start_target_lookup(initial)
    diagnostics = {}
    try:
        if tail is not None and not tail[2].wait(timeout=0.020):
            with state_lock:
                if pending_tail is tail:
                    pending_tail = None
        if chunks:
            audio = np.concatenate(chunks, axis=0)
            chunks.clear()
            text = transcribe_audio(audio, diagnostics=diagnostics)
            del audio
        else:
            text = ''
        if config.ENABLE_TEXT_CLEANUP:
            text = clean_transcript_text(text, language=effective_language(),
                                         spoken_punctuation=config.INTERPRET_SPOKEN_PUNCTUATION)
    except Exception as exc:
        log_exception("Transcription failed", exc)
        with state_lock:
            if current_recording_session_id != session_id:
                return
            transcribing = False
            waiting_for_target_click = False
            paste_after_transcription = None
            operation_error = f"Transcription failed: {exc}"
        set_bubble(config.ERROR_LABEL, config.ERROR_BG)
        return
    finally:
        chunks.clear()

    # A newer copy from History must win, even if it happens as soon as the result appears.
    before = clipboard_sequence() if text else None
    # Serialize publication and append with Clear, without holding the audio lock during I/O.
    with history_lock:
        with state_lock:
            if current_recording_session_id != session_id:
                return
            transcribing = False
            no_speech = not text
            speech_unrecognized = not text and diagnostics.get("speech_detected", False)
            if not text or not allow_paste:
                paste_after_transcription = None
            waiting_for_target_click = False
            if text:
                latest_transcript = text
                latest_transcript_at = datetime.now().isoformat(timespec="seconds")
        if text and config.SAVE_TRANSCRIPT_HISTORY:
            try:
                add_transcript_to_history(text)
                history_write_error = ""
            except Exception as exc:
                history_write_error = f"History could not be saved. {exc}"

    if not text:
        set_bubble(config.EMPTY_LABEL, config.EMPTY_BG)
        if visual_shell_enabled(backend_owner):
            time.sleep(config.EMPTY_STATE_SECONDS)
            reset_bubble_if_current(session_id)
        return

    notify_state_changed()
    with state_lock:
        if shutting_down or current_recording_session_id != session_id:
            return
    try:
        sequence = copy_transcript_for_paste(text) if before == clipboard_sequence() else 0
    except Exception:
        sequence = None
    with state_lock:
        if shutting_down or current_recording_session_id != session_id:
            return
        pending_clipboard_retry = sequence is None
        pending_clipboard_sequence = before if pending_clipboard_retry else sequence
        waiting_for_target_click = sequence != 0
        selected = paste_after_transcription
        # A click made during inference can retry a busy clipboard on that same field.
        if sequence == 0 or (sequence is None and selected and selected.click_point is None):
            selected = paste_after_transcription = None
        if sequence is None:
            operation_error = CLIPBOARD_ERROR
    if sequence == 0:
        reset_bubble_if_current(session_id)
        return
    set_bubble(config.PASTE_READY_LABEL, config.PASTE_READY_BG)
    if selected and selected.identity is not None:
        paste_after_target_click(request=selected)


def reset_bubble_if_current(session_id: int) -> None:
    with state_lock:
        if current_recording_session_id != session_id or recording or transcribing or waiting_for_target_click:
            return
    set_bubble(config.READY_LABEL, config.READY_BG)


# ---------------------------------------------------------------------
# History panel
# ---------------------------------------------------------------------

def preview_text(text: str, limit: int = 64) -> str:
    preview = " ".join(text.split())

    if len(preview) <= limit:
        return preview

    return preview[: limit - 1].rstrip() + "..."


def truncate_text_to_pixel_width(
    text: str,
    max_width: int,
    measure: Callable[[str], int],
    ellipsis: str = "...",
) -> str:
    preview = " ".join(text.split())

    if not preview or max_width <= 0:
        return ""

    if measure(preview) <= max_width:
        return preview

    if measure(ellipsis) > max_width:
        return ""

    low = 0
    high = len(preview)
    best = ""

    while low <= high:
        mid = (low + high) // 2
        candidate = preview[:mid].rstrip() + ellipsis

        if measure(candidate) <= max_width:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1

    prefix = best[:-len(ellipsis)].rstrip() if best.endswith(ellipsis) else best
    if " " in prefix:
        word_prefix = prefix.rsplit(" ", 1)[0].rstrip()
        if len(word_prefix) >= max(1, int(len(prefix) * 0.7)):
            best = word_prefix + ellipsis

    return best


def wrap_text_to_pixel_lines(
    text: str,
    max_lines: int,
    max_width: int,
    measure: Callable[[str], int],
    ellipsis: str = "...",
) -> List[str]:
    words = " ".join(text.split()).split()
    if not words or max_lines <= 0 or max_width <= 0:
        return []

    lines: List[str] = []
    current = ""
    index = 0

    while index < len(words) and len(lines) < max_lines:
        word = words[index]
        candidate = word if not current else f"{current} {word}"

        if measure(candidate) <= max_width:
            current = candidate
            index += 1
            continue

        if current:
            lines.append(current)
            current = ""
            continue

        lines.append(
            truncate_text_to_pixel_width(
                word,
                max_width=max_width,
                measure=measure,
                ellipsis=ellipsis,
            )
        )
        index += 1

    if current and len(lines) < max_lines:
        lines.append(current)

    if index < len(words) and lines:
        lines[-1] = truncate_text_to_pixel_width(
            f"{lines[-1]} {' '.join(words[index:])}",
            max_width=max_width,
            measure=measure,
            ellipsis=ellipsis,
        )

    return lines


def quick_history_preview_lines(
    text: str,
    max_lines: int = 2,
    max_line_chars: int = 34,
) -> List[str]:
    words = " ".join(text.split()).split()
    if not words or max_lines <= 0 or max_line_chars <= 3:
        return []

    lines: List[str] = []
    current = ""
    word_index = 0
    truncated = False

    while word_index < len(words):
        word = words[word_index]

        if len(word) > max_line_chars:
            if current:
                lines.append(current)
                current = ""
                if len(lines) >= max_lines:
                    truncated = True
                    break

            lines.append(word[: max_line_chars - 3].rstrip() + "...")
            word_index += 1
            truncated = word_index < len(words)
            break

        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= max_line_chars:
            current = candidate
            word_index += 1
            continue

        lines.append(current)
        current = ""
        if len(lines) >= max_lines:
            truncated = True
            break

    if current and len(lines) < max_lines:
        lines.append(current)

    if word_index < len(words):
        truncated = True

    if truncated and lines and not lines[-1].endswith("..."):
        suffix_budget = max_line_chars - 3
        lines[-1] = lines[-1][:suffix_budget].rstrip() + "..."

    return lines[:max_lines]


def copy_history_text(text: str, *, close_popover: bool = False) -> None:
    session_id, revision = current_recording_session_id, history_revision
    popover = quick_history_popover if close_popover else None

    def finish(copied: bool) -> None:
        if copied and popover is not None and popover is quick_history_popover:
            close_quick_history_popover()
        if recording or transcribing or not delivery_is_current(session_id, revision):
            return
        if copied:
            set_bubble(config.PASTED_LABEL, config.PASTED_BG)
        else:
            set_bubble(config.ERROR_LABEL, config.ERROR_BG)

    def copy() -> None:
        if not delivery_is_current(session_id, revision):
            return
        try:
            pyperclip.copy(text)
        except Exception:
            log("Clipboard unavailable. History entry retained.")
            schedule_on_tk(lambda: finish(False))
        else:
            log("History transcript copied.")
            schedule_on_tk(lambda: finish(True))

    threading.Thread(target=copy, daemon=True).start()


def paste_history_text(text: str, *, delay_ms: int = 0) -> None:
    session_id, revision = current_recording_session_id, history_revision

    def paste() -> None:
        if not delivery_is_current(session_id, revision):
            return
        try:
            sequence = copy_transcript_for_paste(text)
        except Exception:
            log("Clipboard unavailable. History entry retained.")
            set_bubble(config.ERROR_LABEL, config.ERROR_BG)
            return
        if sequence:
            paste_text_to_active_target(text, session_id=session_id, revision=revision, sequence=sequence)

    worker = threading.Thread(target=paste, daemon=True)
    if delay_ms and root is not None:
        root.after(delay_ms, worker.start)
    else:
        worker.start()


def history_panel_layout() -> dict:
    return {
        "preview_width_chars": 48,
        "copy_icon_size": 18,
        "action_count": 1,
        "row_pad_x": 12,
        "row_pad_y": 5,
    }


def make_icon_button(
    parent,
    palette,
    icon_name: str,
    command,
    size: int = 34,
    icon_size: int = 17,
):
    button = tk.Button(
        parent,
        text="",
        width=size,
        height=size,
        bd=0,
        relief="flat",
        bg=palette["button_bg"],
        activebackground=palette["button_hover"],
        cursor="hand2",
        command=command,
    )

    if icons.PIL_AVAILABLE:
        try:
            photo = glyph_photo(icon_name, palette["text"], icon_size)
            button.configure(image=photo)
            button.image = photo
        except Exception as exc:
            log_exception("Icon button glyph failed", exc)
            button.configure(text=icon_name[:1].upper(), fg=palette["text"])
    else:
        button.configure(text=icon_name[:1].upper(), fg=palette["text"])

    return button


def show_history_panel() -> None:
    global history_panel

    show_bubble_window()

    if root is None:
        return

    if history_panel is not None and history_panel.winfo_exists():
        history_panel.lift()
        return

    palette = current_palette()

    panel = tk.Toplevel(root)
    history_panel = panel
    panel.title("Local Dictation History")
    panel.attributes("-topmost", True)
    panel.resizable(False, False)
    panel.geometry("+80+260")
    panel.configure(bg=palette["panel_bg"])
    try:
        panel.attributes("-alpha", current_alpha())
    except tk.TclError:
        pass

    layout = history_panel_layout()

    header = tk.Label(
        panel,
        text="Last 5",
        anchor="w",
        padx=layout["row_pad_x"],
        pady=8,
        bg=palette["panel_bg"],
        fg=palette["text"],
        font=(config.BUBBLE_FONT_FAMILY, 9, "bold"),
    )
    header.grid(row=0, column=0, columnspan=2, sticky="ew")

    items = history_items_for_display()

    if not items:
        empty = tk.Label(
            panel,
            text="No transcripts yet",
            padx=8,
            pady=8,
            anchor="w",
            bg=palette["panel_bg"],
            fg=palette["muted_text"],
        )
        empty.grid(row=1, column=0, columnspan=2, sticky="ew")
    else:
        for row, text in enumerate(items, start=1):
            label = tk.Label(
                panel,
                text=preview_text(text),
                width=layout["preview_width_chars"],
                anchor="w",
                padx=layout["row_pad_x"],
                pady=layout["row_pad_y"],
                bg=palette["panel_bg"],
                fg=palette["text"],
            )
            label.grid(row=row, column=0, sticky="w")

            copy_button = make_icon_button(
                panel,
                palette,
                "copy",
                lambda value=text: copy_history_text(value),
                size=32,
                icon_size=layout["copy_icon_size"],
            )
            copy_button.grid(row=row, column=1, padx=(2, 10), pady=4)

    close_button = tk.Button(
        panel,
        text="Close",
        bg=palette["button_bg"],
        fg=palette["text"],
        activebackground=palette["button_hover"],
        relief="flat",
        command=panel.destroy,
    )
    close_button.grid(row=6, column=0, columnspan=2, sticky="ew", padx=10, pady=8)

    panel.protocol("WM_DELETE_WINDOW", panel.destroy)


def close_quick_history_popover() -> None:
    global quick_history_popover

    if quick_history_popover is not None and quick_history_popover.winfo_exists():
        quick_history_popover.destroy()

    quick_history_popover = None


def draw_round_rect(
    canvas: tk.Canvas,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    radius: int,
    **kwargs,
) -> None:
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    canvas.create_polygon(points, smooth=True, **kwargs)


def draw_quick_canvas_button(
    canvas: tk.Canvas,
    x: int,
    y: int,
    width: int,
    height: int,
    text: str,
    command,
    tag: str,
    fill: str,
    hover_fill: str,
    outline: str,
    font_size: int = 12,
    text_color: str = config.QUICK_HISTORY_TEXT,
) -> None:
    bg_tag = f"{tag}-bg"

    draw_round_rect(
        canvas,
        x,
        y,
        x + width,
        y + height,
        radius=7,
        fill=fill,
        outline=outline,
        width=1,
        tags=(tag, bg_tag),
    )
    canvas.create_text(
        x + width // 2,
        y + height // 2,
        anchor="center",
        fill=text_color,
        font=(config.BUBBLE_FONT_FAMILY, font_size),
        text=text,
        tags=(tag,),
    )
    canvas.tag_bind(tag, "<Button-1>", lambda _event: command())
    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.itemconfigure(bg_tag, fill=hover_fill))
    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.itemconfigure(bg_tag, fill=fill))


def draw_quick_icon_button(
    canvas: tk.Canvas,
    x: int,
    y: int,
    width: int,
    height: int,
    icon_name: str,
    command,
    tag: str,
    fill: str,
    hover_fill: str,
    outline: str,
    text_color: str = config.QUICK_HISTORY_TEXT,
    icon_size: int = 18,
    radius: int = 9,
) -> None:
    bg_tag = f"{tag}-bg"
    draw_round_rect(
        canvas,
        x,
        y,
        x + width,
        y + height,
        radius=radius,
        fill=fill,
        outline=outline,
        width=1,
        tags=(tag, bg_tag),
    )

    icon_x = x + width // 2
    icon_y = y + height // 2
    rendered = False
    if icons.PIL_AVAILABLE:
        try:
            photo = glyph_photo(icon_name, text_color, icon_size)
            canvas.create_image(icon_x, icon_y, image=photo, tags=(tag,))
            if not hasattr(canvas, "_glyph_photos"):
                canvas._glyph_photos = []
            canvas._glyph_photos.append(photo)
            rendered = True
        except Exception as exc:
            log_exception("Quick action glyph render failed; using vector", exc)

    if not rendered:
        _draw_footer_icon_vector(canvas, icon_name, icon_x, icon_y, text_color, tag)

    canvas.tag_bind(tag, "<Button-1>", lambda _event: command())
    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.itemconfigure(bg_tag, fill=hover_fill))
    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.itemconfigure(bg_tag, fill=fill))


def draw_quick_text_button(
    canvas: tk.Canvas,
    x: int,
    y: int,
    text: str,
    command,
    tag: str,
    text_color: str = config.QUICK_HISTORY_TEXT,
) -> None:
    canvas.create_text(
        x,
        y,
        anchor="nw",
        fill=text_color,
        font=(config.BUBBLE_FONT_FAMILY, 12),
        text=text,
        tags=(tag,),
    )
    canvas.tag_bind(tag, "<Button-1>", lambda _event: command())
    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.configure(cursor=""))


def _draw_footer_icon_vector(canvas, icon, icon_x, icon_center_y, text_color, tag) -> None:
    if icon == "history":
        canvas.create_oval(icon_x - 10, icon_center_y - 10, icon_x + 10, icon_center_y + 10,
                           outline=text_color, width=1, tags=(tag,))
        canvas.create_line(icon_x, icon_center_y, icon_x, icon_center_y - 6, fill=text_color, width=1, tags=(tag,))
        canvas.create_line(icon_x, icon_center_y, icon_x + 5, icon_center_y + 4, fill=text_color, width=1, tags=(tag,))
        canvas.create_line(icon_x - 14, icon_center_y - 2, icon_x - 9, icon_center_y - 7, fill=text_color, width=1, tags=(tag,))
    elif icon == "settings":
        canvas.create_oval(icon_x - 9, icon_center_y - 9, icon_x + 9, icon_center_y + 9, outline=text_color, width=1, tags=(tag,))
        canvas.create_oval(icon_x - 3, icon_center_y - 3, icon_x + 3, icon_center_y + 3, outline=text_color, width=1, tags=(tag,))
        for angle_index in range(6):
            angle = angle_index * (math.pi / 3.0)
            canvas.create_line(
                icon_x + int(9 * math.cos(angle)), icon_center_y + int(9 * math.sin(angle)),
                icon_x + int(12 * math.cos(angle)), icon_center_y + int(12 * math.sin(angle)),
                fill=text_color, width=1, tags=(tag,))
    elif icon == "close":
        canvas.create_line(icon_x - 8, icon_center_y - 8, icon_x + 8, icon_center_y + 8, fill=text_color, width=2, capstyle="round", tags=(tag,))
        canvas.create_line(icon_x + 8, icon_center_y - 8, icon_x - 8, icon_center_y + 8, fill=text_color, width=2, capstyle="round", tags=(tag,))
    elif icon == "copy":
        canvas.create_rectangle(icon_x - 5, icon_center_y - 8, icon_x + 7, icon_center_y + 4,
                                outline=text_color, width=1, tags=(tag,))
        canvas.create_rectangle(icon_x - 8, icon_center_y - 4, icon_x + 4, icon_center_y + 8,
                                outline=text_color, width=1, tags=(tag,))
    elif icon == "tray":
        canvas.create_line(icon_x, icon_center_y - 8, icon_x, icon_center_y + 2,
                           fill=text_color, width=1, capstyle="round", tags=(tag,))
        canvas.create_line(icon_x - 5, icon_center_y - 2, icon_x, icon_center_y + 3,
                           fill=text_color, width=1, capstyle="round", tags=(tag,))
        canvas.create_line(icon_x + 5, icon_center_y - 2, icon_x, icon_center_y + 3,
                           fill=text_color, width=1, capstyle="round", tags=(tag,))
        canvas.create_rectangle(icon_x - 8, icon_center_y + 6, icon_x + 8, icon_center_y + 10,
                                outline=text_color, width=1, tags=(tag,))


def draw_quick_footer_button(
    canvas: tk.Canvas,
    icon_x: int,
    text_x: int,
    y: int,
    text: str,
    command,
    tag: str,
    icon: str,
    text_color: str = config.QUICK_HISTORY_TEXT,
    icon_size: int = 22,
    font_size: int = 12,
) -> None:
    icon_center_y = y + 13

    rendered = False
    if icons.PIL_AVAILABLE:
        try:
            photo = glyph_photo(icon, text_color, icon_size)
            canvas.create_image(icon_x, icon_center_y, image=photo, tags=(tag,))
            if not hasattr(canvas, "_glyph_photos"):
                canvas._glyph_photos = []
            canvas._glyph_photos.append(photo)
            rendered = True
        except Exception as exc:
            log_exception("Footer glyph render failed; using vector", exc)

    if not rendered:
        _draw_footer_icon_vector(canvas, icon, icon_x, icon_center_y, text_color, tag)

    canvas.create_text(
        text_x,
        y,
        anchor="nw",
        fill=text_color,
        font=(config.BUBBLE_FONT_FAMILY, font_size),
        text=text,
        tags=(tag,),
    )
    canvas.tag_bind(tag, "<Button-1>", lambda _event: command())
    canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
    canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.configure(cursor=""))


def bind_quick_popover_close_events(popover) -> None:
    popover.bind("<Escape>", lambda _event: close_quick_history_popover())


def quick_popover_geometry(width: int, height: int) -> str:
    if root is None:
        return f"{width}x{height}+80+260"

    bubble_x = root.winfo_x()
    bubble_y = root.winfo_y()
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    layout = quick_history_layout(width=width, height=height)

    bubble_center_x = bubble_x + active_hit_target_size // 2
    x = bubble_center_x - layout["pointer_tip_x"]
    y = bubble_y - height - layout["bubble_gap"]

    x = max(8, min(x, screen_width - width - 8))
    y = max(8, min(y, screen_height - height - 8))

    return f"{width}x{height}+{x}+{y}"


def show_full_history_from_quick_popover() -> None:
    close_quick_history_popover()
    show_history_panel()


def copy_quick_history_text(text: str) -> None:
    copy_history_text(text, close_popover=True)


def paste_quick_history_text(text: str) -> None:
    close_quick_history_popover()
    paste_history_text(text, delay_ms=80)


def hide_to_tray_from_quick_popover() -> None:
    close_quick_history_popover()
    hide_bubble_window()


def should_ignore_quick_history_request(now: Optional[float] = None) -> bool:
    global last_quick_history_request_at

    current_time = time.monotonic() if now is None else now

    if current_time - last_quick_history_request_at < config.QUICK_HISTORY_DEBOUNCE_SECONDS:
        return True

    last_quick_history_request_at = current_time
    return False


def quick_history_layout(
    width: int = config.QUICK_HISTORY_WIDTH,
    height: int = config.QUICK_HISTORY_HEIGHT,
    pointer: int = config.QUICK_HISTORY_POINTER_SIZE,
) -> dict:
    panel_pad = 8
    panel_top = 8
    panel_bottom = height - pointer
    footer_y = panel_bottom - 35
    pointer_tip_x = width - 22
    tail_half_width = 6
    tail_curve_radius = 3
    pointer_base_left = pointer_tip_x - tail_half_width
    pointer_base_right = min(pointer_tip_x + tail_half_width, width - panel_pad)
    copy_x = width - 56
    text_x = 28
    first_divider = int(width * 0.275)
    second_divider = int(width * 0.50)
    third_divider = int(width * 0.725)

    return {
        "panel_top": panel_top,
        "panel_bottom": panel_bottom,
        "panel_pad": panel_pad,
        "panel_radius": 13,
        "row_top": 22,
        "row_height": 63,
        "text_x": text_x,
        "time_y_offset": 0,
        "transcript_y_offset": 17,
        "transcript_line_gap": 15,
        "transcript_width": copy_x - text_x - 19,
        "preview_line_chars": 34,
        "preview_max_lines": 2,
        "time_font_size": 10,
        "transcript_font_size": 12,
        "button_y_offset": 10,
        "button_width": 34,
        "button_height": 30,
        "button_radius": 7,
        "copy_x": copy_x,
        "copy_icon_x": copy_x + 17,
        "copy_icon_size": 15,
        "row_separator_offset": 58,
        "footer_y": footer_y,
        "bubble_gap": 2,
        "footer_font_size": 10,
        "footer_icon_size": 14,
        "footer_separator_y": footer_y - 15,
        "line_end": width - 20,
        "settings_icon_x": 27,
        "settings_x": 44,
        "footer_divider_x": first_divider,
        "history_icon_x": first_divider + 24,
        "history_x": first_divider + 42,
        "footer_divider2_x": second_divider,
        "tray_icon_x": second_divider + 24,
        "tray_x": second_divider + 42,
        "footer_divider3_x": third_divider,
        "close_icon_x": third_divider + 24,
        "close_x": third_divider + 42,
        "footer_actions": ["Settings", "History", "Tray", "Close app"],
        "pointer_tip_x": pointer_tip_x,
        "pointer_tip_y": height - 4,
        "pointer_tip_y_offset": height - 4 - panel_bottom,
        "pointer_base_left": pointer_base_left,
        "pointer_base_right": pointer_base_right,
        "pointer_smooth": True,
        "tail_renderer": "pillow",
        "tail_shape": "soft-rounded",
        "tail_curve_radius": tail_curve_radius,
    }


def render_quick_popover_background(
    width: int,
    height: int,
    layout: dict,
    palette: dict,
):
    from PIL import Image, ImageDraw

    scale = 3
    image = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def sx(value: int) -> int:
        return int(value * scale)

    panel_box = [
        sx(layout["panel_pad"]),
        sx(layout["panel_top"]),
        sx(width - layout["panel_pad"]),
        sx(layout["panel_bottom"]),
    ]
    radius = sx(layout["panel_radius"])

    draw.rounded_rectangle(
        panel_box,
        radius=radius,
        fill=palette["panel_bg"],
        outline=palette["panel_border"],
        width=sx(1),
    )
    draw.rounded_rectangle(
        [
            panel_box[0] + sx(1),
            panel_box[1] + sx(1),
            panel_box[2] - sx(1),
            panel_box[3] - sx(1),
        ],
        radius=max(1, radius - sx(1)),
        outline=palette["inner_border"],
        width=sx(1),
    )

    tail_curve_radius = int(layout.get("tail_curve_radius", 3))
    tail_points = [
        (sx(layout["pointer_base_left"]), sx(layout["panel_bottom"] - 1)),
        (sx(layout["pointer_base_left"] + tail_curve_radius), sx(layout["panel_bottom"] + 1)),
        (sx(layout["pointer_tip_x"] - 1), sx(layout["pointer_tip_y"] - 1)),
        (sx(layout["pointer_tip_x"]), sx(layout["pointer_tip_y"])),
        (sx(layout["pointer_tip_x"] + 1), sx(layout["pointer_tip_y"] - 1)),
        (sx(layout["pointer_base_right"] - tail_curve_radius), sx(layout["panel_bottom"] + 1)),
        (sx(layout["pointer_base_right"]), sx(layout["panel_bottom"] - 1)),
    ]
    draw.polygon(tail_points, fill=palette["panel_bg"])
    draw.line(tail_points, fill=palette["panel_border"], width=sx(1), joint="curve")

    return image.resize((width, height), Image.Resampling.LANCZOS)


def show_quick_history_popover(event=None):
    global quick_history_popover

    if root is None:
        return "break"

    if should_ignore_quick_history_request():
        log("Quick history duplicate request ignored.")
        return "break"

    log("Quick history requested.")

    if quick_history_popover is not None and quick_history_popover.winfo_exists():
        close_quick_history_popover()
        return "break"

    width = config.QUICK_HISTORY_WIDTH
    height = config.QUICK_HISTORY_HEIGHT
    pointer = config.QUICK_HISTORY_POINTER_SIZE
    layout = quick_history_layout(width=width, height=height, pointer=pointer)
    transparent_bg = "#010203"
    palette = current_palette()

    popover = tk.Toplevel(root)
    quick_history_popover = popover
    popover.overrideredirect(True)
    popover.attributes("-topmost", True)
    popover.geometry(quick_popover_geometry(width, height))
    popover.configure(bg=transparent_bg)

    try:
        popover.attributes("-transparentcolor", transparent_bg)
        popover.attributes("-alpha", current_alpha())
    except tk.TclError:
        popover.configure(bg=palette["panel_bg"])

    canvas = tk.Canvas(
        popover,
        width=width,
        height=height,
        bg=transparent_bg,
        highlightthickness=0,
        bd=0,
    )
    canvas.place(x=0, y=0, width=width, height=height)

    if icons.PIL_AVAILABLE:
        from PIL import ImageTk

        background = render_quick_popover_background(width, height, layout, palette)
        background_photo = ImageTk.PhotoImage(background)
        canvas.background_photo = background_photo
        canvas.create_image(0, 0, anchor="nw", image=background_photo)
    else:
        draw_round_rect(
            canvas,
            layout["panel_pad"],
            layout["panel_top"],
            width - layout["panel_pad"],
            layout["panel_bottom"],
            radius=layout["panel_radius"],
            fill=palette["panel_bg"],
            outline=palette["panel_border"],
            width=1,
        )

    items = quick_history_items_for_display(limit=config.QUICK_HISTORY_LIMIT)
    transcript_font = tkfont.Font(
        family=config.BUBBLE_FONT_FAMILY,
        size=layout["transcript_font_size"],
    )

    if not items:
        canvas.create_text(
            layout["text_x"],
            layout["row_top"] + 28,
            anchor="nw",
            fill=palette["muted_text"],
            font=(config.BUBBLE_FONT_FAMILY, layout["transcript_font_size"]),
            text="No transcripts yet",
        )
    else:
        for index, item in enumerate(items):
            y = layout["row_top"] + index * layout["row_height"]
            canvas.create_text(
                layout["text_x"],
                y + layout["time_y_offset"],
                anchor="nw",
                fill=palette["muted_text"],
                font=(config.BUBBLE_FONT_FAMILY, layout["time_font_size"]),
                text=item.display_time,
            )
            preview_lines = wrap_text_to_pixel_lines(
                item.text,
                max_lines=layout["preview_max_lines"],
                max_width=layout["transcript_width"],
                measure=transcript_font.measure,
            )
            for line_index, line in enumerate(preview_lines):
                canvas.create_text(
                    layout["text_x"],
                    y + layout["transcript_y_offset"] + line_index * layout["transcript_line_gap"],
                    anchor="nw",
                    fill=palette["text"],
                    font=(config.BUBBLE_FONT_FAMILY, layout["transcript_font_size"]),
                    text=line,
                )

            draw_quick_icon_button(
                canvas,
                layout["copy_x"],
                y + layout["button_y_offset"],
                layout["button_width"],
                layout["button_height"],
                "copy",
                lambda value=item.text: copy_quick_history_text(value),
                f"quick-copy-{index}",
                fill=palette["button_bg"],
                hover_fill=palette["button_hover"],
                outline=palette["button_border"],
                text_color=palette["text"],
                icon_size=layout["copy_icon_size"],
                radius=layout["button_radius"],
            )

            if index < config.QUICK_HISTORY_LIMIT - 1:
                line_y = y + layout["row_separator_offset"]
                canvas.create_line(
                    layout["text_x"],
                    line_y,
                    layout["line_end"],
                    line_y,
                    fill=palette["separator"],
                )

    canvas.create_line(
        layout["text_x"],
        layout["footer_separator_y"],
        layout["line_end"],
        layout["footer_separator_y"],
        fill=palette["separator"],
    )

    draw_quick_footer_button(
        canvas,
        layout["settings_icon_x"],
        layout["settings_x"],
        layout["footer_y"] + 2,
        "Settings",
        show_settings_from_quick_popover,
        "quick-settings",
        "settings",
        text_color=palette["text"],
        icon_size=layout["footer_icon_size"],
        font_size=layout["footer_font_size"],
    )

    canvas.create_line(
        layout["footer_divider_x"],
        layout["footer_y"] - 6,
        layout["footer_divider_x"],
        layout["footer_y"] + 30,
        fill=palette["separator"],
    )

    draw_quick_footer_button(
        canvas,
        layout["history_icon_x"],
        layout["history_x"],
        layout["footer_y"] + 2,
        "History",
        show_full_history_from_quick_popover,
        "quick-history",
        "history",
        text_color=palette["text"],
        icon_size=layout["footer_icon_size"],
        font_size=layout["footer_font_size"],
    )

    canvas.create_line(
        layout["footer_divider2_x"],
        layout["footer_y"] - 6,
        layout["footer_divider2_x"],
        layout["footer_y"] + 30,
        fill=palette["separator"],
    )

    draw_quick_footer_button(
        canvas,
        layout["tray_icon_x"],
        layout["tray_x"],
        layout["footer_y"] + 2,
        "Tray",
        hide_to_tray_from_quick_popover,
        "quick-tray",
        "tray",
        text_color=palette["text"],
        icon_size=layout["footer_icon_size"],
        font_size=layout["footer_font_size"],
    )

    canvas.create_line(
        layout["footer_divider3_x"],
        layout["footer_y"] - 6,
        layout["footer_divider3_x"],
        layout["footer_y"] + 30,
        fill=palette["separator"],
    )

    draw_quick_footer_button(
        canvas,
        layout["close_icon_x"],
        layout["close_x"],
        layout["footer_y"] + 2,
        "Close app",
        quit_app,
        "quick-close",
        "close",
        text_color=palette["text"],
        icon_size=layout["footer_icon_size"],
        font_size=layout["footer_font_size"],
    )

    bind_quick_popover_close_events(popover)
    popover.focus_force()
    return "break"


# ---------------------------------------------------------------------
# Settings panel
# ---------------------------------------------------------------------

def show_settings_from_quick_popover() -> None:
    close_quick_history_popover()
    show_settings_panel()


def settings_panel_geometry(width: int, height: int) -> str:
    if root is None:
        return f"{width}x{height}+120+160"

    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    x = max(8, min(root.winfo_x() + 50, screen_w - width - 8))
    y = max(8, min(root.winfo_y(), screen_h - height - 8))
    return f"{width}x{height}+{x}+{y}"


def bind_panel_drag(window, handle) -> None:
    state = {"x": 0, "y": 0}

    def press(event):
        state["x"] = event.x
        state["y"] = event.y

    def drag(event):
        new_x = window.winfo_x() + event.x - state["x"]
        new_y = window.winfo_y() + event.y - state["y"]
        window.geometry(f"+{new_x}+{new_y}")

    def bind_tree(widget) -> None:
        if isinstance(widget, tk.Button):
            return

        widget.bind("<ButtonPress-1>", press)
        widget.bind("<B1-Motion>", drag)

        for child in widget.winfo_children():
            bind_tree(child)

    bind_tree(handle)


def apply_dark_combobox_style(style, palette) -> None:
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(
        "Settings.TCombobox",
        fieldbackground=palette["field_bg"],
        background=palette["button_bg"],
        foreground=palette["text"],
        arrowcolor=palette["text"],
        bordercolor=palette["inner_border"],
        lightcolor=palette["field_bg"],
        darkcolor=palette["field_bg"],
        relief="flat",
        padding=(10, 4),
    )
    style.map(
        "Settings.TCombobox",
        fieldbackground=[("readonly", palette["field_bg"])],
        foreground=[("readonly", palette["text"])],
        background=[("active", palette["button_hover"])],
        bordercolor=[("focus", palette["accent"])],
    )
    style.configure(
        "Settings.Horizontal.TScale",
        background=palette["row_bg"],
        troughcolor=palette["field_bg"],
        bordercolor=palette["row_bg"],
        lightcolor=palette["row_bg"],
        darkcolor=palette["row_bg"],
    )

    try:
        style.master.option_add("*TCombobox*Listbox.background", palette["field_bg"])
        style.master.option_add("*TCombobox*Listbox.foreground", palette["text"])
        style.master.option_add("*TCombobox*Listbox.selectBackground", palette["button_hover"])
        style.master.option_add("*TCombobox*Listbox.selectForeground", palette["text"])
    except tk.TclError:
        pass


def pick_save_location(save_var) -> None:
    from tkinter import filedialog

    chosen = filedialog.askdirectory(title="Choose export folder")
    if chosen:
        save_var.set(chosen)


def show_info_tip(text: str) -> None:
    from tkinter import messagebox

    messagebox.showinfo("Model tiers", text)


def settings_visual_palette(base_palette: dict) -> dict:
    resolved = settings.resolve_theme(SETTINGS["theme"])

    if resolved == "Light Mode":
        overrides = {
            "panel_bg": "#f8f7f3",
            "panel_border": "#d3cabc",
            "inner_border": "#eee8dc",
            "separator": "#e4ded2",
            "text": "#16191d",
            "muted_text": "#66706d",
            "button_bg": "#f0ece3",
            "button_border": "#d8d0c3",
            "button_hover": "#e7e1d6",
            "field_bg": "#ffffff",
            "row_bg": "#fbfaf6",
            "row_ring": "#e4ded2",
            "row_inner": "#f6f2eb",
            "accent": "#2f9b88",
            "accent_bg": "#1f7f70",
            "accent_hover": "#176b5f",
            "accent_text": "#ffffff",
            "footer_bg": "#f7f3ec",
            "help_bg": "#f3eee5",
        }
    else:
        overrides = {
            "panel_bg": "#080b10",
            "panel_border": "#2b3544",
            "inner_border": "#1c2632",
            "separator": "#16202b",
            "text": "#f7f9fc",
            "muted_text": "#9aa5b5",
            "button_bg": "#0f151f",
            "button_border": "#303b4a",
            "button_hover": "#182231",
            "field_bg": "#070b11",
            "row_bg": "#0b1017",
            "row_ring": "#1b2531",
            "row_inner": "#0a0f16",
            "accent": "#8ee6ba",
            "accent_bg": "#14271f",
            "accent_hover": "#1b372b",
            "accent_text": "#f4fff9",
            "footer_bg": "#090e15",
            "help_bg": "#0c121b",
        }

    enriched = dict(base_palette)
    enriched.update(overrides)
    return enriched


def settings_panel_layout() -> dict:
    return {
        "width": 620,
        "height": 630,
        "outer_pad_x": 12,
        "header_pad_x": 22,
        "section_pad_x": 12,
        "section_gap": 9,
        "minimum_font_size": 8,
        "label_width": 15,
        "control_width": 24,
        "control_alignment": "left",
        "control_start_x": 190,
        "model_info_reserved_lines": 2,
        "model_info_font_size": 8,
        "model_folder_label_width": 15,
        "model_folder_font_size": 8,
        "model_order_label_width": 15,
        "manual_model_font_size": 8,
        "hotkey_help_font_size": 8,
        "commands_min_height": 116,
        "help_wraplength": 500,
        "help_reserved_lines": 2,
        "help_text": "Click bubble anytime. Hotkey: <ctrl>+<alt>+d. Leave blank to disable.",
        "close_button_size": 24,
        "sections": ["Transcription", "Interface & Output", "Commands & Hotkeys"],
        "footer_actions": ["History", "Export", "Close app", "Save changes"],
        "primary_action": "Save changes",
    }


def redraw_bubble_current_state() -> None:
    close_quick_history_popover()

    with state_lock:
        is_recording = recording
        is_transcribing = transcribing
        is_waiting = waiting_for_target_click

    if is_recording:
        set_bubble(config.RECORDING_LABEL, config.RECORDING_BG)
    elif is_transcribing:
        set_bubble(config.TRANSCRIBING_LABEL, config.TRANSCRIBING_BG)
    elif is_waiting:
        set_bubble(config.PASTE_READY_LABEL, config.PASTE_READY_BG)
    else:
        set_bubble(config.READY_LABEL, config.READY_BG)


def model_download_button_state(
    model_choice: str,
    *,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[dict]] = None,
) -> dict:
    details = settings.model_tier_details(
        model_choice,
        cache_root=cache_root,
        custom_models=custom_models,
    )
    can_download = bool(details["repo_id"])
    if details["available"]:
        return {"visible": can_download, "enabled": False, "text": "Installed"}
    return {"visible": can_download, "enabled": can_download, "text": "Download"}


def download_model_for_choice(model_choice: str, **kwargs):
    with model_download_status_lock:
        admission = model_download_locks.setdefault(model_choice, threading.Lock())
    if not admission.acquire(blocking=False):
        raise ValueError("This model is already downloading.")
    set_model_download_status(model_choice, 'downloading')
    try:
        result = _download_model_for_choice(model_choice, **kwargs)
        set_model_download_status(model_choice, 'idle')
        return result
    except Exception as exc:
        set_model_download_status(model_choice, 'error', str(exc))
        raise
    finally:
        admission.release()


def _download_model_for_choice(
    model_choice: str,
    *,
    custom_models: Optional[Sequence[dict]] = None,
    download_model_func=None,
    snapshot_download_func=None,
):
    details = settings.model_tier_details(
        model_choice,
        custom_models=custom_models,
    )
    if details.get("tiny_languages"):
        return tiny_asr.download(model_choice)
    if not details["repo_id"]:
        raise ValueError("Only Hugging Face model repos can be downloaded.")

    cache_dir = str(config.MODEL_DOWNLOAD_ROOT) if config.MODEL_DOWNLOAD_ROOT else None
    allow_patterns = [
        "config.json",
        "preprocessor_config.json",
        "model.bin",
        "tokenizer.json",
        "vocabulary.*",
    ]

    if details["custom"]:
        if snapshot_download_func is None:
            from huggingface_hub import snapshot_download as snapshot_download_func

        kwargs = {
            "repo_id": details["repo_id"],
            "repo_type": "model",
            "allow_patterns": allow_patterns,
            "local_files_only": False,
        }
        if cache_dir is not None:
            kwargs["cache_dir"] = cache_dir
        return snapshot_download_func(**kwargs)

    if download_model_func is None:
        from faster_whisper.utils import download_model as download_model_func

    kwargs = {
        "local_files_only": False,
    }
    if cache_dir is not None:
        kwargs["cache_dir"] = cache_dir
    return download_model_func(details["model_name"], **kwargs)


def copy_model_cache_path() -> None:
    path = str(settings.huggingface_cache_root())
    pyperclip.copy(path)
    log("Model cache path copied.")


def open_model_cache_folder() -> None:
    path = settings.huggingface_cache_root()
    try:
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(str(path))
    except Exception as exc:
        log_exception("Could not open model cache folder", exc)


def add_custom_model_dialog() -> None:
    from tkinter import messagebox, simpledialog

    name = simpledialog.askstring("Add custom model", "Display name:")
    if not name:
        return
    source = simpledialog.askstring(
        "Add custom model",
        "Hugging Face repo ID or local faster-whisper model folder:",
    )
    if not source:
        return

    candidate = [{"name": name, "source": source}]
    current_custom = SETTINGS.get("custom_models", [])
    normalized = settings.normalize_custom_models(current_custom + candidate, registered=current_custom)
    if len(normalized) == len(current_custom):
        messagebox.showerror(
            "Custom model",
            "Use a unique name and a valid Hugging Face repo ID or faster-whisper model folder.",
        )
        return

    control_set_settings({'settings': {'custom_models': normalized}})
    refresh_settings_panel()


def start_model_download_from_settings(model_var, download_button, model_info_var) -> None:
    model_choice = model_var.get()
    download_button.configure(text="Downloading...", state="disabled")
    model_info_var.set(f"Downloading {model_choice}...")

    def worker() -> None:
        try:
            download_model_for_choice(
                model_choice,
                custom_models=SETTINGS.get("custom_models"),
            )
        except Exception as exc:
            log_exception("Model download failed", exc)

            def fail() -> None:
                model_info_var.set(f"Download failed: {model_choice}")
                state = model_download_button_state(
                    model_choice,
                    custom_models=SETTINGS.get("custom_models"),
                )
                download_button.configure(text=state["text"], state="normal" if state["enabled"] else "disabled")

            if root is not None:
                root.after(0, fail)
            return

        log(f"Model downloaded: {model_choice}")

        def succeed() -> None:
            model_info_var.set(
                settings.model_tier_summary(
                    model_choice,
                    custom_models=SETTINGS.get("custom_models"),
                    include_revision=False,
                )
            )
            state = model_download_button_state(
                model_choice,
                custom_models=SETTINGS.get("custom_models"),
            )
            download_button.configure(text=state["text"], state="normal" if state["enabled"] else "disabled")

        if root is not None:
            root.after(0, succeed)

    threading.Thread(target=worker, daemon=True).start()


def build_settings_form(parent, palette) -> dict:
    layout = settings_panel_layout()
    section_font = (config.BUBBLE_FONT_FAMILY, 10, "bold")
    label_font = (config.BUBBLE_FONT_FAMILY, 8)
    control_font = (config.BUBBLE_FONT_FAMILY, 8)
    hint_font = (config.BUBBLE_FONT_FAMILY, 8)

    def section_card(title, icon_name):
        shell = tk.Frame(parent, bg=palette["row_ring"])
        shell.pack(fill="x", pady=(0, layout["section_gap"]))
        card = tk.Frame(shell, bg=palette["row_bg"])
        card.pack(fill="x", padx=1, pady=1)

        header = tk.Frame(card, bg=palette["row_bg"])
        header.pack(fill="x", padx=layout["section_pad_x"], pady=(7, 5))
        if icons.PIL_AVAILABLE:
            try:
                photo = glyph_photo(icon_name, palette["muted_text"], 13)
                icon = tk.Label(header, image=photo, bg=palette["row_bg"])
                icon.image = photo
                icon.pack(side="left", padx=(0, 9))
            except Exception as exc:
                log_exception("Settings section glyph failed", exc)
        tk.Label(
            header,
            text=title,
            bg=palette["row_bg"],
            fg=palette["text"],
            font=section_font,
            anchor="w",
        ).pack(side="left")
        tk.Frame(card, bg=palette["separator"], height=1).pack(
            fill="x", padx=layout["section_pad_x"]
        )
        return card

    def row(card, label_text):
        frame = tk.Frame(card, bg=palette["row_bg"])
        frame.pack(fill="x", padx=layout["section_pad_x"], pady=3)
        tk.Label(
            frame,
            text=label_text,
            bg=palette["row_bg"],
            fg=palette["text"],
            font=label_font,
            width=layout["label_width"],
            anchor="w",
        ).pack(side="left")
        controls = tk.Frame(frame, bg=palette["row_bg"])
        controls.pack(side="left", padx=(14, 0))
        return controls

    def row_separator(card):
        tk.Frame(card, bg=palette["separator"], height=1).pack(
            fill="x", padx=layout["section_pad_x"]
        )

    def combo(parent_row, variable, values, width=20):
        return ttk.Combobox(
            parent_row,
            textvariable=variable,
            values=values,
            state="readonly",
            width=width,
            style="Settings.TCombobox",
            font=control_font,
        )

    def entry(parent_row, variable, width=20):
        return tk.Entry(
            parent_row,
            textvariable=variable,
            width=width,
            bg=palette["field_bg"],
            fg=palette["text"],
            insertbackground=palette["text"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=palette["inner_border"],
            highlightcolor=palette["accent"],
            font=control_font,
        )

    def small_button(parent_row, text, command):
        return tk.Button(
            parent_row,
            text=text,
            bd=0,
            relief="flat",
            bg=palette["button_bg"],
            fg=palette["text"],
            activebackground=palette["button_hover"],
            activeforeground=palette["text"],
            cursor="hand2",
            padx=9,
            pady=4,
            font=(config.BUBBLE_FONT_FAMILY, 8),
            command=command,
        )

    language_var = tk.StringVar(value=SETTINGS["language"])
    model_var = tk.StringVar(value=SETTINGS["model"])
    model_order_var = tk.StringVar(
        value=SETTINGS.get("model_order", settings.DEFAULT_SETTINGS["model_order"])
    )
    model_display_var = tk.StringVar(
        value=settings.model_dropdown_label(
            SETTINGS["model"],
            custom_models=SETTINGS.get("custom_models"),
        )
    )
    theme_var = tk.StringVar(value=SETTINGS["theme"])
    # DoubleVar: ttk.Scale writes floats; validate_settings coerces to int on save.
    opacity_var = tk.DoubleVar(value=SETTINGS["opacity"])
    opacity_display_var = tk.StringVar(value=f"{int(opacity_var.get())}%")
    format_var = tk.StringVar(value=SETTINGS["text_format"])
    save_var = tk.StringVar(value=SETTINGS["save_location"])
    hotkey_var = tk.StringVar(value=SETTINGS["hotkey"])
    model_info_var = tk.StringVar(
        value=settings.model_tier_summary(
            model_var.get(),
            custom_models=SETTINGS.get("custom_models"),
            include_revision=False,
        )
    )

    def update_opacity_display(*_args):
        try:
            opacity_display_var.set(f"{int(float(opacity_var.get()))}%")
        except (tk.TclError, ValueError):
            opacity_display_var.set("")

    opacity_var.trace_add("write", update_opacity_display)
    transcription = section_card("Transcription", "wave")
    r = row(transcription, "Input Language")
    combo(r, language_var, settings.LANGUAGE_CHOICES).pack(side="left")
    row_separator(transcription)
    r = row(transcription, "Model")
    model_combo = combo(
        r,
        model_display_var,
        settings.model_dropdown_options(
            SETTINGS.get("custom_models"),
            order=model_order_var.get(),
        ),
        width=34,
    )
    model_combo.pack(side="left")
    small_button(
        r,
        "Info",
        lambda: show_info_tip(settings.model_tier_info_text(custom_models=SETTINGS.get("custom_models"))),
    ).pack(side="left", padx=(8, 0))
    download_button = small_button(
        r,
        "Download",
        lambda: start_model_download_from_settings(model_var, download_button, model_info_var),
    )
    download_button.pack(side="left", padx=(8, 0))
    small_button(r, "Add custom", add_custom_model_dialog).pack(side="left", padx=(8, 0))

    def refresh_model_dropdown_values() -> None:
        values = settings.model_dropdown_options(
            SETTINGS.get("custom_models"),
            order=model_order_var.get(),
        )
        model_combo.configure(values=values)
        model_display_var.set(
            settings.model_dropdown_label(
                model_var.get(),
                custom_models=SETTINGS.get("custom_models"),
            )
        )

    def update_model_choice_from_display(*_args) -> None:
        model_var.set(
            settings.model_choice_from_dropdown_label(
                model_display_var.get(),
                custom_models=SETTINGS.get("custom_models"),
                order=model_order_var.get(),
            )
        )

    def update_model_controls(*_args):
        model_info_var.set(
            settings.model_tier_summary(
                model_var.get(),
                custom_models=SETTINGS.get("custom_models"),
                include_revision=False,
            )
        )
        state = model_download_button_state(
            model_var.get(),
            custom_models=SETTINGS.get("custom_models"),
        )
        download_button.configure(
            text=state["text"],
            state="normal" if state["enabled"] else "disabled",
        )

    model_display_var.trace_add("write", update_model_choice_from_display)
    model_var.trace_add("write", update_model_controls)
    model_order_var.trace_add("write", lambda *_args: refresh_model_dropdown_values())
    update_model_controls()
    tk.Label(
        transcription,
        textvariable=model_info_var,
        bg=palette["row_bg"],
        fg=palette["muted_text"],
        font=(config.BUBBLE_FONT_FAMILY, layout["model_info_font_size"]),
        wraplength=layout["help_wraplength"],
        justify="left",
        anchor="w",
    ).pack(fill="x", padx=layout["section_pad_x"], pady=(0, 7))
    row_separator(transcription)
    r = row(transcription, "Model Order")
    combo(r, model_order_var, settings.MODEL_ORDER_CHOICES, width=14).pack(side="left")
    row_separator(transcription)
    r = row(transcription, "Model folder")
    tk.Label(
        r,
        text=str(settings.huggingface_cache_root()),
        bg=palette["row_bg"],
        fg=palette["muted_text"],
        font=(config.BUBBLE_FONT_FAMILY, layout["model_folder_font_size"]),
        anchor="w",
    ).pack(side="left")
    small_button(r, "Open folder", open_model_cache_folder).pack(side="left", padx=(8, 0))
    small_button(r, "Copy path", copy_model_cache_path).pack(side="left", padx=(8, 0))
    tk.Label(
        transcription,
        text="Manual models: use a faster-whisper/CTranslate2 folder with config.json, model.bin, tokenizer.json, and vocabulary.*.",
        bg=palette["row_bg"],
        fg=palette["muted_text"],
        font=(config.BUBBLE_FONT_FAMILY, layout["manual_model_font_size"]),
        wraplength=layout["help_wraplength"],
        justify="left",
        anchor="w",
    ).pack(fill="x", padx=layout["section_pad_x"], pady=(0, 7))

    interface = section_card("Interface & Output", "monitor")
    r = row(interface, "App Theme")
    combo(r, theme_var, settings.THEME_CHOICES).pack(side="left")
    row_separator(interface)
    r = row(interface, "Panel Opacity")
    tk.Scale(
        r,
        from_=config.OPACITY_MIN,
        to=config.OPACITY_MAX,
        orient="horizontal",
        variable=opacity_var,
        length=156,
        bg=palette["row_bg"],
        fg=palette["text"],
        activebackground=palette["accent"],
        troughcolor=palette["button_border"],
        highlightthickness=0,
        bd=0,
        showvalue=False,
        sliderlength=16,
        width=9,
    ).pack(side="left", padx=(0, 8))
    tk.Label(
        r,
        textvariable=opacity_display_var,
        bg=palette["row_bg"],
        fg=palette["text"],
        font=control_font,
        padx=8,
        pady=3,
    ).pack(side="left")
    row_separator(interface)
    r = row(interface, "Text Format")
    combo(r, format_var, settings.FORMAT_CHOICES).pack(side="left")
    row_separator(interface)
    r = row(interface, "Save Location")
    entry(r, save_var, width=18).pack(side="left")
    small_button(r, "Browse", lambda: pick_save_location(save_var)).pack(side="left", padx=8)

    commands = section_card("Commands & Hotkeys", "keyboard")
    commands.configure(height=layout["commands_min_height"])
    commands.pack_propagate(False)
    r = row(commands, "Start/Stop Key")
    hotkey_entry = entry(r, hotkey_var, width=20)
    hotkey_entry.pack(side="left")
    bind_hotkey_capture(hotkey_entry, hotkey_var)
    tk.Label(
        commands,
        text=layout["help_text"],
        bg=palette["row_bg"],
        fg=palette["muted_text"],
        font=(config.BUBBLE_FONT_FAMILY, layout["hotkey_help_font_size"]),
        wraplength=layout["help_wraplength"],
        justify="left",
        anchor="w",
    ).pack(fill="x", padx=layout["section_pad_x"], pady=(1, 8))

    return {
        "language": language_var, "model": model_var, "theme": theme_var,
        "opacity": opacity_var, "text_format": format_var,
        "save_location": save_var, "hotkey": hotkey_var,
        "model_order": model_order_var,
    }


def build_settings_nav(parent, palette, vars_) -> None:
    layout = settings_panel_layout()
    shell = tk.Frame(parent, bg=palette["separator"], height=1)
    shell.pack(side="bottom", fill="x", pady=(4, 0))
    bar = tk.Frame(parent, bg=palette["footer_bg"])
    bar.pack(side="bottom", fill="x", padx=layout["outer_pad_x"], pady=(8, 10))

    def nav_button(container, text, command, icon_name, variant="secondary"):
        is_primary = variant == "primary"
        ring = tk.Frame(
            container,
            bg=palette["accent"] if is_primary else palette["button_border"],
        )
        button = tk.Button(
            ring, text=text, bd=0, relief="flat",
            bg=palette["accent_bg"] if is_primary else palette["button_bg"],
            fg=palette["accent_text"] if is_primary else palette["text"],
            activebackground=palette["accent_hover"] if is_primary else palette["button_hover"],
            activeforeground=palette["accent_text"] if is_primary else palette["text"],
            cursor="hand2",
            padx=10 if is_primary else 8,
            pady=6,
            font=(config.BUBBLE_FONT_FAMILY, 8),
            command=command,
        )
        if icons.PIL_AVAILABLE:
            try:
                icon_color = palette["accent_text"] if is_primary else palette["text"]
                photo = glyph_photo(icon_name, icon_color, 14)
                button.configure(image=photo, compound="left", padx=7)
                button.image = photo
            except Exception as exc:
                log_exception("Settings nav glyph failed", exc)
        button.pack(fill="both", expand=True, padx=1, pady=1)
        return ring

    left = tk.Frame(bar, bg=palette["footer_bg"])
    left.pack(side="left")
    right = tk.Frame(bar, bg=palette["footer_bg"])
    right.pack(side="right")

    nav_button(left, "History", show_history_panel, "history").pack(side="left")
    nav_button(left, "Export", export_all_history, "export").pack(side="left", padx=(8, 14))
    tk.Frame(left, bg=palette["separator"], width=1, height=26).pack(side="left", padx=(0, 14), pady=3)
    nav_button(left, "Close app", quit_app, "close").pack(side="left")
    nav_button(
        right,
        "Save changes",
        lambda: apply_settings_from_form(vars_),
        "save",
        "primary",
    ).pack(side="right")


def apply_settings_from_form(vars_) -> None:
    global SETTINGS

    previous_model = SETTINGS["model"]
    new_values = {key: var.get() for key, var in vars_.items()}
    new_values["bubble_position"] = SETTINGS.get("bubble_position")
    new_values["custom_models"] = SETTINGS.get("custom_models", [])
    new_values["device_mode"] = SETTINGS.get("device_mode", settings.DEFAULT_SETTINGS["device_mode"])

    requested_model = new_values.get("model", previous_model)
    if (
        config.LOCAL_FILES_ONLY
        and requested_model != previous_model
        and not settings.model_is_available_locally(
            requested_model,
            custom_models=new_values.get("custom_models"),
        )
    ):
        log(
            "Selected model is not cached locally; keeping current model: "
            f"{settings.model_tier_summary(requested_model)}"
        )
        new_values["model"] = previous_model
        model_var = vars_.get("model")
        if model_var is not None:
            try:
                model_var.set(previous_model)
            except Exception:
                pass

    patch = {key: value for key, value in new_values.items() if value != SETTINGS.get(key)}
    def save():
        try:
            control_set_settings({'settings': patch, 'recover': True})
        except Exception as exc:
            log_exception('Settings save failed', exc)
            if root is not None:
                root.after(0, lambda message=str(exc): show_startup_error(message))
    if patch.get('model', previous_model) != previous_model:
        threading.Thread(target=save, daemon=True).start()
    else:
        save()


def render_settings_panel(panel) -> None:
    for child in panel.winfo_children():
        child.destroy()

    palette = settings_visual_palette(current_palette())
    layout = settings_panel_layout()

    outer = tk.Frame(panel, bg=palette["panel_border"])
    outer.pack(fill="both", expand=True)
    body = tk.Frame(outer, bg=palette["panel_bg"])
    body.pack(fill="both", expand=True, padx=1, pady=1)

    style = ttk.Style(panel)
    apply_dark_combobox_style(style, palette)

    header = tk.Frame(body, bg=palette["panel_bg"])
    header.pack(fill="x", padx=layout["header_pad_x"], pady=(16, 10))
    title_stack = tk.Frame(header, bg=palette["panel_bg"])
    title_stack.pack(side="left", fill="x", expand=True)
    tk.Label(
        title_stack,
        text="Settings",
        bg=palette["panel_bg"],
        fg=palette["text"],
        font=(config.BUBBLE_FONT_FAMILY, 15, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        title_stack,
        text="Transcription, output, and shortcut controls",
        bg=palette["panel_bg"],
        fg=palette["muted_text"],
        font=(config.BUBBLE_FONT_FAMILY, 8),
        anchor="w",
    ).pack(fill="x", pady=(3, 0))

    close_shell = tk.Frame(
        header,
        bg=palette["button_border"],
        width=layout["close_button_size"],
        height=layout["close_button_size"],
    )
    close_shell.pack(side="right", padx=(14, 0))
    close_shell.pack_propagate(False)
    close_button = tk.Button(
        close_shell,
        text="x",
        bd=0,
        relief="flat",
        bg=palette["button_bg"],
        fg=palette["text"],
        activebackground=palette["button_hover"],
        activeforeground=palette["text"],
        cursor="hand2",
        padx=0,
        pady=0,
        font=(config.BUBBLE_FONT_FAMILY, 7),
        command=close_settings_panel,
    )
    if icons.PIL_AVAILABLE:
        try:
            photo = glyph_photo("close", palette["text"], 13)
            close_button.configure(image=photo, text="")
            close_button.image = photo
        except Exception as exc:
            log_exception("Settings close glyph failed", exc)
    close_button.pack(fill="both", expand=True, padx=1, pady=1)
    bind_panel_drag(panel, header)

    form = tk.Frame(body, bg=palette["panel_bg"])
    vars_ = build_settings_form(form, palette)
    build_settings_nav(body, palette, vars_)
    form.pack(fill="x", padx=layout["outer_pad_x"], pady=(0, 0))


def refresh_settings_panel() -> None:
    if settings_panel is not None and settings_panel.winfo_exists():
        render_settings_panel(settings_panel)
        try:
            settings_panel.attributes("-alpha", current_alpha())
        except tk.TclError:
            pass


def show_settings_panel() -> None:
    global settings_panel

    close_quick_history_popover()
    show_bubble_window()

    if root is None:
        return

    if settings_panel is not None and settings_panel.winfo_exists():
        settings_panel.lift()
        return

    layout = settings_panel_layout()
    width, height = layout["width"], layout["height"]

    panel = tk.Toplevel(root)
    settings_panel = panel
    panel.overrideredirect(True)
    panel.attributes("-topmost", True)
    panel.geometry(settings_panel_geometry(width, height))
    try:
        panel.attributes("-alpha", current_alpha())
    except tk.TclError:
        pass

    render_settings_panel(panel)
    panel.bind("<Escape>", lambda _e: close_settings_panel())
    panel.protocol("WM_DELETE_WINDOW", close_settings_panel)
    panel.focus_force()


def close_settings_panel() -> None:
    global settings_panel

    if settings_panel is not None and settings_panel.winfo_exists():
        settings_panel.destroy()

    settings_panel = None


# ---------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------

def default_export_dir() -> Path:
    configured = SETTINGS.get("save_location") or ""
    if configured:
        return Path(configured)
    return Path.home() / "Documents"


def write_history_export(content: str, text_format: str) -> Path:
    export_dir = default_export_dir()
    export_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    extension = settings.export_extension(text_format)
    number = 1
    while True:
        suffix = "" if number == 1 else f"_{number}"
        path = export_dir / f"dictation_export_{stamp}{suffix}{extension}"
        try:
            with path.open("x", encoding="utf-8") as output:
                output.write(content)
            return path
        except FileExistsError:
            number += 1


def export_all_history() -> None:
    entries = list(reversed(load_transcript_history_entries()))  # newest first
    text_format = SETTINGS["text_format"]
    content = settings.format_history_export(entries, text_format)

    if not content:
        log("Export skipped: no history.")
        set_bubble(config.EMPTY_LABEL, config.EMPTY_BG)
        time.sleep(config.EMPTY_STATE_SECONDS)
        set_bubble(config.READY_LABEL, config.READY_BG)
        return

    try:
        out_path = write_history_export(content, text_format)
        log(f"Exported {len(entries)} transcripts -> {out_path}")
        set_bubble(config.PASTED_LABEL, config.PASTED_BG)
        time.sleep(config.PASTED_STATE_SECONDS)
        set_bubble(config.READY_LABEL, config.READY_BG)
    except OSError as exc:
        log_exception("Export failed", exc)
        set_bubble(config.ERROR_LABEL, config.ERROR_BG)
        time.sleep(config.ERROR_STATE_SECONDS)
        set_bubble(config.READY_LABEL, config.READY_BG)


# ---------------------------------------------------------------------
# Hotkey
# ---------------------------------------------------------------------

def normalize_hotkey(raw: str) -> str:
    return (raw or "").strip()


def hotkey_from_key_event(event) -> Optional[str]:
    keysym = getattr(event, "keysym", "") or ""
    char = getattr(event, "char", "") or ""

    if keysym in {"BackSpace", "Delete", "Escape"}:
        return ""
    if keysym in {
        "Control_L", "Control_R", "Alt_L", "Alt_R",
        "Shift_L", "Shift_R", "Meta_L", "Meta_R",
        "Win_L", "Win_R", "Super_L", "Super_R",
    }:
        return None

    special_keys = {
        "Return": "<enter>",
        "KP_Enter": "<enter>",
        "space": "<space>",
        "Tab": "<tab>",
        "Home": "<home>",
        "End": "<end>",
        "Prior": "<page_up>",
        "Next": "<page_down>",
        "Up": "<up>",
        "Down": "<down>",
        "Left": "<left>",
        "Right": "<right>",
    }

    if keysym in special_keys:
        key = special_keys[keysym]
    elif len(char) == 1 and char.strip():
        key = char.lower()
    elif len(keysym) == 1:
        key = keysym.lower()
    else:
        key = f"<{keysym.lower()}>"

    try:
        state = int(getattr(event, "state", 0) or 0)
    except (TypeError, ValueError):
        state = 0

    modifiers: List[str] = []
    if state & 0x0004:
        modifiers.append("<ctrl>")
    if state & 0x0008:
        modifiers.append("<alt>")
    if state & 0x0001:
        modifiers.append("<shift>")
    if state & 0x0040:
        modifiers.append('<cmd>')

    return "+".join([*modifiers, key])


def bind_hotkey_capture(entry_widget, hotkey_var) -> None:
    def capture(event):
        if getattr(event, 'keysym', '') in {'Tab', 'ISO_Left_Tab'}:
            return None
        value = hotkey_from_key_event(event)
        if value is not None:
            hotkey_var.set(value)
        return "break"

    entry_widget.bind("<KeyPress>", capture)


def is_valid_hotkey(raw: str) -> bool:
    candidate = normalize_hotkey(raw)
    if not candidate:
        return False
    try:
        keyboard.HotKey.parse(candidate)
        return True
    except ValueError:
        return False


def on_hotkey_toggle() -> None:
    if dictation_paused or shutting_down or root is None or transcribing or loading:
        return
    # Tk calls from another thread can block the Windows keyboard hook.
    hotkey_events.put((current_recording_session_id, recording))


def run_api_hotkeys() -> None:
    # The hidden API root has no visual work. Sleep until a key actually fires.
    while (event := hotkey_events.get()) is not None:
        try:
            with recording_action_lock:
                if shutting_down:
                    return
                # A stop handled by another control must not turn into a new start.
                if event != (current_recording_session_id, recording):
                    continue
                toggle_recording_from_shortcut()
        except Exception as exc:
            log_exception("Shortcut dispatch failed", exc)


def drain_hotkey_events() -> None:
    try:
        while True:
            try:
                hotkey_events.get_nowait()
            except queue.Empty:
                break
            if not shutting_down and root is not None:
                toggle_recording_from_shortcut()
    finally:
        if not shutting_down and root is not None:
            root.after(25, drain_hotkey_events)


def start_hotkey_listener(raw: str, *, strict: bool = False):
    candidate = normalize_hotkey(raw)
    if not is_valid_hotkey(candidate):
        if candidate:
            log(f"Hotkey invalid; ignoring: {candidate}")
        return None
    try:
        listener = keyboard.GlobalHotKeys({candidate: on_hotkey_toggle})
        listener.start()
        log(f"Global hotkey active: {candidate}")
        return listener
    except Exception as exc:
        log_exception("Hotkey listener failed", exc)
        if strict:
            raise
        return None


def restart_hotkey_listener(raw: str) -> None:
    global hotkey_listener

    if hotkey_listener is not None:
        try:
            hotkey_listener.stop()
        except Exception:
            pass

    hotkey_listener = start_hotkey_listener(raw)


# ---------------------------------------------------------------------
# Focus detection (auto-paste into editable fields)
# ---------------------------------------------------------------------

# UI Automation control-type ids for editable controls.
_UIA_EDIT_CONTROL_TYPE = 50004
_UIA_TEXT_CONTROL_TYPE = 50020
_UIA_DOCUMENT_CONTROL_TYPE = 50030
_UIA_CUSTOM_CONTROL_TYPE = 50025
_OPAQUE_SURFACES = {_UIA_CUSTOM_CONTROL_TYPE, 50032, 50033}  # Custom, Window, Pane
NATIVE_WINDOW_MARKER = "LocalDictationNativeWindow"


def window_at_point(point):
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    hwnd = user32.WindowFromPoint(wintypes.POINT(*point))
    if not hwnd:
        return None
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    return user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT: includes WebView child windows.


def window_process_id(hwnd) -> int:
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    return process_id.value


def window_is_app_owned(hwnd) -> bool:
    if window_process_id(hwnd) in {os.getpid(), native_owner_pid}:
        return True
    user32 = ctypes.windll.user32
    user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.GetPropW.restype = wintypes.HANDLE
    return bool(user32.GetPropW(hwnd, NATIVE_WINDOW_MARKER))


def element_is_writable(element, module) -> Optional[bool]:
    """None means the provider exposes no writable/read-only distinction."""
    if not element.CurrentIsEnabled or getattr(element, "CurrentIsPassword", False) == 1:
        return False
    if element.CurrentControlType in (50032, 50033):
        return None
    if element.CurrentControlType not in (_UIA_EDIT_CONTROL_TYPE, _UIA_DOCUMENT_CONTROL_TYPE, _UIA_CUSTOM_CONTROL_TYPE):
        return False
    custom = element.CurrentControlType == _UIA_CUSTOM_CONTROL_TYPE
    try:
        pattern = element.GetCurrentPattern(10002).QueryInterface(module.IUIAutomationValuePattern)
        if pattern.CurrentIsReadOnly:
            return False
        if not custom:
            return True
        # Custom sliders can expose a writable Value. Require text semantics too.
    except Exception:
        pass
    try:
        pattern = element.GetCurrentPattern(10014).QueryInterface(module.IUIAutomationTextPattern)
        readonly = pattern.DocumentRange.GetAttributeValue(40015)
        if isinstance(readonly, (bool, int)):
            return readonly == 0
    except Exception:
        pass
    return None


class _GUIThreadInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("active", wintypes.HWND), ("focus", wintypes.HWND),
                ("capture", wintypes.HWND), ("menu", wintypes.HWND),
                ("move", wintypes.HWND), ("caret", wintypes.HWND), ("rect", wintypes.RECT)]


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("handle", wintypes.HANDLE), ("position", wintypes.POINT)]


def native_text_target(point, explicit=False):
    """For owner-drawn controls require a deliberate click inside the focused client."""
    if point is None:
        return None
    user = ctypes.windll.user32
    root_hwnd = window_at_point(point)
    if not root_hwnd or root_hwnd != user.GetForegroundWindow():
        return None
    info = _GUIThreadInfo(ctypes.sizeof(_GUIThreadInfo))
    if not user.GetGUIThreadInfo(0, ctypes.byref(info)) or info.active != root_hwnd or not info.focus:
        return None
    if info.menu or info.move or info.capture or info.flags & 0x1e:
        return None
    if user.WindowFromPoint(wintypes.POINT(*point)) != info.focus:
        return None
    focus = wintypes.HWND(info.focus)
    pos, rect = wintypes.POINT(*point), wintypes.RECT()
    if not (user.IsWindowEnabled(focus) and user.ScreenToClient(focus, ctypes.byref(pos))
            and user.GetClientRect(focus, ctypes.byref(rect))
            and rect.left <= pos.x < rect.right and rect.top <= pos.y < rect.bottom):
        return None
    cursor = _CursorInfo(ctypes.sizeof(_CursorInfo))
    if not user.GetCursorInfo(ctypes.byref(cursor)):
        return None
    if max(abs(cursor.position.x - point[0]), abs(cursor.position.y - point[1])) > 6:
        return None
    user.LoadCursorW.restype = wintypes.HANDLE
    ibeam = user.LoadCursorW(None, ctypes.c_void_p(32513))  # IDC_IBEAM
    caret = info.caret == info.focus and info.rect.bottom > info.rect.top and (
        info.rect.top - 4 <= pos.y <= info.rect.bottom + 4)
    if not (caret or (ibeam and cursor.flags == 1 and cursor.handle == ibeam) or explicit):
        return None
    return (-1, window_process_id(root_hwnd), info.focus, pos.x, pos.y)


def focused_control_id(click_point, *, require_focus=True, explicit=False):
    from comtypes import client

    try:
        module = client.GetModule("UIAutomationCore.dll")
        automation = client.CreateObject(module.CUIAutomation, interface=module.IUIAutomation)
    except (OSError, ImportError):
        return native_text_target(click_point, explicit)
    if click_point is not None:
        clicked = automation.ElementFromPoint(module.tagPOINT(*click_point))
        # An editor can expose its text as a child of the writable control.
        if not clicked:
            return native_text_target(click_point, explicit)
        if clicked.CurrentControlType == _UIA_TEXT_CONTROL_TYPE and clicked.CurrentIsEnabled:
            clicked = automation.ControlViewWalker.GetParentElement(clicked)
            if not clicked:
                return None
        writable = element_is_writable(clicked, module)
        if writable is False and not require_focus:
            return None
        if writable is None:
            # Some games expose only a single window for their entire scene.
            # Never let an unlabelled surface override an explicit UIA refusal.
            focused = automation.GetFocusedElement()
            if focused and tuple(focused.GetRuntimeId()) != tuple(clicked.GetRuntimeId()):
                return None
            native = native_text_target(click_point, explicit and clicked.CurrentControlType in _OPAQUE_SURFACES)
            return native + tuple(clicked.GetRuntimeId()) if native else None
        if not require_focus:
            # Keyboard focus can still be moving on mouse-up.
            return tuple(clicked.GetRuntimeId())
    element = automation.GetFocusedElement()
    if element is None or not element_is_writable(element, module):
        return None
    runtime_id = tuple(element.GetRuntimeId())
    if click_point is not None and tuple(clicked.GetRuntimeId()) != runtime_id:
        return None
    return runtime_id if element.CurrentHasKeyboardFocus else None


def focused_editable_target(click_point: Optional[tuple[int, int]] = None, *, require_focus=True, explicit=False):
    """Pin automatic delivery to an editor, or a clicked, focused native control."""
    if os.name != "nt":
        return None

    try:
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        # Mouse-up can precede window activation. Only final verification requires foreground.
        def window():
            if click_point is not None and not require_focus:
                return window_at_point(click_point)
            return user32.GetForegroundWindow()

        hwnd = window()
        if not hwnd or window_is_app_owned(hwnd):
            return None
        if comtypes is None:
            runtime_id = native_text_target(click_point, explicit)
        else:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            try:
                runtime_id = focused_control_id(click_point, require_focus=require_focus, explicit=explicit)
            finally:
                comtypes.CoUninitialize()
        if runtime_id and window() == hwnd:
            return hwnd, runtime_id
    except Exception:
        return None
    return None


def start_target_lookup(request: PasteTarget) -> None:
    # UI Automation may block. Let inference and the mouse hook continue independently.
    def lookup() -> None:
        with state_lock:
            if shutting_down or request.session_id != current_recording_session_id or request is not paste_after_transcription:
                return
        if request.explicit:
            identity = focused_editable_target(request.click_point, require_focus=False, explicit=True)
        else:
            identity = focused_editable_target(request.click_point, require_focus=request.click_point is None)
        with state_lock:
            if shutting_down or request is not paste_after_transcription:
                return
            request.identity = identity
            ready = waiting_for_target_click
        if ready and identity is not None:
            paste_after_target_click(request=request)

    try:
        threading.Thread(target=lookup, daemon=True).start()
    except RuntimeError as exc:
        log_exception("Could not inspect paste target", exc)


# ---------------------------------------------------------------------
# Paste flow
# ---------------------------------------------------------------------

CLIPBOARD_ERROR = "Clipboard unavailable. Text retained. Click a writable text field to retry."
PASTE_ERROR = "Paste was not delivered. Text retained. Click a writable text field to retry."


def delivery_is_current(session_id: int, revision: int, request: Optional[PasteTarget] = None) -> bool:
    return (not dictation_paused and not shutting_down and current_recording_session_id == session_id and history_revision == revision
            and (request is None or request is paste_after_transcription))


def clipboard_sequence() -> int:
    try:
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except (AttributeError, OSError):
        # Missing clipboard metadata must not interrupt publication or history.
        return 0


def copy_transcript_for_paste(text: str) -> int:
    pyperclip.copy(text)
    return clipboard_sequence()


def paste_target_matches(target, click_point, request=None) -> bool:
    options = {"explicit": True} if request and request.explicit else {}
    focused = focused_editable_target(click_point, **options)
    if focused is None:
        # Allow one more focus transition, never a different control.
        time.sleep(config.PASTE_DELAY_SECONDS)
        focused = focused_editable_target(click_point, **options)
    return focused == target


def paste_keys_held() -> bool:
    from pynput._util.win32 import VK

    keys = (VK.CONTROL, VK.MENU, VK.SHIFT, VK.LWIN, VK.RWIN, VK.LBUTTON)
    return any(ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000 for key in keys)


def send_paste_shortcut() -> bool:
    from pynput._util.win32 import INPUT, KEYBDINPUT, VK

    pyautogui.failSafeCheck()
    # Submit one Ctrl+V chord. Unlike keybd_event, SendInput reports blocked input.
    events = (INPUT * 4)()
    for index, key in enumerate((VK.CONTROL, ord("V"), ord("V"), VK.CONTROL)):
        events[index].type = INPUT.KEYBOARD
        events[index].value.ki = KEYBDINPUT(wVk=key, dwFlags=KEYBDINPUT.KEYUP if index >= 2 else 0)
    size = ctypes.sizeof(INPUT)
    sent = ctypes.windll.user32.SendInput(len(events), events, size)
    if 0 < sent < len(events):
        # Release only the keys we pressed. Never repeat V-down after a partial send.
        first_up = 2 if sent == 2 else 3
        ctypes.windll.user32.SendInput(len(events) - first_up, ctypes.byref(events, first_up * size), size)
    return sent >= 2


def paste_text_to_active_target(text: str, *, session_id: Optional[int] = None,
                               click_point: Optional[tuple[int, int]] = None,
                               target=None, sequence: Optional[int] = None,
                               revision: Optional[int] = None, retry_copy: bool = False,
                               ready_at: float = 0.0, request: Optional[PasteTarget] = None) -> bool:
    global pending_clipboard_sequence, pending_clipboard_retry, operation_error
    if not text:
        return False

    try:
        if session_id is None:
            session_id = current_recording_session_id
        if revision is None:
            revision = history_revision
        retry_copy = retry_copy or sequence is None
        before = clipboard_sequence() if sequence is None else sequence
        if target is None:
            target = focused_editable_target(click_point)
        if target is None:
            return False
        delay = ready_at - time.monotonic() if ready_at else config.PASTE_DELAY_SECONDS
        if delay > 0:
            time.sleep(delay)
        if retry_copy and not paste_target_matches(target, click_point, request):
            return False
        with state_lock:
            if not delivery_is_current(session_id, revision, request):
                return False
        if retry_copy:
            sequence = copy_transcript_for_paste(text) if before == clipboard_sequence() else 0
            if click_point is not None:
                with state_lock:
                    if not delivery_is_current(session_id, revision):
                        return False
                    pending_clipboard_sequence = sequence
                    pending_clipboard_retry = False
        if not sequence or clipboard_sequence() != sequence:
            return False
        # Verify after sampling the sequence. A busy read can then retry without another write.
        if pyperclip.paste() != text:
            with state_lock:
                if delivery_is_current(session_id, revision) and pending_clipboard_sequence == sequence:
                    pending_clipboard_sequence = 0
            return False
        # Fast recognition can finish while the stop shortcut is still held.
        for _ in range(75 if request and request.explicit else 20):
            if not paste_keys_held():
                break
            time.sleep(0.02)
        else:
            return False
        if not paste_target_matches(target, click_point, request):
            return False
        if clipboard_sequence() != sequence or paste_keys_held():
            return False
        with state_lock:
            if not delivery_is_current(session_id, revision, request):
                return False
        if not send_paste_shortcut():
            return False
    except Exception as exc:
        log(f"Paste failed ({type(exc).__name__}).")
        return False

    # A UI failure after Ctrl+V must never rearm the same paste.
    try:
        log("Paste shortcut sent.")
        with state_lock:
            still_current = delivery_is_current(session_id, revision)
            if still_current and click_point is not None and operation_error in (PASTE_ERROR, CLIPBOARD_ERROR):
                operation_error = ""
        if still_current:
            set_bubble(config.PASTED_LABEL, config.PASTED_BG)
            if root is not None and visual_shell_enabled(backend_owner):
                root.after(int(config.PASTED_STATE_SECONDS * 1000), lambda: reset_bubble_if_current(session_id))
    except Exception as exc:
        log_exception("Paste feedback failed", exc)
    return True


def paste_after_target_click(*, click_point: Optional[tuple[int, int]] = None,
                            expected_session_id: Optional[int] = None,
                            request: Optional[PasteTarget] = None) -> None:
    global waiting_for_target_click, operation_error, paste_after_transcription

    target = None
    ready_at = request.ready_at if request else 0.0
    with state_lock:
        if request is not None:
            if request is not paste_after_transcription:
                return
            expected_session_id = request.session_id
            click_point, target = request.click_point, request.identity
        if expected_session_id is not None and current_recording_session_id != expected_session_id:
            return
        if shutting_down or not waiting_for_target_click or not latest_transcript:
            return
        text = latest_transcript
        session_id = current_recording_session_id
        revision = history_revision
        sequence = pending_clipboard_sequence
        retry_copy = pending_clipboard_retry
        # Keep listening while focus, the clipboard or the shortcut is being checked.
        waiting_for_target_click = False
        if request is None:
            request = paste_after_transcription = PasteTarget(session_id, click_point)
    unchanged = sequence is None or sequence == clipboard_sequence()
    if unchanged and click_point is not None and target is None:
        ready_at = time.monotonic() + config.PASTE_DELAY_SECONDS
        target = focused_editable_target(click_point, require_focus=False)
    attempted = unchanged and (click_point is None or target is not None)
    delivered = attempted and paste_text_to_active_target(
        text, session_id=session_id, click_point=click_point, target=target, sequence=sequence, revision=revision,
        retry_copy=retry_copy, ready_at=ready_at, request=request,
    )
    with state_lock:
        if not delivery_is_current(session_id, revision) or recording or transcribing:
            return
        sequence = pending_clipboard_sequence
        replaced = not delivered and sequence is not None and (not sequence or sequence != clipboard_sequence())
        waiting_for_target_click = not delivered and not replaced
        if not waiting_for_target_click or request is paste_after_transcription:
            paste_after_transcription = None
        next_click = paste_after_transcription
        if not next_click and (attempted or replaced) and operation_error in ("", PASTE_ERROR, CLIPBOARD_ERROR):
            operation_error = PASTE_ERROR if waiting_for_target_click else ""
    if next_click:
        # If lookup is still running, its worker will see waiting_for_target_click instead.
        if next_click.identity is not None:
            paste_after_target_click(request=next_click)
    elif replaced:
        reset_bubble_if_current(session_id)
    elif attempted and not delivered:
        set_bubble(config.PASTE_READY_LABEL, config.PASTE_READY_BG)


def remember_bubble_left_click(now: Optional[float] = None) -> None:
    global ignore_global_left_click_until

    current_time = time.monotonic() if now is None else now
    ignore_until = current_time + config.BUBBLE_GLOBAL_CLICK_IGNORE_SECONDS
    ignore_global_left_click_until = max(ignore_global_left_click_until, ignore_until)


def should_ignore_global_left_click(now: Optional[float] = None) -> bool:
    current_time = time.monotonic() if now is None else now
    return current_time < ignore_global_left_click_until


def should_ignore_bubble_release(now: Optional[float] = None) -> bool:
    global last_bubble_release_at

    current_time = time.monotonic() if now is None else now

    if (
        last_bubble_release_at is not None
        and current_time - last_bubble_release_at < config.BUBBLE_RELEASE_DEBOUNCE_SECONDS
    ):
        return True

    last_bubble_release_at = current_time
    return False


def click_is_inside_bubble(x: int, y: int) -> bool:
    if os.name == 'nt':
        hwnd = window_at_point((x, y))
        if hwnd and window_is_app_owned(hwnd):
            return True
    if not visual_shell_enabled(backend_owner):
        return False
    if root is None:
        return False

    bubble_x = root.winfo_x()
    bubble_y = root.winfo_y()

    return (
        bubble_x <= x <= bubble_x + active_hit_target_size
        and bubble_y <= y <= bubble_y + active_hit_target_size
    )


def on_global_mouse_click(x, y, button, pressed) -> None:
    global paste_after_transcription
    if shutting_down:
        return

    if pressed:
        return

    if button != mouse.Button.left:
        return

    # Suppress the bubble gesture, but accept a new field click immediately after release.
    if (left_button_down or drag_moved) and should_ignore_global_left_click():
        return

    with state_lock:
        if not (waiting_for_target_click or transcribing or paste_after_transcription):
            return
        session_id = current_recording_session_id
    if click_is_inside_bubble(x, y):
        return

    with state_lock:
        if session_id != current_recording_session_id:
            return
        if not (waiting_for_target_click or transcribing or paste_after_transcription):
            return
        ready_at = time.monotonic() + config.PASTE_DELAY_SECONDS
        # Capture the modifier on release, before the asynchronous lookup. The
        # delivery worker waits for all modifiers to be released before Ctrl+V.
        explicit = waiting_for_target_click and bool(ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000)
        request = paste_after_transcription = PasteTarget(session_id, (x, y), ready_at, explicit=explicit)
    start_target_lookup(request)


# ---------------------------------------------------------------------
# Bubble mouse behavior
# ---------------------------------------------------------------------

def on_bubble_press(event):
    global drag_start_x, drag_start_y, drag_moved
    global drag_press_time, left_button_down, long_press_quit_triggered

    drag_start_x = event.x
    drag_start_y = event.y
    drag_moved = False
    drag_press_time = time.monotonic()
    left_button_down = True
    long_press_quit_triggered = False
    remember_bubble_left_click(now=drag_press_time)

    if root is not None:
        delay_ms = int(config.LEFT_HOLD_QUIT_SECONDS * 1000)
        root.after(delay_ms, quit_after_left_hold_if_needed)

    return "break"


def on_bubble_drag(event):
    global drag_moved

    if root is None:
        return "break"

    dx = event.x - drag_start_x
    dy = event.y - drag_start_y

    if abs(dx) > config.DRAG_THRESHOLD_PIXELS or abs(dy) > config.DRAG_THRESHOLD_PIXELS:
        drag_moved = True

    new_x = root.winfo_x() + dx
    new_y = root.winfo_y() + dy

    root.geometry(f"{active_hit_target_size}x{active_hit_target_size}+{new_x}+{new_y}")
    return "break"


def quit_after_left_hold_if_needed() -> None:
    global long_press_quit_triggered

    hold_seconds = time.monotonic() - drag_press_time

    if should_quit_from_left_hold(
        hold_seconds=hold_seconds,
        moved=drag_moved,
        still_pressed=left_button_down,
    ):
        long_press_quit_triggered = True
        quit_app()


def on_bubble_release(event):
    global left_button_down, long_press_quit_triggered

    hold_seconds = time.monotonic() - drag_press_time
    left_button_down = False

    if should_ignore_bubble_release():
        log("Duplicate bubble left release ignored.")
        return "break"

    if long_press_quit_triggered:
        return "break"

    if should_quit_from_left_hold(
        hold_seconds=hold_seconds,
        moved=drag_moved,
        still_pressed=True,
    ):
        long_press_quit_triggered = True
        quit_app()
        return "break"

    if drag_moved:
        return "break"

    remember_bubble_left_click()

    with state_lock:
        is_recording = recording
        is_transcribing = transcribing

    if is_transcribing:
        log("Click ignored while transcribing.")
        return "break"

    if is_recording:
        stop_recording(reason="bubble-left-click")
    else:
        start_recording(source="bubble-left-click")

    return "break"


def shutdown_now() -> None:
    global shutting_down

    if shutting_down:
        return

    shutting_down = True
    log("Shutting down (fast exit).")

    if control_stop_event is not None:
        try:
            control_stop_event.set()
        except Exception:
            pass

    # Stop global low-level hooks before slow CUDA/PortAudio teardown can run.
    for stopper in (mouse_listener, hotkey_listener):
        try:
            if stopper is not None:
                stopper.stop()
        except Exception:
            pass

    stop_tray_icon()

    try:
        _close_meters()
        if audio_stream is not None:
            audio_stream.stop()
    except Exception:
        pass

    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass

    os._exit(0)


def quit_app(event=None) -> None:
    log("Exiting.")

    if root is not None:
        try:
            if visual_shell_enabled(backend_owner):
                control_set_settings({'settings': {'bubble_position': [root.winfo_x(), root.winfo_y()]}})
        except Exception:
            pass

        try:
            root.destroy()
        except Exception:
            pass

    shutdown_now()


def bind_bubble_events(app, label) -> None:
    app.bind("<ButtonPress-1>", on_bubble_press)
    app.bind("<B1-Motion>", on_bubble_drag)
    app.bind("<ButtonRelease-1>", on_bubble_release)
    app.bind("<ButtonRelease-2>", show_quick_history_popover)
    app.bind("<ButtonRelease-3>", show_quick_history_popover)
    label.bind("<ButtonPress-1>", on_bubble_press)
    label.bind("<B1-Motion>", on_bubble_drag)
    label.bind("<ButtonRelease-1>", on_bubble_release)
    label.bind("<ButtonRelease-2>", show_quick_history_popover)
    label.bind("<ButtonRelease-3>", show_quick_history_popover)


def set_no_activate(window) -> None:
    """Mark a window as no-activate so clicking it never steals keyboard focus.

    This keeps focus on the user's chat box / editor, so transcription can paste
    straight into it and a manual Ctrl+V lands in the right place.
    """
    if os.name != "nt":
        return

    try:
        user32 = ctypes.windll.user32
        target = window_top_hwnd(window)

        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080

        get_long = user32.GetWindowLongPtrW
        set_long = user32.SetWindowLongPtrW
        get_long.restype = ctypes.c_ssize_t
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]

        current = get_long(target, GWL_EXSTYLE)
        set_long(target, GWL_EXSTYLE, current | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception as exc:
        log_exception("set_no_activate failed", exc)


def window_top_hwnd(window) -> int:
    user32 = ctypes.windll.user32
    user32.GetParent.restype = ctypes.c_void_p
    user32.GetParent.argtypes = [ctypes.c_void_p]
    hwnd = window.winfo_id()
    parent = user32.GetParent(hwnd)
    return parent if parent else hwnd


def enable_layered(window) -> int:
    user32 = ctypes.windll.user32
    hwnd = window_top_hwnd(window)

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080

    get_long = user32.GetWindowLongPtrW
    set_long = user32.SetWindowLongPtrW
    get_long.restype = ctypes.c_ssize_t
    get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
    set_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]

    current = get_long(hwnd, GWL_EXSTYLE)
    set_long(hwnd, GWL_EXSTYLE, current | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    return hwnd


def push_layered_image(hwnd, image) -> None:
    """Paint a PIL RGBA image as the window surface with per-pixel alpha."""
    from ctypes import wintypes

    width, height = image.size

    rgba = np.array(image.convert("RGBA"))
    alpha = rgba[:, :, 3].astype(np.uint16)
    blue = (rgba[:, :, 2].astype(np.uint16) * alpha // 255).astype(np.uint8)
    green = (rgba[:, :, 1].astype(np.uint16) * alpha // 255).astype(np.uint8)
    red = (rgba[:, :, 0].astype(np.uint16) * alpha // 255).astype(np.uint8)
    bgra = np.dstack([blue, green, red, rgba[:, :, 3]]).astype(np.uint8)
    buffer = bgra.tobytes()

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    vp = ctypes.c_void_p
    user32.GetDC.restype = vp
    user32.GetDC.argtypes = [vp]
    user32.ReleaseDC.argtypes = [vp, vp]
    gdi32.CreateCompatibleDC.restype = vp
    gdi32.CreateCompatibleDC.argtypes = [vp]
    gdi32.CreateDIBSection.restype = vp
    gdi32.CreateDIBSection.argtypes = [vp, vp, wintypes.UINT, vp, vp, wintypes.DWORD]
    gdi32.SelectObject.restype = vp
    gdi32.SelectObject.argtypes = [vp, vp]
    gdi32.DeleteObject.argtypes = [vp]
    gdi32.DeleteDC.argtypes = [vp]

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0  # BI_RGB

    screen_dc = user32.GetDC(0)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)

    try:
        ctypes.memmove(bits, buffer, len(buffer))
        old = gdi32.SelectObject(mem_dc, bitmap)

        size = SIZE(width, height)
        src = POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        ULW_ALPHA = 0x00000002

        user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.HDC, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ]
        user32.UpdateLayeredWindow(
            hwnd, screen_dc, None, ctypes.byref(size),
            mem_dc, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        gdi32.SelectObject(mem_dc, old)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0, screen_dc)


def render_layered_bubble(window, text: str, bg: str) -> None:
    glyph = "error" if text == config.ERROR_LABEL else bubble_icon_for_state(text)
    image = icons.render_bubble_rgba(
        glyph, bg, lighten_color(bg), active_hit_target_size, config.BUBBLE_SIZE, text
    )
    try:
        push_layered_image(window_top_hwnd(window), image)
    except Exception as exc:
        log_exception("Layered bubble update failed", exc)


def create_bubble_window() -> tk.Tk:
    global active_hit_target_size, bubble, bubble_layered

    app = tk.Tk()
    app.overrideredirect(True)
    app.attributes("-topmost", True)
    active_hit_target_size = config.HIT_TARGET_SIZE
    saved = SETTINGS.get("bubble_position")
    start_x = saved[0] if saved else config.START_X
    start_y = saved[1] if saved else config.START_Y
    app.geometry(f"{active_hit_target_size}x{active_hit_target_size}+{start_x}+{start_y}")
    app.update_idletasks()

    bubble_layered = False
    bubble = None

    # Preferred path: a Windows layered window with true per-pixel alpha. The
    # bubble is painted from an RGBA image, so the circle has smooth edges and
    # NO color-key halo around it.
    if icons.PIL_AVAILABLE and os.name == "nt":
        try:
            app.withdraw()
            enable_layered(app)
            bind_bubble_events(app, app)
            render_layered_bubble(app, config.READY_LABEL, config.READY_BG)
            app.deiconify()
            render_layered_bubble(app, config.READY_LABEL, config.READY_BG)
            bubble_layered = True
            log("Bubble rendered via layered window (per-pixel alpha).")
        except Exception as exc:
            log_exception("Layered bubble unavailable; using canvas fallback", exc)
            bubble_layered = False

    # Fallback: color-key transparent window with a vector-drawn circle.
    if not bubble_layered:
        transparent_bg = "#010203"
        app.configure(bg=transparent_bg)
        try:
            app.attributes("-transparentcolor", transparent_bg)
            active_hit_target_size = config.HIT_TARGET_SIZE
        except tk.TclError:
            app.configure(bg=config.READY_BG)
            active_hit_target_size = config.BUBBLE_SIZE

        app.geometry(f"{active_hit_target_size}x{active_hit_target_size}+{start_x}+{start_y}")

        label_bg = transparent_bg if active_hit_target_size == config.HIT_TARGET_SIZE else config.READY_BG
        label = tk.Canvas(
            app,
            width=config.BUBBLE_SIZE,
            height=config.BUBBLE_SIZE,
            bg=label_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        draw_bubble_state(label, config.READY_LABEL, config.READY_BG)

        offset = max((active_hit_target_size - config.BUBBLE_SIZE) // 2, 0)
        label.place(x=offset, y=offset, width=config.BUBBLE_SIZE, height=config.BUBBLE_SIZE)

        bind_bubble_events(app, label)
        bubble = label
        app.update_idletasks()
        set_no_activate(app)

    app.protocol("WM_DELETE_WINDOW", quit_app)

    return app


def configure_hidden_event_root(app):
    app.withdraw()
    for action in (
        lambda: app.title(""),
        lambda: app.geometry("1x1+-32000+-32000"),
        lambda: app.overrideredirect(True),
        lambda: app.attributes("-alpha", 0.0),
        lambda: app.attributes("-toolwindow", True),
    ):
        try:
            action()
        except Exception:
            pass
    app.protocol("WM_DELETE_WINDOW", quit_app)
    for delay in (0, 50, 250):
        try:
            app.after(delay, app.withdraw)
        except Exception:
            pass
    return app


def create_hidden_event_root() -> tk.Tk:
    return configure_hidden_event_root(tk.Tk())


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------

def show_startup_error(message: str) -> None:
    try:
        from tkinter import messagebox

        temp = tk.Tk()
        temp.withdraw()
        messagebox.showerror("Local Dictation", message)
        temp.destroy()
    except Exception:
        pass


def initialize_resources(initial_recording: bool = False) -> None:
    global model, audio_stream, loading, operation_error
    with state_lock:
        loading = True
        operation_error = ""
    try:
        if shutting_down:
            return
        sd = None
        if not model_ready() and audio_stream is None and settings.model_is_available_locally(
            SETTINGS["model"], custom_models=SETTINGS.get("custom_models")
        ):
            # Overlap PortAudio initialization only. Opening the device waits for model warmup.
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    pending = pool.submit(load_model)
                except RuntimeError:
                    model = load_model()
                else:
                    try:
                        import sounddevice as sd
                    finally:
                        # Keep a working model if only the audio driver needs retrying.
                        model = pending.result()
        elif not model_ready():
            model = load_model()
        if not dictation_paused and not shutting_down and not microphone_active():
            audio_stream = _open_microphone(SETTINGS["microphone"], sd)
    except Exception as exc:
        log_exception("Resource initialization failed", exc)
        with state_lock:
            operation_error = f"Recording unavailable: {exc}"
        set_bubble(config.ERROR_LABEL, config.ERROR_BG)
    finally:
        with state_lock:
            loading = False
        notify_state_changed()
        if initial_recording and not shutting_down and model_ready() and microphone_active() and root is not None:
            root.after(0, lambda: start_recording(source='startup'))


def main(initial_action: str = "run-app") -> None:
    global root, bubble, model, control_stop_event, hotkey_listener, mouse_listener, audio_stream
    global backend_owner, backend_started_monotonic, loading

    if session_log_file is None:
        initialize_logging()

    backend_owner = initial_action
    backend_started_monotonic = time.monotonic()
    log_app_environment(initial_action)

    if not acquire_single_instance_lock():
        log("Another local dictation instance is already running.")
        release_launch_lock()
        command = control_command_for_existing_instance(initial_action)

        if command and not send_control_command(command):
            log("Existing instance control server is not ready.")

        return

    if visual_shell_enabled(initial_action):
        root = create_bubble_window()
    else:
        root = create_hidden_event_root()

    if python_tray_enabled(initial_action):
        start_tray_icon()

    loading = True
    control_stop_event = start_control_server()
    release_launch_lock()
    if visual_shell_enabled(initial_action):
        root.after(0, drain_hotkey_events)
    else:
        threading.Thread(target=run_api_hotkeys, daemon=True).start()
    mouse_listener = mouse.Listener(on_click=on_global_mouse_click)
    mouse_listener.start()
    hotkey_listener = start_hotkey_listener(SETTINGS["hotkey"])
    root.after(0, lambda: threading.Thread(target=initialize_resources, args=(initial_action == 'start-recording',), daemon=True).start())

    if initial_action == "resident":
        hide_bubble_window()
    elif initial_action == "show-history":
        hide_bubble_window()
        root.after(0, show_history_panel)

    language_code = effective_language()
    log("")
    log("Floating dictation bubble is ready.")
    log(f"Model: {effective_model_name()} ({SETTINGS['model']})")
    log(f"Device: {active_device}")
    log(f"Language: {language_code if language_code else 'auto'}")
    log(f"Hotkey: {SETTINGS['hotkey'] if SETTINGS['hotkey'] else 'disabled'}")
    log("Click bubble to record.")
    log("Click bubble again to stop.")
    log(f"When it shows {config.PASTE_READY_LABEL}, click any text field.")
    log("Right-click the bubble for quick history and Settings.")
    log("Hold left click on the bubble for 2 seconds to quit.")
    log("")

    try:
        root.mainloop()
    finally:
        if control_stop_event is not None:
            control_stop_event.set()

        if mouse_listener is not None:
            mouse_listener.stop()

        if hotkey_listener is not None:
            hotkey_listener.stop()
        if not visual_shell_enabled(initial_action):
            hotkey_events.put(None)

        stop_tray_icon()

        _close_meters()
        if audio_stream is not None:
            audio_stream.stop()
            audio_stream.close()
        with log_write_lock:
            for handler in _api_logs.values():
                handler.close()
            _api_logs.clear()
        release_single_instance_lock()


def transcribe_wav(source: Path) -> Path:
    """Use the selected local model without opening a microphone, bridge, clipboard or history."""
    global model
    import wave

    if source.suffix.lower() != ".wav" or not source.is_file():
        raise ValueError("Expected a local WAV recording.")
    destination = source.with_suffix(".txt")
    if destination.exists():
        raise FileExistsError("The destination text file already exists.")
    with wave.open(str(source), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, config.SAMPLE_RATE):
            raise ValueError("Expected a 16 kHz mono 16-bit PCM WAV recording.")
        frames = stream.getnframes()
        data = stream.readframes(frames)
        if len(data) != frames * 2:
            raise ValueError("Incomplete WAV recording.")
    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
    del data
    model = load_model()
    diagnostics = {}
    text = transcribe_audio(audio, diagnostics=diagnostics)
    if not text:
        if diagnostics.get("speech_detected"):
            raise ValueError("Speech detected, but no transcript could be produced.")
        raise ValueError("No speech detected.")
    if config.ENABLE_TEXT_CLEANUP:
        text = clean_transcript_text(text, language=effective_language(),
                                     spoken_punctuation=config.INTERPRET_SPOKEN_PUNCTUATION)
    with destination.open("x", encoding="utf-8") as output:
        output.write(text + "\n")
    return destination


if __name__ == "__main__":
    initialize_logging()

    try:
        cli_action = parse_cli_action(sys.argv[1:])
    except ValueError as exc:
        log(str(exc))
        raise SystemExit(2) from exc

    log(f"CLI action resolved: {cli_action}")

    if cli_action == "transcribe-wav":
        try:
            transcribe_wav(Path(sys.argv[2]))
        except Exception as exc:
            log(f"File transcription failed ({type(exc).__name__}): {exc}")
            raise SystemExit(1) from exc
    elif cli_action == "toggle-record":
        if not send_control_command("toggle-record"):
            start_app_detached("start-recording")
    elif cli_action == "show-history":
        if not send_control_command("show-history"):
            start_app_detached("show-history")
    else:
        main(initial_action=cli_action)
