from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bubble_dictate as app
import settings
import whisper_vulkan


class ManagedModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.values = dict(settings.DEFAULT_SETTINGS, custom_models=[])
        self.enterContext(patch.multiple(app, SETTINGS=self.values, removal_token="session",
                                         model_download_status={}, recording=False, loading=False, transcribing=False))
        self.enterContext(patch.object(settings.config, "MODEL_DOWNLOAD_ROOT", self.root / "hf"))
        self.enterContext(patch.object(settings, "starter_model_dir", return_value=self.root / "starter"))
        self.enterContext(patch.object(whisper_vulkan, "model_dir", return_value=self.root / "vulkan"))
        self.enterContext(patch.object(settings, "load_settings", return_value=self.values))

    def test_deletion_requires_desktop_owner_and_idle_state(self):
        args = {"choice": "Fast", "token": "session"}
        with patch.object(app.model_removal, "remove") as remove:
            for token in (None, "", "stale"):
                with self.assertRaisesRegex(ValueError, "desktop"):
                    app.control_delete_model(dict(args, token=token))
            for field in ("recording", "loading", "transcribing"):
                with patch.object(app, field, True), self.assertRaisesRegex(ValueError, "dictation"):
                    app.control_delete_model(args)
            app.model_download_status["Balanced"] = {"status": "downloading"}
            with self.assertRaisesRegex(ValueError, "download"):
                app.control_delete_model(args)
            remove.assert_not_called()

    def test_partial_files_list_remove_and_refresh(self):
        repo = settings.repo_cache_dir(settings.MODEL_TIER_TO_REPO["Fast"])
        (repo / "blobs").mkdir(parents=True)
        (repo / "blobs" / ("f" * 40 + ".incomplete")).write_bytes(b"partial")
        app.model_download_status["Fast"] = {"status": "error"}
        before = {m["tier"]: m for m in app.control_models_data({})}
        self.assertTrue(before["Fast"]["removable"])
        self.assertFalse(before[settings.STARTER_MODEL]["available"])
        with self.assertRaisesRegex(ValueError, "another model"):
            app.control_delete_model({"choice": "Balanced", "token": "session"})
        app.control_delete_model({"choice": "Fast", "token": "session"})
        self.assertFalse(repo.exists())
        after = next(m for m in app.control_models_data({}) if m["tier"] == "Fast")
        self.assertFalse(after["removable"])
        self.assertEqual(after["download_status"], "idle")

    def test_amd_only_paths_use_the_graphics_model_directory(self):
        with (patch.object(whisper_vulkan, "available", side_effect=lambda choice: choice == "Fast"),
              patch.object(whisper_vulkan, "runtime_available", return_value=True)):
            fast = next(m for m in app.control_models_data({}) if m["tier"] == "Fast")
            self.assertTrue(fast["amd_available"])
            self.assertEqual(fast["cache_dir"], str(whisper_vulkan.model_dir()))
            self.assertEqual(app.model_path_for_choice("Fast", for_open=True), fast["cache_dir"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            app.model_path_for_choice("../other")
