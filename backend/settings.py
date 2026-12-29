import json
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import config
import persistence
import turbo
import tiny_asr

SETTINGS_FILE = config.SETTINGS_FILE
settings_lock = threading.RLock()

# Friendly choices shown in the Settings panel dropdowns.
LANGUAGE_CHOICES = ["English (US)", "Auto Detect", "Kurdish", "Persian", "Arabic"]
STARTER_MODEL = "Starter English"
STARTER_MODEL_ID = "onnx-community/moonshine-tiny-ONNX"
STARTER_FILES = ("config.json", "tokenizer.json", "encoder.onnx", "decoder.onnx")
TURBO_MODEL = "Turbo Q5"
TURBO_MODEL_NAME = "Whisper large-v3-turbo Q5"
DEFAULT_MODEL_CHOICES = ["Fast", "Balanced", "High Accuracy"]
OPTIONAL_MODEL_CHOICES = ["Ultra Fast English", "Compact Multilingual", "Medium Quality"]
MODEL_CHOICES = DEFAULT_MODEL_CHOICES + OPTIONAL_MODEL_CHOICES
MODEL_ORDER_CHOICES = ["Speed", "Accuracy"]
DEVICE_MODE_CHOICES = ["auto", "cuda", "cpu", "amd"]
THEME_CHOICES = ["Dark Mode", "Light Mode", "System"]
FORMAT_CHOICES = ["Plain Text", "Markdown (.md)"]
MODEL_REPO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")

# Friendly choice -> Whisper language code. None means auto-detect.
# NOTE: Whisper has no native Kurdish; we use auto-detect as best effort.
LANGUAGE_TO_CODE: Dict[str, Optional[str]] = {
    "English (US)": "en",
    "Auto Detect": None,
    "Kurdish": None,
    "Persian": "fa",
    "Arabic": "ar",
}

# Friendly tier -> faster-whisper model name.
MODEL_TIER_TO_NAME: Dict[str, str] = {
    "Fast": "small",
    "Balanced": "large-v3-turbo",
    "High Accuracy": "large-v3",
    "Ultra Fast English": "tiny.en",
    "Compact Multilingual": "base",
    "Medium Quality": "medium",
}

MODEL_TIER_TO_REPO: Dict[str, str] = {
    "Fast": "Systran/faster-whisper-small",
    "Balanced": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "High Accuracy": "Systran/faster-whisper-large-v3",
    "Ultra Fast English": "Systran/faster-whisper-tiny.en",
    "Compact Multilingual": "Systran/faster-whisper-base",
    "Medium Quality": "Systran/faster-whisper-medium",
}

MODEL_TIER_DESCRIPTIONS: Dict[str, str] = {
    "Fast": "A multilingual Whisper model for short notes.",
    "Balanced": "Whisper Turbo balances speed and accuracy across languages.",
    "High Accuracy": "The full Whisper large-v3 model prioritizes accuracy.",
    "Ultra Fast English": "A small English-only Whisper model. Auto Detect still transcribes in English.",
    "Compact Multilingual": "A compact Whisper model for multiple languages and automatic language detection.",
    "Medium Quality": "Whisper Medium supports multiple languages with a smaller download than High Accuracy.",
}

MODEL_TIER_EXPECTED_SIZE_TEXT: Dict[str, str] = {
    "Ultra Fast English": "75 MB",
    "Compact Multilingual": "141 MB",
    "Fast": "464 MB",
    "Medium Quality": "1.46 GB",
    "Balanced": "1.55 GB",
    "High Accuracy": "2.95 GB",
}

MODEL_CHOICES_BY_ORDER: Dict[str, List[str]] = {
    "Speed": [
        "Ultra Fast English",
        "Compact Multilingual",
        "Fast",
        "Medium Quality",
        "Balanced",
        "High Accuracy",
    ],
    "Accuracy": [
        "High Accuracy",
        "Balanced",
        "Medium Quality",
        "Fast",
        "Compact Multilingual",
        "Ultra Fast English",
    ],
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    "language": "English (US)",
    "model": "Balanced",
    "model_order": "Speed",
    "device_mode": "auto",
    "microphone": "",             # empty string selects the system default input
    "theme": "Dark Mode",
    "opacity": 96,
    "text_format": "Plain Text",
    "save_location": "",          # empty -> Documents at export time
    "hotkey": "<ctrl>+<alt>+d",   # empty string disables the global hotkey
    "bubble_position": None,       # [x, y] or None
    "custom_models": [],           # [{"name": "...", "source": "repo/id or C:\\path"}]
}

DARK_PALETTE: Dict[str, str] = {
    "panel_bg": "#080c12",
    "panel_border": "#4b5563",
    "inner_border": "#202936",
    "separator": "#303946",
    "text": "#f7f9fc",
    "muted_text": "#98a3b3",
    "button_bg": "#121923",
    "button_border": "#343f4d",
    "button_hover": "#1a2431",
    "field_bg": "#0b1119",
}

LIGHT_PALETTE: Dict[str, str] = {
    "panel_bg": "#f8f7f3",
    "panel_border": "#cfc7bb",
    "inner_border": "#eee8dc",
    "separator": "#e1dbcf",
    "text": "#16191d",
    "muted_text": "#66706d",
    "button_bg": "#f0ece3",
    "button_border": "#d6cec0",
    "button_hover": "#e7e1d6",
    "field_bg": "#ffffff",
}


def merge_settings(defaults: Dict[str, Any], loaded: Any, *, persisted: bool = False) -> Dict[str, Any]:
    merged = dict(defaults)
    if isinstance(loaded, dict):
        for key in defaults:
            if key in loaded:
                merged[key] = loaded[key]
    # An existing registration survives a disconnected drive. New or edited sources must validate.
    registered = (merged if persisted else defaults).get("custom_models", [])
    return validate_settings(merged, registered=registered)


def validate_settings(values: Dict[str, Any], *, registered: Sequence[Dict[str, str]] = ()) -> Dict[str, Any]:
    result = dict(values)
    result["custom_models"] = normalize_custom_models(result.get("custom_models"), registered=registered)

    if result.get("language") not in (*LANGUAGE_CHOICES, *tiny_asr.DIALECTS):
        result["language"] = DEFAULT_SETTINGS["language"]
    if result.get("model_order") not in MODEL_ORDER_CHOICES:
        result["model_order"] = DEFAULT_SETTINGS["model_order"]
    if result.get("device_mode") not in DEVICE_MODE_CHOICES:
        result["device_mode"] = DEFAULT_SETTINGS["device_mode"]
    # Keep a disconnected microphone selected until it is reconnected or changed.
    microphone = result.get("microphone")
    if not isinstance(microphone, str) or (microphone and not re.fullmatch(r"[0-9a-f]{64}", microphone)):
        result["microphone"] = ""
    # Preserve a saved local selection so missing files can be reported and restored.
    choice = result.get("model")
    if (
        choice not in (STARTER_MODEL, TURBO_MODEL, *tiny_asr.PACKS)
        and choice not in MODEL_CHOICES
        and not custom_model_source(choice, result["custom_models"])
    ):
        result["model"] = DEFAULT_SETTINGS["model"]
    if result.get("theme") not in THEME_CHOICES:
        result["theme"] = DEFAULT_SETTINGS["theme"]
    if result.get("text_format") not in FORMAT_CHOICES:
        result["text_format"] = DEFAULT_SETTINGS["text_format"]

    try:
        opacity = int(result.get("opacity", DEFAULT_SETTINGS["opacity"]))
    except (TypeError, ValueError):
        opacity = DEFAULT_SETTINGS["opacity"]
    result["opacity"] = max(config.OPACITY_MIN, min(config.OPACITY_MAX, opacity))

    if not isinstance(result.get("save_location"), str):
        result["save_location"] = ""
    if not isinstance(result.get("hotkey"), str):
        result["hotkey"] = DEFAULT_SETTINGS["hotkey"]

    position = result.get("bubble_position")
    if (
        isinstance(position, (list, tuple))
        and len(position) == 2
        and all(isinstance(coordinate, int) for coordinate in position)
    ):
        result["bubble_position"] = [int(position[0]), int(position[1])]
    else:
        result["bubble_position"] = None

    return result


def is_hugging_face_repo_id(source: str) -> bool:
    return bool(MODEL_REPO_PATTERN.match((source or "").strip()))


def _populated(file: Path) -> bool:
    return file.is_file() and file.stat().st_size > 0


def is_valid_faster_whisper_model_dir(path: Path) -> bool:
    try:
        required = ["config.json", "model.bin", "tokenizer.json"]
        if not all(_populated(path / filename) for filename in required):
            return False
        return any(_populated(path / name) for name in ("vocabulary.json", "vocabulary.txt"))
    except OSError:
        return False


def starter_model_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "starter-english"
    return Path(__file__).resolve().parents[1] / "build" / "starter-english"


def _starter_metadata(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    path = path or starter_model_dir()
    try:
        marker = json.loads((path / "starter.json").read_text(encoding="utf-8-sig"))
        if not isinstance(marker, dict) or marker.get("id") != STARTER_MODEL_ID:
            return None
        revision = marker.get("revision")
        if not isinstance(revision, str) or not revision.strip():
            return None
        for name in STARTER_FILES:
            size = marker["files"][name]["size"]
            file = path / name
            if type(size) is not int or size <= 0 or not file.is_file() or file.stat().st_size != size:
                return None
        return marker
    except (OSError, ValueError, TypeError, KeyError):
        return None


def is_starter_model(choice: str, custom_models=None) -> bool:
    # Before the starter shipped, this was a valid custom model name.
    return choice == STARTER_MODEL and custom_model_source(choice, custom_models) is None


def is_turbo_model(choice: str, custom_models=None) -> bool:
    return choice == TURBO_MODEL and custom_model_source(choice, custom_models) is None


def validate_model_language(values: Dict[str, Any]) -> None:
    choice = values.get("model", "")
    custom = values.get("custom_models")
    device = values.get("device_mode", DEFAULT_SETTINGS["device_mode"])
    if choice in tiny_asr.PACKS and not custom_model_source(choice, custom):
        if device not in ("auto", "cpu"):
            raise ValueError("Choose Auto or CPU only for TinyASR.")
        if values.get("language") not in ("Auto Detect", *tiny_asr.languages(choice)):
            raise ValueError("Choose Auto Detect or a language in this TinyASR pack.")
        return
    if values.get("language") in tiny_asr.DIALECTS:
        raise ValueError("Choose TinyASR Kurdish or TinyASR Kurdish Full for a specific Kurdish dialect.")
    if device == "amd" and custom_model_source(choice, custom):
        raise ValueError("Custom CTranslate2 models require Auto, CPU or CUDA. Choose a built-in model for AMD.")
    if is_turbo_model(choice, custom) and device not in ("auto", "cuda", "amd"):
        raise ValueError("Choose Auto or CUDA for NVIDIA, or AMD GPU for the Vulkan model.")
    if not is_starter_model(choice, custom):
        return
    if values.get("language", DEFAULT_SETTINGS["language"]) != "English (US)":
        raise ValueError(
            "Starter English only supports English (US). Choose a multilingual model for other languages or Auto Detect."
        )
    if device not in ("auto", "cpu", "amd"):
        raise ValueError("Choose Auto or CPU for Starter English, or AMD GPU for DirectML.")


def normalize_custom_models(value: Any, *, registered: Sequence[Dict[str, str]] = ()) -> List[Dict[str, str]]:
    if not isinstance(value, list):
        return []

    cleaned: List[Dict[str, str]] = []
    seen_names = set(MODEL_CHOICES)

    for item in value:
        if not isinstance(item, dict):
            continue
        if not isinstance(item.get("name"), str) or not isinstance(item.get("source"), str):
            continue
        name = item["name"].strip()
        source = item["source"].strip()
        if not name or not source or name in seen_names or "\0" in source:
            continue
        candidate = {"name": name, "source": source}
        if candidate not in registered:
            if name in tiny_asr.PACKS:
                continue
            if is_starter_model(name, registered) and _starter_metadata() is not None:
                continue
            if is_turbo_model(name, registered) and turbo.available():
                continue
            if not is_hugging_face_repo_id(source) and not is_valid_faster_whisper_model_dir(Path(source)):
                continue
        seen_names.add(name)
        cleaned.append(candidate)

    return cleaned


def custom_model_items(custom_models: Optional[Sequence[Dict[str, str]]] = None) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    seen = set(MODEL_CHOICES)
    for item in custom_models or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        source = str(item.get("source", "")).strip()
        if not name or not source or name in seen:
            continue
        seen.add(name)
        items.append({"name": name, "source": source})
    return items


def model_choices(
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
    order: Optional[str] = None,
    *, include_downloads: bool = False,
) -> List[str]:
    choices = list(MODEL_CHOICES_BY_ORDER.get(order or "", MODEL_CHOICES))
    if is_turbo_model(TURBO_MODEL, custom_models) and turbo.available():
        if order == "Speed":
            choices.insert(0, TURBO_MODEL)
        elif order == "Accuracy":
            choices.insert(choices.index("Balanced") + 1, TURBO_MODEL)
        else:
            choices.append(TURBO_MODEL)
    if is_starter_model(STARTER_MODEL, custom_models) and _starter_metadata() is not None:
        choices.insert(0 if order == "Speed" else len(choices), STARTER_MODEL)
    packs = [name for name in tiny_asr.PACKS if not custom_model_source(name, custom_models)
             and (include_downloads or tiny_asr.available(name))]
    if order == "Accuracy":
        packs.sort(key=lambda name: name not in (tiny_asr.ENGLISH_FULL, tiny_asr.KURDISH_FULL))
    pos = choices.index("Ultra Fast English") + (order != "Accuracy")
    choices[pos:pos] = packs
    for item in custom_model_items(custom_models):
        choices.append(item["name"])
    return choices


def model_display_size_text(
    model_choice: str,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    details = model_tier_details(
        model_choice,
        cache_root=cache_root,
        custom_models=custom_models,
    )
    if details["available"]:
        return details["size_text"]
    return MODEL_TIER_EXPECTED_SIZE_TEXT.get(model_choice, details["size_text"])


def model_dropdown_label(
    model_choice: str,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    details = model_tier_details(
        model_choice,
        cache_root=cache_root,
        custom_models=custom_models,
    )
    size_text = details['size_text'] if details['available'] else MODEL_TIER_EXPECTED_SIZE_TEXT.get(model_choice, details['size_text'])
    return f"{details['tier']} - {details['model_name']} - {size_text}"


def model_dropdown_options(
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
    order: Optional[str] = None,
    cache_root: Optional[Path] = None,
) -> List[str]:
    return [
        model_dropdown_label(choice, cache_root=cache_root, custom_models=custom_models)
        for choice in model_choices(custom_models, order=order)
    ]


def model_choice_from_dropdown_label(
    label: str,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
    order: Optional[str] = None,
) -> str:
    value = str(label).strip()
    choices = sorted(model_choices(custom_models, order=order), key=len, reverse=True)
    return next((choice for choice in choices if value == choice or value.startswith(choice + " - ")), DEFAULT_SETTINGS["model"])


def load_settings(settings_path: Path = SETTINGS_FILE) -> Dict[str, Any]:
    with settings_lock:
        try:
            loaded = persistence.read_json(settings_path, dict) or {}
        except ValueError:
            # A damaged profile is not a first launch. Keep its recovery behavior.
            return merge_settings(DEFAULT_SETTINGS, None)
    values = merge_settings(DEFAULT_SETTINGS, loaded, persisted=True)
    if (
        "model" not in loaded
        and loaded.get("language", DEFAULT_SETTINGS["language"]) == "English (US)"
        and loaded.get("device_mode", DEFAULT_SETTINGS["device_mode"]) in ("auto", "cpu")
        and is_starter_model(STARTER_MODEL, values["custom_models"])
        and _starter_metadata() is not None
        and not model_is_available_locally(DEFAULT_SETTINGS["model"])
    ):
        values["model"] = STARTER_MODEL
    return values


def save_settings(values: Dict[str, Any], settings_path: Path = SETTINGS_FILE, *, recover: bool = False) -> None:
    cleaned = merge_settings(DEFAULT_SETTINGS, values, persisted=True)
    with settings_lock:
        persistence.atomic_write_json(settings_path, cleaned, recover=recover)


def language_to_whisper_code(language_choice: str) -> Optional[str]:
    return LANGUAGE_TO_CODE.get(language_choice, "en")


def custom_model_source(
    model_choice: str,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> Optional[str]:
    for item in custom_model_items(custom_models):
        if item["name"] == model_choice:
            return item["source"]
    return None


def model_tier_to_name(
    model_choice: str,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    custom_source = custom_model_source(model_choice, custom_models)
    if custom_source is not None:
        return custom_source
    if model_choice in tiny_asr.PACKS:
        return tiny_asr.PACKS[model_choice][0]
    if model_choice == STARTER_MODEL:
        return STARTER_MODEL_ID
    if model_choice == TURBO_MODEL:
        return TURBO_MODEL_NAME
    return MODEL_TIER_TO_NAME.get(model_choice, "large-v3-turbo")


def model_tier_to_repo(
    model_choice: str,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    custom_source = custom_model_source(model_choice, custom_models)
    if custom_source and is_hugging_face_repo_id(custom_source):
        return custom_source
    if model_choice in (STARTER_MODEL, TURBO_MODEL, *tiny_asr.PACKS):
        return ""
    return MODEL_TIER_TO_REPO.get(model_choice, MODEL_TIER_TO_REPO["Balanced"])


def huggingface_cache_root() -> Path:
    if config.MODEL_DOWNLOAD_ROOT:
        return Path(config.MODEL_DOWNLOAD_ROOT)
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def repo_cache_dir(repo_id: str, cache_root: Optional[Path] = None) -> Path:
    root = Path(cache_root) if cache_root is not None else huggingface_cache_root()
    return root / ("models--" + repo_id.replace("/", "--"))


def directory_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "not installed locally"
    if num_bytes < 1024 * 1024:
        return f"{max(1, round(num_bytes / 1024))} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{round(num_bytes / (1024 * 1024))} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def model_revision(repo_dir: Path) -> str:
    ref_path = repo_dir / "refs" / "main"
    try:
        revision = ref_path.read_text(encoding="utf-8").strip()
        return revision if re.fullmatch(r"[A-Za-z0-9_-]+", revision) else ""
    except (OSError, UnicodeError):
        return ""


def repo_snapshot_dir(repo_dir: Path, revision: str) -> Path:
    return repo_dir / "snapshots" / revision


def repo_has_model_files(repo_dir: Path, revision: str) -> bool:
    if not revision:
        return False
    snapshot_dir = repo_snapshot_dir(repo_dir, revision)
    return is_valid_faster_whisper_model_dir(snapshot_dir)


def local_model_path(choice: str, custom_models=None, cache_root: Optional[Path] = None) -> Path:
    source = custom_model_source(choice, custom_models)
    if choice in tiny_asr.PACKS and not source:
        if not tiny_asr.available(choice):
            raise ValueError("Download this TinyASR pack from Models.")
        return tiny_asr.model_dir(choice)
    if choice == TURBO_MODEL and not source:
        if not turbo.available():
            raise ValueError("Turbo Q5 is missing or incomplete. Restore the add-on or select another model.")
        return turbo.pack_dir()
    if choice == STARTER_MODEL and not source:
        path = starter_model_dir()
        if _starter_metadata(path) is None:
            raise ValueError("Starter English is missing or incomplete. Repair the installation or select another model.")
        return path
    if source and not is_hugging_face_repo_id(source):
        path = Path(source)
        if not is_valid_faster_whisper_model_dir(path):
            raise ValueError(f"Local model folder unavailable or incomplete: {choice}. Restore the model files and retry.")
        return path
    if not source and choice not in MODEL_CHOICES:
        raise ValueError(f"Unknown model choice: {choice}")
    repo = repo_cache_dir(model_tier_to_repo(choice, custom_models), cache_root)
    revision = model_revision(repo)
    path = repo_snapshot_dir(repo, revision) if revision else None
    if path is None or not is_valid_faster_whisper_model_dir(path):
        raise ValueError(f"Model is not completely installed locally: {choice}. Download it from Models.")
    return path


def model_tier_details(
    model_choice: str,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    custom_source = custom_model_source(model_choice, custom_models)

    if model_choice in tiny_asr.PACKS and not custom_source:
        file, size, _ = tiny_asr.PACKS[model_choice]
        languages = tiny_asr.languages(model_choice)
        size += tiny_asr.VAD[1]
        installed = tiny_asr.available(model_choice)
        description = f"Offline CPU dictation in {' and '.join(languages)}. Auto Detect stays within this pack."
        if model_choice == tiny_asr.ENGLISH_FULL:
            description = "Full precision (FP32) on CPU. English only, including in Auto Detect."
        elif model_choice in (tiny_asr.KURDISH, tiny_asr.KURDISH_FULL):
            precision = "Full precision (FP32)" if model_choice == tiny_asr.KURDISH_FULL else "Compact Kurdish model"
            description = f"{precision} on CPU. Choose Sorani or Kurmanji in Settings to lock the writing system."
        return dict(tier=model_choice, model_name=file, repo_id="TelegramMessenger/TinyASR",
                    description=description,
                    cache_dir=str(tiny_asr.model_dir(model_choice)), available=installed,
                    revision=tiny_asr.REVISION, size_bytes=size if installed else 0,
                    size_text=format_size(size if installed else tiny_asr.download_size(model_choice)),
                    source_type="builtin", custom=False, tiny_languages=languages)
    starter = model_choice == STARTER_MODEL and not custom_source
    turbo_q5 = model_choice == TURBO_MODEL and not custom_source
    if starter or turbo_q5 or (custom_source and not is_hugging_face_repo_id(custom_source)):
        revision = "local folder"
        if starter:
            model_path = starter_model_dir()
            marker = _starter_metadata(model_path)
            available = marker is not None
            if marker:
                revision = marker["revision"]
            description = "Moonshine Tiny is included for offline English dictation on CPU."
        elif turbo_q5:
            model_path = turbo.pack_dir()
            available = turbo.available()
            description = "Offline multilingual Whisper Turbo for NVIDIA GPUs. Choose Auto or CUDA."
        else:
            model_path = Path(custom_source)
            available = is_valid_faster_whisper_model_dir(model_path)
            description = "custom local faster-whisper model"
        size_bytes = directory_size_bytes(model_path) if available else 0
        return {
            "tier": model_choice,
            "model_name": model_tier_to_name(model_choice, custom_models),
            "repo_id": "",
            "description": description,
            "cache_dir": str(model_path),
            "available": available,
            "revision": revision,
            "size_bytes": size_bytes,
            "size_text": format_size(size_bytes),
            "source_type": "local",
            "custom": bool(custom_source),
        }

    tier = model_choice if custom_source or model_choice in MODEL_CHOICES else DEFAULT_SETTINGS["model"]
    model_name = model_tier_to_name(tier, custom_models)
    repo_id = model_tier_to_repo(tier, custom_models)
    repo_dir = repo_cache_dir(repo_id, cache_root=cache_root)
    revision = model_revision(repo_dir)
    available = repo_has_model_files(repo_dir, revision)
    # Count the selected snapshot once, not every old revision and its backing blobs.
    size_bytes = directory_size_bytes(repo_snapshot_dir(repo_dir, revision)) if available else 0

    return {
        "tier": tier,
        "model_name": model_name,
        "repo_id": repo_id,
        "description": MODEL_TIER_DESCRIPTIONS.get(tier, ""),
        "cache_dir": str(repo_dir),
        "available": available,
        "revision": revision,
        "size_bytes": size_bytes,
        "size_text": format_size(size_bytes) if available else "not installed locally",
        "source_type": "repo" if custom_source else "builtin",
        "custom": bool(custom_source),
    }


def model_is_available_locally(
    model_choice: str,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> bool:
    try:
        local_model_path(model_choice, custom_models, cache_root)
        return True
    except ValueError:
        return False


def model_tier_summary(
    model_choice: str,
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
    *,
    include_revision: bool = True,
) -> str:
    details = model_tier_details(
        model_choice,
        cache_root=cache_root,
        custom_models=custom_models,
    )
    status = details["size_text"] if details["available"] else "not installed locally"
    revision = details["revision"] or "not cached"
    summary = (
        f"{details['tier']}: {details['model_name']} | "
        f"{details['repo_id'] or details['cache_dir']} | {status}"
    )
    if include_revision:
        summary += f" | revision {revision}"
    return summary


def model_tier_info_text(
    cache_root: Optional[Path] = None,
    custom_models: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    lines = [
        model_tier_summary(choice, cache_root=cache_root, custom_models=custom_models)
        for choice in model_choices(custom_models)
    ]
    lines.append("Offline mode is on: models must already be cached locally.")
    return "\n".join(lines)


MODEL_TIER_INFO = "Model tiers are resolved from the local Hugging Face cache at runtime."


def resolve_theme(theme_choice: str) -> str:
    if theme_choice == "System":
        return "Light Mode" if windows_apps_use_light_theme() else "Dark Mode"
    return theme_choice if theme_choice in ("Dark Mode", "Light Mode") else "Dark Mode"


def palette_for(theme_choice: str) -> Dict[str, str]:
    return LIGHT_PALETTE if resolve_theme(theme_choice) == "Light Mode" else DARK_PALETTE


def windows_apps_use_light_theme() -> bool:
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return bool(value)
    except OSError:
        return False


def export_extension(text_format: str) -> str:
    return ".md" if text_format == "Markdown (.md)" else ".txt"


def format_history_export(
    entries: Sequence[Any],
    text_format: str,
) -> str:
    """entries: objects with .text and .display_time (TranscriptHistoryEntry)."""
    if not entries:
        return ""

    lines: List[str] = []

    if text_format == "Markdown (.md)":
        lines.append("# Dictation History\n")
        for entry in entries:
            lines.append(f"## {entry.display_time}\n")
            lines.append(f"{entry.text}\n")
        return "\n".join(lines).strip() + "\n"

    for entry in entries:
        lines.append(f"[{entry.display_time}]")
        lines.append(entry.text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"
