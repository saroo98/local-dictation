import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import settings
import turbo


class FakeEntry:
    def __init__(self, text, display_time):
        self.text = text
        self.display_time = display_time


class MergeAndValidateTests(unittest.TestCase):
    def test_merge_fills_defaults_for_missing_keys(self):
        merged = settings.merge_settings(settings.DEFAULT_SETTINGS, {"language": "Arabic"})
        self.assertEqual(merged["language"], "Arabic")
        self.assertEqual(merged["model"], settings.DEFAULT_SETTINGS["model"])

    def test_validate_rejects_unknown_choices(self):
        merged = settings.merge_settings(settings.DEFAULT_SETTINGS, {"model": "Nope"})
        self.assertEqual(merged["model"], settings.DEFAULT_SETTINGS["model"])

    def test_device_mode_defaults_and_validation(self):
        self.assertEqual(settings.merge_settings(settings.DEFAULT_SETTINGS, {})["device_mode"], "auto")
        self.assertEqual(settings.validate_settings({"device_mode": "cuda"})["device_mode"], "cuda")
        self.assertEqual(settings.validate_settings({"device_mode": "cpu"})["device_mode"], "cpu")
        self.assertEqual(settings.validate_settings({"device_mode": "vulkan"})["device_mode"], "auto")

    def test_opacity_is_clamped(self):
        self.assertEqual(settings.validate_settings({"opacity": 5})["opacity"], settings.config.OPACITY_MIN)
        self.assertEqual(settings.validate_settings({"opacity": 500})["opacity"], settings.config.OPACITY_MAX)

    def test_bubble_position_must_be_two_ints(self):
        self.assertEqual(settings.validate_settings({"bubble_position": [10, 20]})["bubble_position"], [10, 20])
        self.assertIsNone(settings.validate_settings({"bubble_position": "x"})["bubble_position"])


class MappingTests(unittest.TestCase):
    def setUp(self):
        # These expectations cover the ordinary, unbundled catalog.
        empty = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(settings, "starter_model_dir", return_value=empty))
        self.enterContext(patch.object(turbo, "available", return_value=False))
        self.enterContext(patch.object(settings.tiny_asr, "model_dir", return_value=empty))

    def test_language_codes(self):
        self.assertEqual(settings.language_to_whisper_code("English (US)"), "en")
        self.assertIsNone(settings.language_to_whisper_code("Auto Detect"))
        self.assertIsNone(settings.language_to_whisper_code("Kurdish"))
        self.assertEqual(settings.language_to_whisper_code("Persian"), "fa")
        self.assertEqual(settings.language_to_whisper_code("Arabic"), "ar")

    def test_model_tiers(self):
        self.assertEqual(settings.model_tier_to_name("Fast"), "small")
        self.assertEqual(settings.model_tier_to_name("Balanced"), "large-v3-turbo")
        self.assertEqual(settings.model_tier_to_name("High Accuracy"), "large-v3")
        self.assertEqual(settings.model_tier_to_name("Ultra Fast English"), "tiny.en")
        self.assertEqual(settings.model_tier_to_name("Compact Multilingual"), "base")
        self.assertEqual(settings.model_tier_to_name("Medium Quality"), "medium")

    def test_builtin_model_choices_keep_default_three_first(self):
        self.assertEqual(settings.MODEL_CHOICES[:3], ["Fast", "Balanced", "High Accuracy"])
        self.assertEqual(
            settings.MODEL_CHOICES[3:],
            ["Ultra Fast English", "Compact Multilingual", "Medium Quality"],
        )

    def test_model_choices_can_be_ordered_by_speed_or_accuracy(self):
        self.assertEqual(
            settings.model_choices(order="Speed"),
            [
                "Ultra Fast English",
                "Compact Multilingual",
                "Fast",
                "Medium Quality",
                "Balanced",
                "High Accuracy",
            ],
        )
        self.assertEqual(
            settings.model_choices(order="Accuracy"),
            [
                "High Accuracy",
                "Balanced",
                "Medium Quality",
                "Fast",
                "Compact Multilingual",
                "Ultra Fast English",
            ],
        )

    def test_model_dropdown_labels_include_model_name_and_size(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            options = settings.model_dropdown_options(
                order="Speed",
                cache_root=Path(temp_dir),
            )

        self.assertTrue(options[0].startswith("Ultra Fast English - tiny.en - 75 MB"))
        self.assertIn("Fast - small - 464 MB", options)
        self.assertTrue(options[-1].startswith("High Accuracy - large-v3 - 2.95 GB"))

    def test_model_choice_can_be_resolved_from_dropdown_label(self):
        label = "Fast - small - 464 MB"

        self.assertEqual(settings.model_choice_from_dropdown_label(label), "Fast")

    def test_model_order_setting_is_validated(self):
        values = settings.validate_settings({"model_order": "Accuracy"})
        self.assertEqual(values["model_order"], "Accuracy")

        values = settings.validate_settings({"model_order": "Newest"})
        self.assertEqual(values["model_order"], settings.DEFAULT_SETTINGS["model_order"])

    def test_model_details_include_repo_revision_and_local_size(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_root = Path(temp_dir)
            repo_dir = cache_root / "models--Systran--faster-whisper-large-v3"
            snapshot = repo_dir / "snapshots" / "abc123"
            snapshot.mkdir(parents=True)
            (repo_dir / "refs").mkdir()
            (repo_dir / "refs" / "main").write_text("abc123", encoding="utf-8")
            (snapshot / "model.bin").write_bytes(b"x" * 1024)
            for filename in ("config.json", "tokenizer.json", "vocabulary.json"):
                (snapshot / filename).write_bytes(b"{}")
            (repo_dir / "blobs").mkdir()
            (repo_dir / "blobs" / "duplicate").write_bytes(b"x" * 1024)

            details = settings.model_tier_details("High Accuracy", cache_root=cache_root)

        self.assertEqual(details["tier"], "High Accuracy")
        self.assertEqual(details["model_name"], "large-v3")
        self.assertEqual(details["repo_id"], "Systran/faster-whisper-large-v3")
        self.assertEqual(details["revision"], "abc123")
        self.assertEqual(details["size_text"], "1 KB")
        self.assertEqual(details["size_bytes"], 1030)
        self.assertTrue(details["available"])

    def test_partial_downloads_are_not_selectable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.json.incomplete"):
                (path / name).write_bytes(b"x")
            self.assertFalse(settings.is_valid_faster_whisper_model_dir(path))
            (path / "vocabulary.json").touch()
            self.assertFalse(settings.is_valid_faster_whisper_model_dir(path))
            (path / "vocabulary.json").write_bytes(b"x")
            self.assertTrue(settings.is_valid_faster_whisper_model_dir(path))
            (path / "model.bin").write_bytes(b"")
            self.assertFalse(settings.is_valid_faster_whisper_model_dir(path))

    def test_missing_model_details_mark_tier_unavailable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            details = settings.model_tier_details("Fast", cache_root=Path(temp_dir))

        self.assertEqual(details["repo_id"], "Systran/faster-whisper-small")
        self.assertFalse(details["available"])
        self.assertEqual(details["size_text"], "not installed locally")

    def test_metadata_only_cache_does_not_mark_model_available(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_root = Path(temp_dir)
            repo_dir = cache_root / "models--Systran--faster-whisper-base"
            repo_dir.mkdir(parents=True)
            (repo_dir / "refs").mkdir()
            (repo_dir / "refs" / "main").write_text("abc123", encoding="utf-8")
            (repo_dir / "blobs").mkdir()
            (repo_dir / "blobs" / "metadata-only").write_text("x", encoding="utf-8")

            details = settings.model_tier_details("Compact Multilingual", cache_root=cache_root)

        self.assertFalse(details["available"])
        self.assertEqual(details["size_text"], "not installed locally")

    def test_model_tier_summary_is_human_readable(self):
        summary = settings.model_tier_summary("Fast", cache_root=Path("Z:/definitely-missing"))

        self.assertIn("Fast", summary)
        self.assertIn("small", summary)
        self.assertIn("Systran/faster-whisper-small", summary)
        self.assertIn("not installed locally", summary)

    def test_custom_model_local_folder_is_accepted_when_ctranslate2_files_exist(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_dir = Path(temp_dir) / "local-model"
            model_dir.mkdir()
            for filename in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (model_dir / filename).write_text("x", encoding="utf-8")

            values = settings.validate_settings(
                {
                    "custom_models": [{"name": "Local Custom", "source": str(model_dir)}],
                    "model": "Local Custom",
                }
            )

        self.assertEqual(values["custom_models"], [{"name": "Local Custom", "source": str(model_dir)}])
        self.assertEqual(values["model"], "Local Custom")
        self.assertEqual(
            settings.model_tier_to_name("Local Custom", custom_models=values["custom_models"]),
            str(model_dir),
        )

    def test_custom_model_validation_rejects_duplicates_and_invalid_sources(self):
        values = settings.validate_settings(
            {
                "custom_models": [
                    {"name": "Duplicate", "source": "Systran/faster-whisper-base"},
                    {"name": "Duplicate", "source": "Systran/faster-whisper-medium"},
                    {"name": "Bad Source", "source": "not a valid local path"},
                ],
                "model": "Bad Source",
            }
        )

        self.assertEqual(values["custom_models"], [{"name": "Duplicate", "source": "Systran/faster-whisper-base"}])
        self.assertEqual(values["model"], settings.DEFAULT_SETTINGS["model"])

    def test_custom_hugging_face_repo_details_can_be_unavailable_until_downloaded(self):
        values = settings.validate_settings(
            {
                "custom_models": [
                    {"name": "Repo Custom", "source": "Systran/faster-whisper-base"},
                ],
                "model": "Repo Custom",
            }
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            details = settings.model_tier_details(
                "Repo Custom",
                cache_root=Path(temp_dir),
                custom_models=values["custom_models"],
            )

        self.assertEqual(details["repo_id"], "Systran/faster-whisper-base")
        self.assertFalse(details["available"])
        self.assertEqual(details["source_type"], "repo")

    def test_palette_for_light_and_dark(self):
        self.assertEqual(settings.palette_for("Light Mode"), settings.LIGHT_PALETTE)
        self.assertEqual(settings.palette_for("Dark Mode"), settings.DARK_PALETTE)


class StarterModelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(turbo, "available", return_value=False))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.root / "settings.json"
        self.folder = self.root / "build" / "starter-english"
        self.enterContext(patch.object(settings, "__file__", str(self.root / "backend" / "settings.py")))
        self.enterContext(patch.object(settings.config, "MODEL_DOWNLOAD_ROOT", self.root / "cache"))
        self.files = ("config.json", "tokenizer.json", "encoder.onnx", "decoder.onnx")
        self.write_model(self.folder, self.files)
        self.marker = self.folder / "starter.json"
        self.metadata = {
            "id": "onnx-community/moonshine-tiny-ONNX",
            "revision": "abc",
            "files": {name: {"size": 1, "sha256": "0" * 64} for name in self.files},
        }
        self.marker.write_text(json.dumps(self.metadata), encoding="utf-8")

    @staticmethod
    def write_model(folder, files):
        folder.mkdir(parents=True)
        for name in files:
            (folder / name).write_bytes(b"x")

    def test_first_english_launch_only_when_balanced_is_missing_or_incomplete(self):
        self.assertEqual(settings.load_settings(self.profile)["model"], "Starter English")
        self.assertFalse(self.profile.exists())
        self.profile.write_text('{"opacity":80}', encoding="utf-8")
        repo = settings.repo_cache_dir(settings.model_tier_to_repo("Balanced"))
        (repo / "refs").mkdir(parents=True)
        (repo / "refs" / "main").write_text("abc", encoding="utf-8")
        first = settings.load_settings(self.profile)
        self.assertEqual(first["model"], settings.STARTER_MODEL)
        self.assertEqual(first["opacity"], 80)
        self.write_model(repo / "snapshots" / "abc", ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"))
        self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")
        settings.save_settings(first, self.profile)
        self.assertEqual(settings.load_settings(self.profile)["model"], settings.STARTER_MODEL)

    def test_preserves_explicit_choices_and_skips_unreadable_and_non_english_profiles(self):
        for model in settings.MODEL_CHOICES:
            self.profile.write_text(json.dumps({"model": model}), encoding="utf-8")
            self.assertEqual(settings.load_settings(self.profile)["model"], model)
        for text in ('{"language":"Auto Detect"}', '{"language":"Arabic"}', '{"language":"invalid"}', '{'):
            self.profile.write_text(text, encoding="utf-8")
            self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")
            self.assertEqual(self.profile.read_text(encoding="utf-8"), text)
        settings.persistence.read_errors.pop(self.profile, None)

    def test_requires_a_marker_and_complete_local_weights(self):
        for name in ("starter.json", *self.files):
            file = self.folder / name
            original = file.read_bytes()
            file.unlink()
            self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")
            self.assertNotIn(settings.STARTER_MODEL, settings.model_choices())
            with self.assertRaisesRegex(ValueError, "Starter English"):
                settings.local_model_path(settings.STARTER_MODEL)
            file.touch()
            self.assertFalse(settings.model_is_available_locally(settings.STARTER_MODEL))
            file.write_bytes(b"wrong size")
            self.assertFalse(settings.model_is_available_locally(settings.STARTER_MODEL))
            file.write_bytes(original)
        self.marker.write_text("{", encoding="utf-8")
        self.assertFalse(settings.model_is_available_locally(settings.STARTER_MODEL))
        self.profile.write_text('{"model":"Starter English"}', encoding="utf-8")
        self.assertEqual(settings.load_settings(self.profile)["model"], settings.STARTER_MODEL)

    def test_requires_the_expected_starter_id_and_nonempty_revision(self):
        for field, value in (("id", "wrong"), ("id", 123), ("revision", 123), ("revision", " "), ("revision", None)):
            with self.subTest(field=field, value=value):
                self.marker.write_text(json.dumps({**self.metadata, field: value}), encoding="utf-8")
                self.assertFalse(settings.model_is_available_locally(settings.STARTER_MODEL))
                self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")

    def test_cuda_only_profile_keeps_its_device_and_can_change_model_or_device(self):
        self.profile.write_text('{"device_mode":"cuda"}', encoding="utf-8")
        values = settings.load_settings(self.profile)
        self.assertEqual(values["model"], "Balanced")
        self.assertEqual(values["device_mode"], "cuda")
        self.profile.write_text('{"device_mode":"cuda","model":"Starter English"}', encoding="utf-8")
        saved = settings.load_settings(self.profile)
        self.assertEqual(saved["device_mode"], "cuda")
        self.assertEqual(saved["model"], settings.STARTER_MODEL)
        with self.assertRaisesRegex(ValueError, "Auto or CPU"):
            settings.validate_model_language(saved)
        settings.validate_model_language({**saved, "model": "Fast"})
        for mode in ("auto", "cpu"):
            self.profile.write_text(json.dumps({"device_mode": mode}), encoding="utf-8")
            self.assertEqual(settings.load_settings(self.profile)["model"], settings.STARTER_MODEL)
            settings.validate_model_language({**saved, "device_mode": mode})

    def test_bundled_metadata_and_order_do_not_advertise_a_download(self):
        choice = settings.STARTER_MODEL
        self.assertEqual(settings.model_choices(order="Speed")[0], choice)
        self.assertEqual(settings.model_choices(order="Accuracy")[-1], choice)
        self.assertEqual(settings.local_model_path(choice), self.folder)
        self.assertEqual(settings.model_tier_to_repo(choice), "")
        self.assertEqual(settings.model_tier_to_name(choice), self.metadata["id"])
        details = settings.model_tier_details(choice)
        self.assertEqual(details["source_type"], "local")
        self.assertFalse(details["custom"])
        self.assertTrue(details["available"])
        self.assertEqual(details["repo_id"], "")
        self.assertEqual(details["model_name"], self.metadata["id"])
        self.assertIn("CPU", details["description"])
        self.assertEqual(details["revision"], "abc")
        self.assertEqual(details["cache_dir"], str(self.folder))
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(self.root / "sidecar.exe")),
        ):
            self.assertEqual(settings.starter_model_dir(), self.root / "starter-english")

    def test_legacy_custom_name_wins_and_cannot_be_newly_registered_over_bundle(self):
        custom = [{"name": settings.STARTER_MODEL, "source": "org/multilingual"}]
        self.profile.write_text(json.dumps({"custom_models": custom}), encoding="utf-8")
        self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")
        values = {"model": settings.STARTER_MODEL, "language": "Arabic", "device_mode": "cuda", "custom_models": custom}
        self.profile.write_text(json.dumps(values), encoding="utf-8")
        loaded = settings.load_settings(self.profile)
        self.assertEqual(loaded["custom_models"], custom)
        self.assertEqual(loaded["model"], settings.STARTER_MODEL)
        self.assertFalse(settings.is_starter_model(loaded["model"], custom))
        self.assertEqual(settings.model_choices(custom).count(settings.STARTER_MODEL), 1)
        self.assertEqual(settings.model_tier_to_repo(loaded["model"], custom), "org/multilingual")
        self.assertEqual(settings.normalize_custom_models(custom), [])
        edited = [{"name": settings.STARTER_MODEL, "source": "org/replacement"}]
        self.assertEqual(settings.normalize_custom_models(edited, registered=custom), edited)
        settings.validate_model_language(loaded)

    def test_only_english_can_be_paired_with_the_bundled_starter(self):
        for language in settings.LANGUAGE_CHOICES:
            values = {"model": settings.STARTER_MODEL, "language": language}
            if language == "English (US)":
                settings.validate_model_language(values)
            else:
                with self.assertRaisesRegex(ValueError, "multilingual"):
                    settings.validate_model_language(values)
            settings.validate_model_language({**values, "model": "Compact Multilingual"})


class TurboModelTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = root / "settings.json"
        self.pack = root / "pack"
        self.pack.mkdir()
        self.enterContext(patch.object(settings, "starter_model_dir", return_value=root / "absent"))
        self.enterContext(patch.object(settings.config, "MODEL_DOWNLOAD_ROOT", root / "cache"))
        self.enterContext(patch.object(turbo, "pack_dir", return_value=self.pack))
        self.installed = self.enterContext(patch.object(turbo, "available", return_value=True))

    def test_installed_turbo_is_optional_and_ranked_with_the_bundled_starter(self):
        self.assertEqual(settings.load_settings(self.profile)["model"], "Balanced")
        self.assertEqual(settings.model_choices(order="Speed")[0], "Turbo Q5")
        accuracy = settings.model_choices(order="Accuracy")
        self.assertEqual(accuracy[accuracy.index("Balanced") + 1], "Turbo Q5")
        with patch.object(settings, "_starter_metadata", return_value={"revision": "abc"}):
            self.assertEqual(settings.model_choices(order="Speed")[:2], ["Starter English", "Turbo Q5"])
            self.assertEqual(settings.load_settings(self.profile)["model"], "Starter English")

    def test_metadata_includes_the_entire_local_pack_without_a_download(self):
        (self.pack / "weights").write_bytes(b"x" * 1024)
        (self.pack / "runtime").mkdir()
        (self.pack / "runtime" / "file").write_bytes(b"abc")
        self.assertEqual(settings.local_model_path("Turbo Q5"), self.pack)
        self.assertEqual(settings.model_tier_to_repo("Turbo Q5"), "")
        details = settings.model_tier_details("Turbo Q5")
        self.assertEqual(details["model_name"], "Whisper large-v3-turbo Q5")
        self.assertEqual(details["description"], "Offline multilingual Whisper Turbo for NVIDIA GPUs. Choose Auto or CUDA.")
        self.assertEqual(details["source_type"], "local")
        self.assertEqual(details["repo_id"], "")
        self.assertFalse(details["custom"])
        self.assertTrue(details["available"])
        self.assertEqual(details["cache_dir"], str(self.pack))
        self.assertEqual(details["size_bytes"], 1027)

    def test_missing_pack_is_hidden_but_an_existing_selection_is_preserved(self):
        settings.save_settings({"model": "Turbo Q5"}, self.profile)
        self.installed.return_value = False
        self.assertNotIn("Turbo Q5", settings.model_choices())
        self.assertEqual(settings.load_settings(self.profile)["model"], "Turbo Q5")
        self.assertFalse(settings.model_tier_details("Turbo Q5")["available"])
        with self.assertRaisesRegex(ValueError, "Turbo Q5"):
            settings.local_model_path("Turbo Q5")

    def test_all_languages_are_supported_but_cpu_is_not(self):
        for language in settings.LANGUAGE_CHOICES:
            values = {"model": "Turbo Q5", "language": language}
            for mode in ("auto", "cuda"):
                settings.validate_model_language({**values, "device_mode": mode})
            with self.assertRaisesRegex(ValueError, "Auto or CUDA"):
                settings.validate_model_language({**values, "device_mode": "cpu"})

    def test_legacy_custom_model_keeps_its_own_source_and_device_options(self):
        custom = [{"name": "Turbo Q5", "source": "org/model"}]
        values = {"model": "Turbo Q5", "custom_models": custom, "device_mode": "cpu"}
        self.profile.write_text(json.dumps(values), encoding="utf-8")
        loaded = settings.load_settings(self.profile)
        self.assertEqual(loaded["custom_models"], custom)
        self.assertFalse(settings.is_turbo_model(loaded["model"], custom))
        self.assertEqual(settings.model_choices(custom).count("Turbo Q5"), 1)
        self.assertEqual(settings.model_tier_to_repo(loaded["model"], custom), "org/model")
        settings.validate_model_language(loaded)
        self.assertEqual(settings.normalize_custom_models(custom), [])


class RoundTripTests(unittest.TestCase):
    def test_disconnected_custom_model_survives_reload_and_an_unrelated_save(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile = Path(temp_dir) / "settings.json"
            folder = Path(temp_dir) / "external-model"
            folder.mkdir()
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (folder / name).write_bytes(b"x")
            models = [{"name": "Portable", "source": str(folder)}]
            settings.save_settings({"model": "Portable", "custom_models": models}, profile)
            away = folder.rename(folder.with_name("disconnected"))

            reloaded = settings.load_settings(profile)
            self.assertEqual(reloaded["model"], "Portable")
            self.assertEqual(reloaded["custom_models"], models)
            self.assertFalse(settings.model_tier_details("Portable", custom_models=models)["available"])
            with self.assertRaisesRegex(ValueError, "Restore"):
                settings.local_model_path("Portable", models)
            changed = settings.merge_settings(reloaded, {"bubble_position": [20, 30]})
            settings.save_settings(changed, profile)
            self.assertEqual(settings.load_settings(profile)["custom_models"], models)
            away.rename(folder)
            self.assertEqual(settings.local_model_path("Portable", models), folder)

    def test_save_then_load_roundtrips(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            settings.save_settings({"language": "Persian", "opacity": 80}, path)
            loaded = settings.load_settings(path)
            self.assertEqual(loaded["language"], "Persian")
            self.assertEqual(loaded["opacity"], 80)

    def test_load_missing_file_returns_defaults(self):
        with (
            tempfile.TemporaryDirectory() as temp_dir,
            patch.object(settings, "starter_model_dir", return_value=Path(temp_dir)),
        ):
            loaded = settings.load_settings(Path(temp_dir) / "absent.json")
            self.assertEqual(loaded, settings.DEFAULT_SETTINGS)


class ExportTests(unittest.TestCase):
    def test_plain_export_includes_time_and_text(self):
        out = settings.format_history_export([FakeEntry("hello", "10:35 AM")], "Plain Text")
        self.assertIn("[10:35 AM]", out)
        self.assertIn("hello", out)

    def test_markdown_export_uses_headings(self):
        out = settings.format_history_export([FakeEntry("hello", "10:35 AM")], "Markdown (.md)")
        self.assertIn("## 10:35 AM", out)
        self.assertTrue(settings.export_extension("Markdown (.md)") == ".md")

    def test_empty_history_exports_empty_string(self):
        self.assertEqual(settings.format_history_export([], "Plain Text"), "")


if __name__ == "__main__":
    unittest.main()
