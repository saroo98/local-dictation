from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

import bubble_dictate as app
import turbo


class TurboPackTests(unittest.TestCase):
    def test_dev_sidecar_honors_absolute_cuda_resource_directory(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        with patch.dict(turbo.os.environ, LOCAL_DICTATION_CUDA_DIR=str(folder)):
            self.assertEqual(turbo.cuda_dir(), folder)
        with patch.dict(turbo.os.environ, LOCAL_DICTATION_CUDA_DIR="relative"):
            self.assertTrue(turbo.cuda_dir().is_absolute())

    def test_installed_pack_requires_complete_local_files_and_app_cuda(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(turbo.os.environ, LOCALAPPDATA=str(root)))
        self.enterContext(patch.object(turbo, "cuda_dir", return_value=root / "cuda"))
        pack = turbo.pack_dir()
        self.assertFalse(turbo.available())
        pack.mkdir(parents=True)
        for name in turbo.REQUIRED_FILES:
            (pack / name).write_bytes(b"test")
        info = {"size": 4, "sha256": hashlib.sha256(b"test").hexdigest()}
        metadata = {"id": "turbo-q5-b5907", "files": dict.fromkeys(turbo.REQUIRED_FILES, info)}
        (pack / "pack.json").write_text(json.dumps(metadata), encoding="utf-8")
        self.assertFalse(turbo.available())
        turbo.cuda_dir().mkdir()
        for name in ("cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll"):
            (turbo.cuda_dir() / name).touch()
        self.assertTrue(turbo.available())
        self.assertTrue(turbo.available(launching=True))
        (pack / "unwanted.dll").touch()
        self.assertFalse(turbo.available(launching=True))
        (pack / "unwanted.dll").unlink()
        (pack / "model.bin").write_bytes(b"oops")
        later = (pack / "pack.json").stat().st_mtime + 10
        os.utime(pack / "model.bin", (later, later))
        self.assertFalse(turbo.available(launching=True))
        (pack / "model.bin").write_bytes(b"a")
        self.assertFalse(turbo.available())
        with patch.object(turbo.subprocess, "Popen") as launch, self.assertRaisesRegex(ValueError, "Restore"):
            turbo.Turbo()
        launch.assert_not_called()

    def test_cuda_only_and_existing_custom_names_keep_their_own_engine(self):
        values = dict(app.settings.DEFAULT_SETTINGS, model="Turbo Q5", device_mode="cpu")
        self.enterContext(patch.object(app, "graphics_vendors", return_value=[0x10DE]))
        with patch.object(app, "Turbo") as engine, patch.object(app, "make_cpu_model") as cpu, \
                patch.object(app, "warm_up_model"):
            with self.assertRaisesRegex(ValueError, "NVIDIA"):
                app.build_model(values)
            engine.assert_not_called()
            values["custom_models"] = [{"name": "Turbo Q5", "source": "test/legacy"}]
            self.assertEqual(app.build_model(values), (cpu.return_value, "cpu"))
            values.update(device_mode="auto", custom_models=[])
            self.assertEqual(app.build_model(values), (engine.return_value, "cuda"))
            engine.return_value.transcribe.side_effect = RuntimeError("kernel failed")
            with self.assertRaisesRegex(RuntimeError, "kernel failed"):
                app.build_model(values)
            engine.return_value.close.assert_called_once()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.worker = Mock(stdin=BytesIO(), stdout=BytesIO(), poll=Mock(return_value=None))
        self.launch = self.enterContext(patch.object(turbo.subprocess, "Popen", return_value=self.worker))
        self.enterContext(patch.object(turbo, "available", return_value=True))
        self.enterContext(patch.object(turbo, "pack_dir", return_value=Path("trusted")))
        self.enterContext(patch.object(app, "log"))

    def test_reuses_one_private_worker_and_sends_language_per_clip(self):
        message = "Hello.\nمرحبا!\n".encode("utf-8")
        self.worker.stdout = BytesIO(b"OKAY" + struct.pack("<I", len(message)) + message + bytes(4))
        model = turbo.Turbo()
        audio = np.array([0.25, 0, 0.5, 0], dtype="float32")[::2]
        self.assertEqual(model.transcribe(audio, "ar"), "Hello. مرحبا!")
        self.assertEqual(model.transcribe(audio, None), "")
        self.launch.assert_called_once()
        self.assertEqual(self.worker.stdin.getvalue(), b"".join(
            struct.pack("<I8sff", 2, code, 0.25, 0.5) for code in (b"ar", b"auto")
        ))
        model.close()
        model.close()
        self.worker.kill.assert_called_once()
        self.assertTrue(self.worker.stdin.closed and self.worker.stdout.closed)

    def test_failed_initialization_reaps_the_worker(self):
        self.worker.stdout = BytesIO(b"FAIL")
        with self.assertRaisesRegex(RuntimeError, "NVIDIA"):
            turbo.Turbo()
        self.worker.kill.assert_called_once()

    def test_incomplete_final_token_keeps_valid_text_and_worker(self):
        message = "سلام".encode("utf-8") + b"\xe0\xbd\nthere\n"
        self.worker.stdout = BytesIO(b"OKAY" + struct.pack("<I", len(message)) + message)
        current = turbo.Turbo()
        self.assertEqual(current.transcribe(np.array([1]), None), "سلام there")
        self.assertTrue(current.alive())
        current.close()

    def test_idle_exit_blocks_recording_until_retry_replaces_worker(self):
        self.worker.stdout = BytesIO(b"OKAY")
        current = turbo.Turbo()
        self.worker.poll.return_value = 1
        with patch.multiple(app, model=current, active_device="cuda", loading=False, recording=False,
                            transcribing=False, shutting_down=False, operation_error="", history_write_error="",
                            audio_stream=Mock(active=True), root=Mock()), patch.object(app, "load_model") as reload:
            self.assertFalse(app.control_health_data()["recording_ready"])
            self.assertIn("Turbo Q5", app.control_health_data()["error"])
            with self.assertRaisesRegex(ValueError, "unavailable"):
                app.control_schedule_recording_action("start-recording")
            self.assertFalse(app.start_recording())
            app.initialize_resources()
            reload.assert_called_once()
            self.assertTrue(app.control_health_data()["recording_ready"])
        current.close()

    def test_exit_during_recording_keeps_stop_and_replays_captured_samples(self):
        self.worker.stdout = BytesIO(b"OKAY")
        current = turbo.Turbo()
        self.worker.poll.return_value = 1
        other = Mock(stdin=BytesIO(), stdout=BytesIO(b"OKAY" + struct.pack("<I", 3) + b"Hi!"))
        self.launch.return_value = other
        with patch.multiple(app, model=current, recording=True):
            self.assertTrue(app.control_health_data()["recording_ready"])
        with patch.multiple(app, model=current, transcribing=True, recording=False, loading=False,
                            operation_error="", history_write_error=""):
            state = app.control_health_data()
            self.assertEqual(state["status"], "transcribing")
            self.assertEqual(state["error"], "")
        self.assertEqual(current.transcribe(np.array([0.5]), "en"), "Hi!")
        self.assertEqual(other.stdin.getvalue(), struct.pack("<I8sf", 1, b"en", 0.5))
        self.assertTrue(self.worker.stdout.closed)
        current.close()

    def test_partial_response_is_not_published_and_retry_can_reload(self):
        self.worker.stdout = BytesIO(b"OKAY" + struct.pack("<I", 30) + b"partial")
        current = turbo.Turbo()
        with patch.multiple(app, model=current, active_device="cuda"), patch.object(app, "make_cpu_model") as cpu:
            with self.assertRaisesRegex(RuntimeError, "Retry resources"):
                app.transcribe_audio(np.ones(16000, dtype="float32"))
            self.assertIsNone(app.model)
            self.assertEqual(app.active_device, "unknown")
            cpu.assert_not_called()
        self.worker.kill.assert_called_once()
