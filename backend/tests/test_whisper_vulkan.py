import hashlib
from io import BytesIO
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import whisper_vulkan as vk


class VulkanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root), SystemRoot=str(self.root)))
        self.runtime = self.root / "vulkan"
        self.runtime.mkdir()
        self.enterContext(patch.object(vk.sys, "frozen", True, create=True))
        self.enterContext(patch.object(vk.sys, "executable", str(self.root / "local-dictation-backend.exe")))
        self.weights = b"fixed test weights"
        self.pin = ("ggml-test.bin", len(self.weights), hashlib.sha256(self.weights).hexdigest())
        self.enterContext(patch.dict(vk.MODELS, {"Fast": self.pin, "Turbo Q5": self.pin}))
        self.launch = self.enterContext(patch("turbo.subprocess.Popen"))
        self.download = self.enterContext(patch.object(vk, "download_file"))

    def runtime_files(self):
        (self.root / "System32").mkdir()
        (self.root / "System32/vulkan-1.dll").touch()
        (self.runtime / "turbo-worker.exe").touch()

    def test_runtime_requires_the_system_loader_and_app_worker(self):
        self.assertFalse(vk.runtime_available())
        self.runtime_files()
        self.assertTrue(vk.runtime_available())
        (self.runtime / "turbo-worker.exe").unlink()
        self.assertFalse(vk.runtime_available())
        with self.assertRaisesRegex(ValueError, "Vulkan worker"):
            vk.Vulkan("Fast")
        self.launch.assert_not_called()
        self.download.assert_not_called()

    def test_download_is_a_pinned_data_file_and_reuses_verified_weights(self):
        self.download.side_effect = lambda path, *_: path.write_bytes(self.weights)
        target = vk.download("Fast")
        self.assertEqual(target, vk.model_dir() / self.pin[0])
        self.assertTrue(vk.available("Fast"))
        self.assertEqual(vk.download("Fast"), target)
        self.download.assert_called_once_with(target, vk.REPO + self.pin[0], *self.pin[1:])
        self.assertFalse(vk.available("../outside"))
        with self.assertRaises(KeyError):
            vk.download("../outside")
        self.launch.assert_not_called()

    def test_reuses_only_the_verified_model_from_the_separate_cuda_pack(self):
        self.runtime_files()
        folder = vk.pack_dir()
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(self.weights)
        self.assertEqual(vk.download("Turbo Q5"), folder / "model.bin")
        self.download.assert_not_called()
        process = Mock(stdin=BytesIO(), stdout=BytesIO(b"OKAY"), poll=Mock(return_value=None))
        self.launch.return_value = process
        model = vk.Vulkan("Turbo Q5")
        self.addCleanup(model.close)
        self.assertEqual(self.launch.call_args.args[0], [
            str(self.runtime / "turbo-worker.exe"), str(folder / "model.bin"),
        ])
        self.assertEqual(self.launch.call_args.kwargs["cwd"], self.runtime)
        model.close()
        process.kill.assert_called_once()

    def test_corrupted_same_size_model_never_reaches_the_worker(self):
        self.runtime_files()
        vk.model_dir().mkdir(parents=True)
        vk.model_path("Fast").write_bytes(b"x" * len(self.weights))
        with self.assertRaisesRegex(ValueError, "verification failed"):
            vk.Vulkan("Fast")
        self.launch.assert_not_called()
        self.download.assert_not_called()

    def test_dev_staging_rejects_unexpected_files(self):
        script = Path(__file__).resolve().parents[2] / "scripts/prepare-vulkan.py"
        with patch.object(vk.sys, "path", list(vk.sys.path)):
            pack = runpy.run_path(str(script))
        for name in pack["OUTPUTS"]:
            (self.runtime / name).write_bytes(b"resource")
        destination = self.root / "binaries"
        pack["copy_sidecar"](self.runtime, destination)
        self.assertEqual({p.name for p in (destination / "vulkan").iterdir()}, pack["OUTPUTS"])
        (destination / "vulkan/foreign.dll").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected Vulkan resource"):
            pack["copy_sidecar"](self.runtime, destination)
