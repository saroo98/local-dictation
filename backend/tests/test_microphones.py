import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

import bubble_dictate as app
import settings


def device(index, name, host=1, inputs=1):
    return {"index": index, "name": name, "hostapi": host, "max_input_channels": inputs}


class MicrophoneTests(unittest.TestCase):
    def setUp(self):
        self.sd = Mock(PortAudioError=OSError, _initialized=1)
        self.sd.query_hostapis.return_value = [{"name": "MME"}, {"name": "Windows WASAPI"}]
        self.sd.query_devices.return_value = [device(3, "USB microphone")]
        self.enterContext(patch.dict(sys.modules, sounddevice=self.sd))
        self.old = Mock(active=True)
        self.model = object()
        self.enterContext(patch.multiple(
            app, SETTINGS=dict(settings.DEFAULT_SETTINGS), audio_stream=self.old, model=self.model,
            meters=app.MicLevels(app._expire_meters), meter_devices=None, removal_token="local-test",
            active_device="cpu", root=Mock(), backend_owner="api", shutting_down=False,
            recording=False, transcribing=False, loading=False, operation_error="",
            log_exception=Mock(), set_bubble=Mock(), load_model=Mock(), build_model=Mock(),
        ))
        self.addCleanup(app.meters.close)
        self.write = settings.save_settings
        self.save = self.enterContext(patch.object(settings, "save_settings"))
        self.selected = app.control_list_microphones()[0]["id"]

    def choose(self, value, **changes):
        return app.control_set_settings({"settings": {"microphone": value, **changes}})

    def levels(self, all_inputs, token="local-test"):
        request = {"cmd": "microphone-levels", "args": {"all": all_inputs, "token": token}}
        return json.loads(app.handle_control_command(json.dumps(request)))

    def test_meter_bridge_requires_desktop_session_and_explicit_scope(self):
        for args in ((True, ""), (False, "invalid"), ("false",), (None,), (1,)):
            self.assertFalse(self.levels(*args)["ok"])
        with patch.object(app, "removal_token", ""):
            self.assertFalse(self.levels(True, "")["ok"])
        self.sd.InputStream.assert_not_called()

    def test_closed_picker_reuses_real_callback_without_recording_or_opening_inputs(self):
        with patch.object(app, "audio_chunks", []):
            self.assertEqual(self.levels(False)["data"], {})
            app.audio_callback(np.array([[-0.001], [0]], dtype=np.float32), 2, None, None)
            level = self.levels(False)["data"]["selected"]
            self.assertAlmostEqual(level, 1 - 60 / 72)
            self.assertEqual(app.audio_chunks, [])
            self.assertEqual([app._meter_scale(x) for x in (0, 1e-6, 1, 2)], [0, 0, 1, 1])
        self.sd.InputStream.assert_not_called()

    def test_meter_picker_caches_devices_and_releases_them_on_busy_or_close(self):
        self.levels(False)
        app.audio_callback(np.ones((2, 1), dtype=np.float32), 2, None, None)
        self.levels(True)
        probe = self.sd.InputStream.call_args.kwargs
        self.assertEqual(probe["device"], 3)
        probe["callback"](np.array([0.01], dtype=np.float32))
        data = self.levels(True)["data"]
        self.assertEqual(data["default"], 1)
        self.assertEqual(data["selected"], 1)
        self.assertAlmostEqual(data[self.selected], 1 - 40 / 72)
        self.sd.query_devices.assert_called_once()
        self.sd.InputStream.assert_called_once()
        self.levels(False)
        self.sd.InputStream.return_value.close.assert_called_once()
        self.levels(True)
        with patch.object(app, "recording", True):
            self.assertEqual(set(self.levels(True)["data"]), {"selected"})
        self.assertFalse(app.meters.monitoring)
        self.assertEqual(self.sd.InputStream.return_value.close.call_count, 2)
        self.old.close.assert_not_called()

    def test_rescan_closes_monitors_before_portaudio_reset_and_forgets_stale_peaks(self):
        self.levels(True)
        app.audio_callback(np.ones((2, 1), dtype=np.float32), 2, None, None)
        self.sd._terminate.side_effect = lambda: self.assertFalse(app.meters.monitoring)
        app.control_list_microphones(refresh=True)
        self.sd._terminate.assert_called_once()
        self.assertEqual(self.levels(False)["data"], {})

    def test_lists_usable_inputs_once_and_distinguishes_identical_names(self):
        name = "Microphone (Studio USB Audio Interface)"
        self.sd.query_devices.return_value = [
            device(0, "Microsoft Sound Mapper - Input", 0), device(1, name[:31], 0),
            device(2, "Speakers", inputs=0), device(3, name), device(4, name),
            device(5, "Unsupported"), device(6, "Other input", 0),
        ]

        def check(**options):
            if options["device"] == 5:
                raise OSError("unsupported format")
            self.assertEqual(options["samplerate"], 16000)
            self.assertEqual(options["channels"], 1)

        self.sd.check_input_settings.side_effect = check
        choices = app.control_list_microphones()
        self.assertEqual([m["name"] for m in choices], [name, f"{name} (2)", "Other input"])
        self.assertEqual(len({m["id"] for m in choices}), 3)
        self.assertTrue(all(m["id"] and set(m) == {"name", "id"} for m in choices))
        self.sd.InputStream.assert_not_called()
        self.sd._terminate.assert_not_called()
        self.choose(choices[1]["id"])
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 4)
        self.sd.WasapiSettings.assert_called_with(auto_convert=True)

    def test_native_endpoint_id_protects_against_reusing_a_disconnected_devices_name_and_index(self):
        self.sd.query_devices.return_value = [device(3, "USB"), device(4, "USB")]
        endpoints = {3: "left", 4: "right"}
        with patch.object(app, "_wasapi_endpoint_id", side_effect=lambda sd, index: endpoints[index]):
            left, right = app.control_list_microphones()
            self.sd.query_devices.return_value = [device(3, "USB")]
            endpoints[3] = "right"
            with self.assertRaisesRegex(ValueError, "Reconnect"):
                self.choose(left["id"])
            self.sd.InputStream.assert_not_called()
            self.choose(right["id"])
            self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 3)

    def test_save_resolves_the_current_index_then_retires_old_stream_without_reloading_model(self):
        self.sd.query_devices.return_value = [device(3, "Different microphone"), device(8, "USB microphone")]
        new = self.sd.InputStream.return_value

        def save(values, **kwargs):
            self.assertTrue(app.loading)
            self.assertFalse(app.start_recording())
            self.assertEqual(values["microphone"], self.selected)
            self.assertIs(app.audio_stream, self.old)
            self.old.close.assert_not_called()
            new.start.assert_called_once()

        self.save.side_effect = save
        self.assertEqual(self.choose(self.selected)["microphone"], self.selected)
        self.assertIs(app.audio_stream, new)
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 8)
        self.assertIs(self.sd.InputStream.call_args.kwargs["callback"], app.audio_callback)
        self.assertIs(app.model, self.model)
        self.old.close.assert_called_once()
        new.close.assert_not_called()
        app.build_model.assert_not_called()
        self.assertTrue(app.control_state_data()["recording_ready"])
        self.save.side_effect = None
        self.choose(self.selected)
        self.sd.InputStream.assert_called_once()

    def test_low_latency_rejection_retries_driver_default_on_the_same_input(self):
        stream = Mock(active=True)
        self.sd.InputStream.side_effect = [OSError("buffer unsupported"), stream]
        self.choose(self.selected)
        low, default = [call.kwargs.copy() for call in self.sd.InputStream.call_args_list]
        self.assertEqual(low.pop("latency"), "low")
        self.assertEqual(low, default)
        self.assertEqual(default["device"], 3)
        self.assertIs(app.audio_stream, stream)

    def test_failed_low_latency_start_closes_stream_before_retry(self):
        rejected, fallback = Mock(), Mock(active=True)
        rejected.start.side_effect = self.sd.PortAudioError("unsupported latency")
        fallback.start.side_effect = lambda: rejected.close.assert_called_once()
        self.sd.InputStream.side_effect = [rejected, fallback]
        self.choose(self.selected)
        self.assertIs(app.audio_stream, fallback)
        fallback.close.assert_not_called()

    def test_system_default_uses_driver_default_without_an_explicit_device(self):
        app.SETTINGS["microphone"] = self.selected
        self.sd.query_devices.return_value = []
        self.assertEqual(self.choose("")["microphone"], "")
        self.assertNotIn("device", self.sd.InputStream.call_args.kwargs)
        self.old.close.assert_called_once()

    def test_saving_unchanged_input_does_not_activate_a_missing_stream(self):
        app.audio_stream = None
        self.choose("", opacity=95)
        self.sd.InputStream.assert_not_called()
        self.assertIsNone(app.audio_stream)

    def test_malformed_and_disconnected_choices_cannot_replace_a_working_input(self):
        self.sd.query_devices.return_value = []
        for value in [3, True, None, "3", "USB microphone", self.selected]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.choose(value)
        self.sd.InputStream.assert_not_called()
        self.old.close.assert_not_called()
        self.assertIs(app.audio_stream, self.old)
        self.assertEqual(app.SETTINGS["microphone"], "")
        self.save.assert_not_called()

    def test_recording_or_transcription_blocks_replacement(self):
        for busy in ("recording", "transcribing", "loading", "shutting_down"):
            with self.subTest(busy=busy), patch.object(app, busy, True):
                with self.assertRaisesRegex(ValueError, "busy"):
                    self.choose(self.selected)
                with self.assertRaisesRegex(ValueError, "busy"):
                    app.control_list_microphones(refresh=True)
        self.sd.InputStream.assert_not_called()
        self.old.close.assert_not_called()
        self.sd._terminate.assert_not_called()
        self.save.assert_not_called()

    def test_wasapi_open_and_validation_use_the_request_threads_com_apartment(self):
        ole = Mock()
        ole.CoInitializeEx.return_value = 0
        with patch.object(app.ctypes.windll, "ole32", ole):
            self.choose(self.selected)
            ole.CoInitializeEx.assert_called_once_with(None, 0)
            ole.CoUninitialize.assert_called_once()
            self.sd.query_devices.side_effect = OSError("driver lost")
            with self.assertRaisesRegex(OSError, "driver lost"):
                app.control_list_microphones()
            self.assertEqual(ole.CoUninitialize.call_count, 2)

    def test_explicit_refresh_finds_new_inputs_and_restores_previous_choice(self):
        app.SETTINGS["microphone"] = self.selected

        def reload_devices():
            self.assertTrue(app.loading)
            self.assertIsNone(app.audio_stream)
            self.old.close.assert_called_once()
            self.sd._terminate.assert_called_once()
            self.sd.query_devices.return_value = [device(3, "New microphone"), device(15, "USB microphone")]

        self.sd._initialize.side_effect = reload_devices
        refreshed = app.control_list_microphones(refresh=True)
        self.assertEqual([m["name"] for m in refreshed], ["New microphone", "USB microphone"])
        self.assertEqual(refreshed[1]["id"], self.selected)
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 15)
        self.assertTrue(app.control_state_data()["recording_ready"])
        self.assertIs(app.model, self.model)
        self.assertFalse(app.loading)
        self.save.assert_not_called()

    def test_unplug_during_refresh_returns_choices_but_never_switches_silently(self):
        app.SETTINGS["microphone"] = self.selected
        self.sd.query_devices.return_value = [device(3, "Other input")]
        refreshed = app.control_list_microphones(refresh=True)
        self.assertEqual([m["name"] for m in refreshed], ["Other input"])
        self.assertIsNone(app.audio_stream)
        self.assertIn("Reconnect", app.operation_error)
        self.sd.InputStream.assert_not_called()
        self.assertFalse(app.loading)
        self.choose(refreshed[0]["id"])
        self.assertTrue(app.microphone_active())
        self.assertFalse(app.operation_error)

    def test_refresh_with_no_stream_does_not_activate_a_microphone(self):
        app.audio_stream = None
        self.assertTrue(app.control_list_microphones(refresh=True))
        self.sd._initialize.assert_called_once()
        self.sd.InputStream.assert_not_called()

    def test_failed_start_rolls_back_combined_model_and_device_changes(self):
        app.build_model.return_value = object(), "cuda"
        new = self.sd.InputStream.return_value
        low = Mock()
        low.start.side_effect = OSError("microphone in use")
        self.sd.InputStream.side_effect = [low, new]
        new.start.side_effect = OSError("microphone in use")
        with self.assertRaisesRegex(OSError, "microphone in use"):
            self.choose(self.selected, device_mode="cuda")
        low.close.assert_called_once()
        new.close.assert_called_once()
        self.old.close.assert_not_called()
        self.assertIs(app.audio_stream, self.old)
        self.assertIs(app.model, self.model)
        self.assertEqual(app.active_device, "cpu")
        self.assertFalse(app.loading)
        self.save.assert_not_called()

    def test_failed_persistence_closes_only_candidate(self):
        self.save.side_effect = OSError("disk full")
        with self.assertRaisesRegex(OSError, "disk full"):
            self.choose(self.selected)
        self.sd.InputStream.return_value.close.assert_called_once()
        self.old.close.assert_not_called()
        self.assertIs(app.audio_stream, self.old)
        self.assertEqual(app.SETTINGS["microphone"], "")
        self.assertTrue(app.control_state_data()["recording_ready"])

    def test_disconnected_selection_retries_without_silently_recording_the_default(self):
        app.SETTINGS["microphone"] = self.selected
        self.old.active = False
        self.sd.query_devices.return_value = [device(3, "Different microphone")]
        app.initialize_resources()
        self.assertIn("Reconnect", app.operation_error)
        self.old.close.assert_called_once()
        self.assertIsNone(app.audio_stream)
        self.sd.InputStream.assert_not_called()
        self.sd.query_devices.return_value = [device(15, "USB microphone")]
        app.initialize_resources()
        self.assertTrue(app.microphone_active())
        self.assertFalse(app.operation_error)
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 15)
        self.assertEqual(self.sd._initialize.call_count, 2)
        app.load_model.assert_not_called()

    def test_without_a_working_model_save_does_not_activate_capture(self):
        app.model = None
        app.operation_error = "Model unavailable"
        self.assertEqual(self.choose(self.selected)["microphone"], self.selected)
        self.sd.InputStream.assert_not_called()
        self.old.close.assert_called_once()
        self.assertIsNone(app.audio_stream)
        self.assertEqual(app.operation_error, "Model unavailable")
        app.load_model.return_value = object()
        app.initialize_resources()
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 3)

    def test_persistence_preserves_an_unplugged_choice_and_migrates_older_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "settings.json"
            profile.write_text('{"model":"Balanced"}', encoding="utf-8")
            self.assertEqual(settings.load_settings(profile)["microphone"], "")
            self.sd.query_devices.return_value = []
            self.write({"microphone": self.selected}, profile)
            self.assertEqual(settings.load_settings(profile)["microphone"], self.selected)
            self.write({"microphone": 3}, profile)
            self.assertEqual(settings.load_settings(profile)["microphone"], "")
