from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import model_removal
import settings
import turbo
import whisper_vulkan


def write(path, data=b"model"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class ModelRemovalTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(settings.config, "MODEL_DOWNLOAD_ROOT", self.root / "hub"))
        self.enterContext(patch.object(settings, "starter_model_dir", return_value=self.root / "starter"))
        self.enterContext(patch.object(turbo, "pack_dir", return_value=self.root / "turbo"))
        self.enterContext(patch.object(whisper_vulkan, "model_dir", return_value=self.root / "vulkan"))
        self.repo = settings.repo_cache_dir(settings.MODEL_TIER_TO_REPO["Fast"])
        self.vulkan = whisper_vulkan.model_dir() / whisper_vulkan.MODELS["Fast"][0]
        self.values = {"model": "Balanced", "custom_models": []}

    def test_all_revisions_blobs_partials_and_only_selected_gpu_weights(self):
        for revision in ("a" * 40, "b" * 40):
            write(self.repo / "snapshots" / revision / "model.bin")
            write(self.repo / "snapshots" / revision / "vocabulary.txt")
        write(self.repo / "refs/main", b"a" * 40)
        write(self.repo / "refs/refs/pr/2", b"b" * 40)
        write(self.repo / ".no_exist" / ("a" * 40) / "tokenizer.json", b"")
        for name in ("a" * 40, "b" * 64, "a" * 64 + ".incomplete", "c" * 40 + ".0abc1234.incomplete"):
            write(self.repo / "blobs" / name)
        write(self.vulkan)
        partial = write(self.vulkan.with_name(self.vulkan.name + ".ab12_345.incomplete"))
        other = write(self.vulkan.parent / whisper_vulkan.MODELS["Balanced"][0])
        model_removal.remove("Fast", self.values)
        self.assertFalse(self.repo.exists())
        self.assertFalse(self.vulkan.exists())
        self.assertFalse(partial.exists())
        self.assertEqual(other.read_bytes(), b"model")

    def test_validates_all_variants_before_deleting_anything(self):
        snapshot = write(self.repo / "snapshots" / ("a" * 40) / "model.bin")
        for path in (snapshot.parent / "notes.txt", self.repo / "blobs/user.txt",
                     self.repo / "refs/user.txt", self.repo / "other", self.vulkan / "user.txt"):
            with self.subTest(path=path):
                write(path)
                with self.assertRaises(ValueError):
                    model_removal.remove("Fast", self.values)
                self.assertTrue(snapshot.exists())
                self.assertTrue(path.exists())
                path.unlink()

    def test_flat_packs_reject_directories_named_after_assets(self):
        for choice, folder, name in ((settings.STARTER_MODEL, settings.starter_model_dir(), "config.json"),
                                     (settings.TURBO_MODEL, turbo.pack_dir(), "model.bin")):
            with self.subTest(choice=choice):
                nested = write(folder / name / "notes.txt")
                partial = write(folder / (name + ".a1234567.incomplete"))
                with self.assertRaises(ValueError):
                    model_removal.remove(choice, self.values)
                self.assertTrue(nested.exists())
                self.assertTrue(partial.exists())
                nested.unlink()
                nested.parent.rmdir()
                write(folder / name)
                model_removal.remove(choice, self.values)
                self.assertFalse(folder.exists())

    def test_imports_and_shared_repositories_are_unregister_only(self):
        snapshot = write(self.repo / "snapshots" / ("a" * 40) / "model.bin")
        for source in (settings.MODEL_TIER_TO_REPO["Fast"], str(snapshot.parent)):
            with self.subTest(source=source):
                custom = [{"name": "Alias", "source": source}]
                self.values["custom_models"] = custom
                self.assertEqual(model_removal.locations("Alias", custom), [])
                model_removal.remove("Alias", self.values)
                with self.assertRaisesRegex(ValueError, "registered"):
                    model_removal.remove("Fast", self.values)
                self.assertTrue(snapshot.exists())

    def test_duplicate_custom_repositories_only_delete_on_last_registration(self):
        source = "org/custom"
        folder = settings.repo_cache_dir(source)
        snapshot = write(folder / "snapshots" / ("a" * 40) / "model.bin")
        custom = [{"name": choice, "source": source} for choice in ["First", "Second"]]
        self.values["custom_models"] = custom
        model_removal.remove("First", self.values)
        self.assertTrue(snapshot.exists())
        custom.pop(0)
        model_removal.remove("Second", self.values)
        self.assertFalse(folder.exists())

    def test_ambiguous_cache_keys_can_only_be_unregistered(self):
        for source in (settings.MODEL_TIER_TO_REPO["Fast"] + ".", "org--other/repo"):
            custom = [{"name": "Alias", "source": source}]
            with self.subTest(source=source):
                self.assertEqual(model_removal.locations("Alias", custom), [])

    def test_files_added_during_removal_survive(self):
        folder = settings.starter_model_dir()
        write(folder / "config.json")
        notes = folder / "notes.txt"
        unlink = Path.unlink

        def concurrent_write(path):
            write(notes)
            unlink(path)

        with patch.object(Path, "unlink", concurrent_write), self.assertRaises(OSError):
            model_removal.remove(settings.STARTER_MODEL, self.values)
        self.assertTrue(notes.exists())

    def test_active_and_unknown_choices_are_rejected(self):
        target = write(self.vulkan)
        self.values["model"] = "Fast"
        for choice in ("Fast", str(target), "Unknown"):
            with self.subTest(choice=choice), self.assertRaises(ValueError):
                model_removal.remove(choice, self.values)
        self.assertTrue(target.exists())

    def test_only_snapshot_links_to_cache_blobs_are_allowed(self):
        blob = write(self.repo / "blobs" / ("c" * 64))
        other = write(self.root / "personal.txt")
        link = self.repo / "snapshots" / ("a" * 40) / "model.bin"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(other)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            self.skipTest("Creating a symlink requires Windows Developer Mode.")
        with self.assertRaises(ValueError):
            model_removal.remove("Fast", self.values)
        self.assertTrue(blob.exists())
        link.unlink()
        link.symlink_to(Path("../../blobs") / blob.name)
        model_removal.remove("Fast", self.values)
        self.assertFalse(self.repo.exists())
        self.assertEqual(other.read_bytes(), b"model")
