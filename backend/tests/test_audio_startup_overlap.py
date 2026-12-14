import builtins
import threading
import unittest
from unittest.mock import Mock, patch

import bubble_dictate as app


class AudioStartupTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(
            app, model=None, audio_stream=None, root=Mock(), loading=False,
            operation_error="", shutting_down=False, backend_owner="api",
            SETTINGS=dict(app.settings.DEFAULT_SETTINGS),
        ))
        self.enterContext(patch.object(app, "log_exception"))
        self.available = self.enterContext(patch.object(app.settings, "model_is_available_locally", return_value=True))
        self.load = self.enterContext(patch.object(app, "load_model"))
        self.audio = Mock(PortAudioError=ValueError)
        self.driver = Mock(return_value=self.audio)
        original = builtins.__import__

        def import_driver(name, *args, **kwargs):
            if name == "sounddevice":
                return self.driver()
            return original(name, *args, **kwargs)

        self.enterContext(patch.object(builtins, "__import__", import_driver))

    def test_driver_import_overlaps_model_load_but_stream_waits_for_both(self):
        overlap = threading.Barrier(2, timeout=2)

        def load():
            overlap.wait()
            return object()

        def driver():
            overlap.wait()
            return self.audio

        def open_stream(**kwargs):
            self.assertTrue(app.loading)
            self.assertIsNotNone(app.model)
            self.assertIs(kwargs["callback"], app.audio_callback)
            return self.audio.InputStream.return_value

        self.load.side_effect = load
        self.driver.side_effect = driver
        self.audio.InputStream.side_effect = open_stream
        app.initialize_resources(initial_recording=True)
        self.assertFalse(app.operation_error)
        self.assertFalse(app.loading)
        self.assertIs(app.audio_stream, self.audio.InputStream.return_value)
        app.audio_stream.start.assert_called_once()
        app.root.after.assert_called_once()

    def test_missing_model_skips_audio_driver(self):
        self.available.return_value = False
        self.load.side_effect = ValueError("missing model")
        app.initialize_resources()
        self.driver.assert_not_called()
        self.assertIn("missing model", app.operation_error)

    def test_model_failure_never_opens_input(self):
        self.load.side_effect = RuntimeError("warmup failed")
        app.initialize_resources(initial_recording=True)
        self.audio.InputStream.assert_not_called()
        app.root.after.assert_not_called()
        self.assertIn("warmup failed", app.operation_error)

    def test_worker_unavailable_uses_serial_path(self):
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("no more threads")):
            app.initialize_resources()
        self.load.assert_called_once()
        self.assertFalse(app.operation_error)
        app.audio_stream.start.assert_called_once()

    def test_driver_failure_keeps_loaded_model_for_retry(self):
        self.driver.side_effect = OSError("audio driver unavailable")
        app.initialize_resources()
        self.assertIn("audio driver unavailable", app.operation_error)
        self.assertIs(app.model, self.load.return_value)
        self.assertIsNone(app.audio_stream)
        self.driver.side_effect = None
        app.initialize_resources()
        self.load.assert_called_once()
        self.assertFalse(app.operation_error)
        app.audio_stream.start.assert_called_once()

    def test_shutdown_during_import_never_opens_stream(self):
        def driver():
            app.shutting_down = True
            return self.audio

        self.driver.side_effect = driver
        app.initialize_resources(initial_recording=True)
        self.audio.InputStream.assert_not_called()
        app.root.after.assert_not_called()
        self.assertFalse(app.loading)

    def test_shutdown_during_open_closes_without_starting(self):
        stream = self.audio.InputStream.return_value

        def open_stream(**kwargs):
            app.shutting_down = True
            return stream

        self.audio.InputStream.side_effect = open_stream
        app.initialize_resources(initial_recording=True)
        stream.start.assert_not_called()
        stream.close.assert_called_once()
        self.assertIsNone(app.audio_stream)
        app.root.after.assert_not_called()

    def test_shutdown_while_starting_stops_and_closes_the_unpublished_stream(self):
        stream = self.audio.InputStream.return_value
        stream.start.side_effect = lambda: setattr(app, "shutting_down", True)
        app.initialize_resources(initial_recording=True)
        stream.stop.assert_called_once()
        stream.close.assert_called_once()
        self.assertIsNone(app.audio_stream)
        app.root.after.assert_not_called()

    def test_failed_start_closes_stream_without_scheduling_capture(self):
        stream = self.audio.InputStream.return_value
        stream.start.side_effect = OSError("device busy")
        stream.close.side_effect = OSError("cleanup failed")
        app.initialize_resources(initial_recording=True)
        self.assertIsNone(app.audio_stream)
        stream.close.assert_called_once()
        self.assertIn("device busy", app.operation_error)
        app.root.after.assert_not_called()
