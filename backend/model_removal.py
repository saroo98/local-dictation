"""Resolve model identities locally. Never accept a filesystem path for deletion."""

import re
import stat
from pathlib import Path

import settings
import tiny_asr
import starter_assets
import turbo
import whisper_vulkan


CACHE_DIRS = {"refs", "snapshots", "blobs", ".no_exist"}
SNAPSHOT_FILES = {
    "config.json", "preprocessor_config.json", "tokenizer.json", "model.bin",
    "vocabulary.txt", "vocabulary.json",
}
BLOB = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
UNEXPECTED = "This folder contains unexpected files. Review it before removing the model."


def _shared(path, choice, custom):
    for item in custom:
        if item["name"] == choice:
            continue
        source = item["source"]
        if settings.is_hugging_face_repo_id(source):
            if settings.repo_cache_dir(source).resolve() == path.resolve():
                return True
        elif Path(source).resolve().is_relative_to(path.resolve()):
            return True
    return False


def locations(choice, custom):
    source = settings.custom_model_source(choice, custom)
    # Imported folders and ambiguous cache keys (Windows trailing dots or Hub separators)
    # can be unregistered, but do not identify a unique directory to delete.
    if source and (not settings.is_hugging_face_repo_id(source) or source.endswith(".") or "--" in source):
        return []
    if choice in tiny_asr.PACKS and not source:
        return [(tiny_asr.model_dir(choice), {tiny_asr.PACKS[choice][0], tiny_asr.VAD[0]})]
    if settings.is_starter_model(choice, custom):
        return [(settings.starter_model_dir(), set(starter_assets.ASSETS) | {"starter.json"})]
    targets = []
    if settings.is_turbo_model(choice, custom):
        targets.append((turbo.pack_dir(), set(turbo.REQUIRED_FILES) | {
            "pack.json", "NOTICE.txt", "LICENSE-ggml.txt", "LICENSE-whisper.cpp.txt", "LICENSE-Whisper.txt",
        }))
    else:
        repo = settings.model_tier_to_repo(choice, custom)
        if not settings.is_hugging_face_repo_id(repo):
            raise ValueError("Invalid model repository.")
        path = settings.repo_cache_dir(repo)
        if source and (_shared(path, choice, custom) or any(
            path == settings.repo_cache_dir(builtin) for builtin in settings.MODEL_TIER_TO_REPO.values()
        )):
            return []  # Unregister the alias without deleting another model's cache.
        targets.append((path, CACHE_DIRS))
    if not source and choice in whisper_vulkan.MODELS:
        target = whisper_vulkan.model_dir() / whisper_vulkan.MODELS[choice][0]
        targets.append((target, None))
        targets.extend((part, None) for part in target.parent.glob(target.name + ".????????.incomplete")
                       if _partial(part.name, {target.name}))
    return targets


def _partial(name, allowed):
    match = re.fullmatch(r"(.+)\.[a-z0-9_]{8}\.incomplete", name)
    return match and match[1] in allowed


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _cache_file(root, file, parts):
    # Hugging Face uses plain snapshot files on Windows or links into this repo's blobs.
    if len(parts) == 3 and parts[0] in {"snapshots", ".no_exist"} and file.name in SNAPSHOT_FILES:
        if file.is_symlink() and parts[0] == "snapshots":
            target = file.resolve()
            return target.parent == root.resolve() / "blobs" and re.fullmatch(BLOB, target.name)
        return not _linked(file) and file.is_file()
    if _linked(file) or not file.is_file():
        return False
    if len(parts) == 2 and parts[0] == "blobs":
        return re.fullmatch(BLOB + r"(?:(?:\.[0-9a-f]{8})?\.incomplete)?", file.name)
    if len(parts) >= 2 and parts[0] == "refs" and file.stat().st_size <= 128:
        pattern = rb"[A-Za-z0-9_-]+" if parts[1:] == ("main",) else rb"[0-9a-f]{40}"
        return re.fullmatch(pattern, file.read_bytes().strip())
    return False


def _cache_removals(root, folder):
    for item in folder.iterdir():
        parts = item.relative_to(root).parts
        if not _linked(item) and item.is_dir():
            if not (parts[0] == "refs" or (len(parts) == 1 and parts[0] in CACHE_DIRS)
                    or (len(parts) == 2 and parts[0] in {"snapshots", ".no_exist"}
                        and re.fullmatch(r"[A-Za-z0-9_-]+", item.name))):
                raise ValueError(UNEXPECTED)
            yield from _cache_removals(root, item)
        elif _cache_file(root, item, parts):
            yield item.unlink
        else:
            raise ValueError(UNEXPECTED)
    yield folder.rmdir


def remove(choice, values):
    custom = values["custom_models"]
    builtins = (*settings.MODEL_CHOICES, settings.STARTER_MODEL, settings.TURBO_MODEL, *tiny_asr.PACKS)
    if choice not in builtins and not settings.custom_model_source(choice, custom):
        raise ValueError("Unknown model choice.")
    if choice == values["model"]:
        raise ValueError("Switch to another model in Settings before deleting this one.")
    active = {path for path, _ in locations(values["model"], custom)}
    removals = []
    for path, allowed in locations(choice, custom):
        if not path.exists() and not path.is_symlink():
            continue
        if not path.is_absolute() or any(_linked(p) for p in (path, *path.parents)):
            raise ValueError("Cannot delete a linked model location.")
        if _shared(path, choice, custom):
            raise ValueError("Another registered model uses these files. Remove its registration first.")
        if path in active:
            raise ValueError("The active model uses these files. Switch to another model first.")
        if allowed is None:
            if not path.is_file():
                raise ValueError("Unexpected model file.")
            removals.append(path.unlink)
        elif not path.is_dir():
            raise ValueError(UNEXPECTED)
        elif allowed == CACHE_DIRS:
            removals.extend(_cache_removals(path, path))
        else:
            for item in path.iterdir():
                if (_linked(item) or not item.is_file()
                        or (item.name not in allowed and not _partial(item.name, allowed))):
                    raise ValueError(UNEXPECTED)
                removals.append(item.unlink)
            removals.append(path.rmdir)

    # Check every variant first. A file added after validation prevents rmdir and survives.
    for delete in removals:
        delete()
