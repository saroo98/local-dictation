import json
import sys
import threading
import unittest
from unittest.mock import Mock, patch

import bubble_dictate as app


class CpuCacheTests(unittest.TestCase):
    def test_small_or_busy_machines_keep_the_small_cache(self):
        for available, load, expected in ((2, 30, 64), (9, 80, 64), (8, 69, 512)):
            def read(pointer):
                status = pointer._obj
                self.assertEqual(status.length, 64)
                status.available_physical = available * 1024**3
                status.load_percent = load
                return 1

            with patch.object(app.ctypes.windll.kernel32, 'GlobalMemoryStatusEx', side_effect=read):
                self.assertEqual(app.cpu_cache_mb(), expected)

    def test_unknown_memory_does_not_expand_cache(self):
        with patch.object(app.ctypes.windll.kernel32, 'GlobalMemoryStatusEx', side_effect=[0, OSError()]):
            self.assertEqual(app.cpu_cache_mb(), 64)
            self.assertEqual(app.cpu_cache_mb(), 64)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(
            app, root=Mock(), backend_owner="api", model=Mock(), active_device="cuda",
            audio_stream=Mock(active=True), loading=False, recording=False, transcribing=False,
            shutting_down=False, operation_error="", history_write_error="", latest_transcript="Private",
            SETTINGS=dict(app.settings.DEFAULT_SETTINGS),
        ))
        self.enterContext(patch.object(app, "log_exception"))

    def test_utility_windows_receive_state_without_transcript(self):
        for args, expected in (({}, "Private"), ({"include_transcript": False}, "")):
            response = json.loads(app.handle_control_command(json.dumps({"cmd": "get-state", "args": args})))
            self.assertEqual(response["data"]["latestTranscript"], expected)
            self.assertTrue(response["data"]["recording_ready"])
        self.assertFalse(json.loads(app.handle_control_command(
            '{"cmd":"get-state","args":{"include_transcript":"false"}}'
        ))["ok"])

    def test_inactive_input_allows_stop_then_reopens_without_loading_a_second_model(self):
        stale = app.audio_stream
        stale.active = False
        self.assertFalse(app.control_state_data()["recording_ready"])
        self.assertFalse(app.start_recording())
        app.recording = True
        self.assertTrue(app.control_state_data()["recording_ready"])
        with patch.object(app, "stop_recording") as stop:
            app.control_schedule_recording_action("toggle-recording")
            stop.assert_called_once()
        app.recording = False
        sd = Mock()
        with patch.dict(sys.modules, sounddevice=sd), patch.object(app, "load_model") as load:
            app.initialize_resources()
        load.assert_not_called()
        stale.close.assert_called_once()
        sd.InputStream.return_value.start.assert_called_once()
        self.assertTrue(app.control_state_data()["recording_ready"])
        self.assertFalse(app.operation_error)

    def test_revision_wait_wakes_on_shortcut_and_does_not_hold_recording_lock(self):
        revision = app.control_state_data()["state_revision"]
        entered = threading.Event()
        received = []
        real_wait = app.state_changed.wait_for

        def wait(*args, **kwargs):
            entered.set()
            return real_wait(*args, **kwargs)

        with patch.object(app.state_changed, "wait_for", side_effect=wait), patch.object(app, "log"):
            observer = threading.Thread(target=lambda: received.append(app.control_state_data(after_revision=revision)))
            observer.start()
            self.assertTrue(entered.wait(1))
            self.assertTrue(app.start_recording())
            observer.join(0.5)
            self.assertFalse(observer.is_alive())
        self.assertTrue(received[0]["recording"])
        self.assertGreater(received[0]["state_revision"], revision)

    def test_only_auto_memory_failure_tries_lower_memory_cuda_before_cpu(self):
        candidate = object()
        with (patch.object(app, "graphics_vendors", return_value=[0x10DE]),
              patch.object(app, "make_cuda_model", side_effect=RuntimeError("CUDA out of memory")),
              patch.object(app, "make_model", return_value=candidate) as smaller,
              patch.object(app, "make_cpu_model") as cpu, patch.object(app, "warm_up_model") as warm):
            self.assertEqual(app.build_model(app.SETTINGS), (candidate, "cuda"))
            smaller.assert_called_once_with(app.SETTINGS, "cuda", "int8_float16")
            warm.assert_called_once_with(candidate, app.SETTINGS)
            cpu.assert_not_called()
            with self.assertRaises(RuntimeError):
                app.build_model({**app.SETTINGS, "device_mode": "cuda"})
            smaller.assert_called_once()

    def test_auto_retries_the_same_recording_if_full_cuda_decode_exhausts_memory(self):
        def fail_during_decode():
            yield Mock(text="partial result")
            raise RuntimeError("CUDA failed with error out of memory")

        gpu = app.model
        gpu.transcribe.return_value = fail_during_decode(), None
        audio = app.np.ones(app.config.SAMPLE_RATE, dtype="float32")
        cpu = Mock()
        cpu.transcribe.return_value = [Mock(text="complete result")], None
        with patch.object(app, "make_cpu_model", return_value=cpu):
            self.assertEqual(app.transcribe_audio(audio), "complete result")
        self.assertIs(gpu.transcribe.call_args.args[0], cpu.transcribe.call_args.args[0])
        self.assertIs(app.model, cpu)
        self.assertEqual(app.active_device, "cpu")
        self.assertEqual(app.SETTINGS["device_mode"], "auto")

    def test_decode_preserves_explicit_cuda_and_the_previous_model_on_failed_recovery(self):
        audio = app.np.ones(app.config.SAMPLE_RATE, dtype="float32")
        gpu = app.model
        with patch.object(app, "make_cpu_model", side_effect=RuntimeError("CPU unavailable")) as cpu:
            for mode, reason in (("cuda", "out of memory"), ("auto", "invalid input")):
                app.SETTINGS["device_mode"] = mode
                gpu.transcribe.side_effect = RuntimeError(reason)
                with self.assertRaisesRegex(RuntimeError, reason):
                    app.transcribe_audio(audio)
            cpu.assert_not_called()
            gpu.transcribe.side_effect = RuntimeError("CUDA out of memory")
            with self.assertRaisesRegex(RuntimeError, "CPU unavailable"):
                app.transcribe_audio(audio)
        self.assertIs(app.model, gpu)
        self.assertEqual(app.active_device, "cuda")

    def test_retry_rolls_back_reservation_if_thread_cannot_start(self):
        with patch.object(app.threading, "Thread", side_effect=RuntimeError("no threads")):
            with self.assertRaises(RuntimeError):
                app.control_retry_resources()
        self.assertFalse(app.loading)

    def test_switching_between_auto_and_active_cuda_reuses_weights(self):
        with patch.object(app, "build_model") as build, patch.object(app.settings, "save_settings"):
            for mode in ("cuda", "auto"):
                app.control_set_settings({"settings": {"device_mode": mode}})
                self.assertEqual(app.SETTINGS["device_mode"], mode)
            build.assert_not_called()

    def test_replacing_selected_custom_model_source_loads_the_new_weights(self):
        app.SETTINGS.update(model="Local", custom_models=[{"name": "Local", "source": "org/old"}])
        candidate = object()
        with patch.object(app, "build_model", return_value=(candidate, "cpu")), patch.object(app.settings, "save_settings"):
            app.control_set_settings({"settings": {"custom_models": [{"name": "Local", "source": "org/new"}]}})
        self.assertIs(app.model, candidate)

    def test_probe_uses_both_inference_stages_and_propagates_decoder_failure(self):
        model = app.model
        model.hf_tokenizer.token_to_id.return_value = 1
        model.model.generate.side_effect = RuntimeError("decoder unavailable")
        with self.assertRaisesRegex(RuntimeError, "decoder unavailable"):
            app.warm_up_model(model, {"language": "Auto Detect"})
        self.assertLess(model.feature_extractor.call_args.args[0].size, app.config.SAMPLE_RATE)
        model.encode.assert_called_once_with(model.feature_extractor.return_value)
        model.model.detect_language.assert_called_once_with(model.encode.return_value)
        self.assertIs(model.model.generate.call_args.args[0], model.encode.return_value)
