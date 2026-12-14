import queue
import tempfile
from pathlib import Path
from types import SimpleNamespace
import threading
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import bubble_dictate as app


class AudioLatencyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(
            app, root=Mock(), backend_owner='api', shutting_down=False, loading=False,
            model=object(), audio_stream=Mock(), hotkey_events=queue.SimpleQueue(),
            recording=False, transcribing=False, waiting_for_target_click=False,
            paste_after_transcription=False, operation_error='', audio_chunks=[],
            recording_session_counter=0, current_recording_session_id=0,
            recording_adc_start=None, recording_adc_end=None, pending_tail=None,
            recording_started_monotonic=None, recording_callback_chunks=0,
            recording_callback_frames=0, recording_first_audio_monotonic=None,
            recording_last_audio_monotonic=None, recording_status_events=[],
        ))
        self.log = self.enterContext(patch.object(app, 'log'))

    def test_starting_paused_warms_model_without_acquiring_input(self):
        with (patch.multiple(app, dictation_paused=True, model=None, audio_stream=None),
              patch.object(app.settings, "model_is_available_locally", return_value=False),
              patch.object(app, "load_model", return_value=object()) as load,
              patch.object(app, "_open_microphone") as open_input,
              patch.object(app, "notify_state_changed")):
            app.initialize_resources()
            load.assert_called_once()
            open_input.assert_not_called()
            self.assertTrue(app.dictation_paused)
            self.assertIsNone(app.audio_stream)
            self.assertFalse(app.loading)

    def test_pause_releases_inputs_cancels_paste_and_resumes_warm(self):
        self.enterContext(patch.multiple(
            app, dictation_paused=False, current_recording_session_id=7,
            paste_after_transcription=app.PasteTarget(7), waiting_for_target_click=True,
            pending_clipboard_sequence=10, pending_clipboard_retry=False, meters=Mock(),
            removal_token="test", latest_transcript="Keep this", history_write_error="",
        ))
        self.enterContext(patch.object(app, '_microphone_driver', return_value=nullcontext()))
        self.enterContext(patch.object(app, 'notify_state_changed'))
        initial_model, initial_stream = app.model, app.audio_stream
        new_stream = Mock(active=True)
        with patch.object(app, '_open_microphone', return_value=new_stream) as reopen:
            paused = app.control_schedule_recording_action('pause-dictation')['state']
            self.assertTrue(paused['paused'])
            self.assertFalse(paused['recording_ready'])
            self.assertFalse(paused['waiting_for_target_click'])
            self.assertIsNone(app.paste_after_transcription)
            self.assertIsNone(app.pending_clipboard_sequence)
            self.assertFalse(app.delivery_is_current(7, app.history_revision))
            self.assertIsNone(app.audio_stream)
            initial_stream.close.assert_called_once()
            app.meters.close.assert_called_once()
            self.assertEqual(app.control_microphone_levels({'all': True, 'token': 'test'}), {})
            app.on_hotkey_toggle()
            self.assertTrue(app.hotkey_events.empty())
            self.assertFalse(app.start_recording())
            with self.assertRaisesRegex(ValueError, 'Resume'):
                app.control_schedule_recording_action('start-recording')
            with self.assertRaisesRegex(ValueError, 'Resume'):
                app.control_retry_resources()
            reopen.assert_not_called()
            resumed = app.control_schedule_recording_action('resume-dictation')['state']
            self.assertFalse(resumed['paused'])
            self.assertFalse(resumed['recording'])
            self.assertTrue(resumed['recording_ready'])
            self.assertIs(app.model, initial_model)
            self.assertIs(app.audio_stream, new_stream)
            self.assertEqual(app.latest_transcript, 'Keep this')
            self.assertFalse(app.waiting_for_target_click)

    def test_pause_refuses_active_capture_and_failed_resume_stays_paused(self):
        with patch.object(app, 'recording', True), self.assertRaises(ValueError):
            app.set_dictation_paused(True)
        app.audio_stream.close.assert_not_called()
        with (patch.multiple(app, dictation_paused=True, audio_stream=None),
              patch.object(app, '_open_microphone', side_effect=ValueError('unplugged'))):
            with self.assertRaisesRegex(ValueError, 'unplugged'):
                app.set_dictation_paused(False)
            self.assertTrue(app.dictation_paused)
            self.assertFalse(app.loading)
            self.assertIsNone(app.audio_stream)

    def test_api_hotkey_wakes_without_tk_or_raising_the_hidden_window(self):
        worker = threading.Thread(target=app.run_api_hotkeys, daemon=True)
        worker.start()
        app.on_hotkey_toggle()
        app.hotkey_events.put(None)
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(app.recording)
        self.assertEqual(app.root.mock_calls, [])

    def test_hotkey_during_inference_cannot_start_later(self):
        app.transcribing = True
        app.on_hotkey_toggle()
        self.assertTrue(app.hotkey_events.empty())

    def test_delayed_shortcut_stop_cannot_reopen_the_microphone(self):
        app.start_recording()
        app.on_hotkey_toggle()
        with patch.object(app.threading, 'Thread'):
            app.control_schedule_recording_action('stop-recording')
        app.transcribing = False
        app.hotkey_events.put(None)
        app.run_api_hotkeys()
        self.assertFalse(app.recording)

    def test_control_does_not_report_a_lost_start_as_accepted(self):
        with patch.object(app, 'start_recording', return_value=False):
            with self.assertRaises(ValueError):
                app.control_schedule_recording_action('start-recording')

    def test_api_control_returns_applied_state_and_delivers_first_block_once(self):
        block = app.np.full((160, 1), 0.25, dtype='float32')
        app.audio_callback(block, len(block), None, 'idle')
        self.assertFalse(app.audio_chunks)
        self.log.assert_not_called()
        result = app.control_schedule_recording_action('start-recording')
        self.assertTrue(result['state']['recording'])
        self.log.reset_mock()
        app.audio_callback(block, len(block), None, 'input overflow')
        self.log.assert_not_called()
        block.fill(0)
        app.audio_callback(block, len(block), None, None)
        with patch.object(app.threading, 'Thread') as thread:
            result = app.control_schedule_recording_action('stop-recording')
            thread.return_value.start.assert_called_once()
            chunks, session_id = thread.call_args.kwargs['args']
        self.assertTrue(result['state']['transcribing'])
        self.assertEqual(session_id, app.current_recording_session_id)
        self.assertEqual(len(chunks), 2)
        app.np.testing.assert_array_equal(chunks[0], 0.25)
        app.np.testing.assert_array_equal(chunks[1], 0)
        self.assertEqual(app.recording_callback_frames, 320)
        self.assertIn('input overflow', str(self.log.call_args_list))
        self.assertFalse(app.audio_chunks)
        self.assertEqual(app.root.mock_calls, [])

    def test_timestamped_packet_boundaries_preserve_one_second_on_both_controls(self):
        stream = app.audio_stream
        def packet(start, size):
            samples = app.np.arange(start, start + size, dtype='float32')[:, None]
            times = SimpleNamespace(inputBufferAdcTime=100 + start / 16000,
                                    currentTime=100 + (start + size) / 16000)
            app.audio_callback(samples, size, times, None)
            samples.fill(-1)

        for mode in ('control', 'shortcut'):
            with self.subTest(mode=mode):
                stream.time = 100.
                if mode == 'control':
                    app.control_schedule_recording_action('start-recording')
                else:
                    app.toggle_recording_from_shortcut()
                packet(-240, 160)
                for start in range(-80, 15920, 160):
                    packet(start, 160)
                stream.time = 101.
                with patch.object(app.threading, 'Thread') as worker:
                    if mode == 'control':
                        app.control_schedule_recording_action('stop-recording')
                    else:
                        app.toggle_recording_from_shortcut()
                    args = worker.call_args.kwargs['args']
                self.assertTrue(app.transcribing and not app.recording)
                self.assertIsNotNone(app.pending_tail)
                packet(15920, 48)
                self.assertIsNotNone(app.pending_tail)
                packet(15968, 160)
                packet(16128, 160)
                self.assertIsNone(app.pending_tail)
                with patch.object(app, 'transcribe_audio', return_value='') as transcribe:
                    app.process_recording(*args, allow_paste=False)
                app.np.testing.assert_array_equal(transcribe.call_args.args[0].ravel(), app.np.arange(16000))

    def test_mismatched_driver_clock_never_discards_the_recording(self):
        app.audio_stream.time = 100.
        app.start_recording()
        block = app.np.ones((160, 1), dtype='float32')
        app.audio_callback(block, 160, SimpleNamespace(inputBufferAdcTime=1., currentTime=1.01), None)
        self.assertIsNone(app.recording_adc_start)
        app.np.testing.assert_array_equal(app.audio_chunks[0], block)

    def test_late_or_unreliable_packets_cannot_leak_into_a_stopped_recording(self):
        block = app.np.ones((160, 1), dtype='float32')
        for adc in (None, float('nan'), 100.03, 100.0):
            with self.subTest(adc=adc):
                app.audio_stream.time = 100.
                app.start_recording()
                app.audio_callback(block, 160, SimpleNamespace(inputBufferAdcTime=100., currentTime=100.010), None)
                app.audio_stream.time = 100.015
                with patch.object(app.threading, 'Thread') as worker:
                    app.stop_recording()
                def deliver(*_):
                    if adc is not None:
                        app.audio_callback(block, 160, SimpleNamespace(inputBufferAdcTime=adc, currentTime=100.05), None)

                with patch.object(app, 'start_target_lookup', side_effect=deliver), \
                        patch.object(app, 'transcribe_audio', return_value='') as transcribe:
                    app.process_recording(*worker.call_args.kwargs['args'])
                self.assertIsNone(app.pending_tail)
                app.np.testing.assert_array_equal(transcribe.call_args.args[0], block)

    def test_resident_logs_flush_and_rotate_while_reusing_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'dictation_session.log'
            with patch.object(app, 'session_log_file', path), patch.object(app, '_api_logs', {}), \
                    patch.object(app.config, 'SESSION_LOG_MAX_BYTES', 16):
                try:
                    app.append_text(path, 'starting')
                    handler = app._api_logs[path]
                    self.assertEqual(path.read_text().strip(), 'starting')
                    app.append_text(path, 'complete')
                    self.assertIs(app._api_logs[path], handler)
                    self.assertEqual(Path(str(path) + '.1').read_text().strip(), 'starting')
                    self.assertEqual(path.read_text().strip(), 'complete')
                finally:
                    for handler in app._api_logs.values():
                        handler.close()

    def test_no_callbacks_allows_retry_but_immediate_stop_keeps_the_stream(self):
        stream = app.audio_stream
        with patch.object(app.time, 'monotonic', return_value=10), patch.object(app.threading, 'Thread') as worker:
            app.start_recording()
            app.stop_recording()
            self.assertIs(app.audio_stream, stream)
            stream.close.assert_not_called()
            app.transcribing = False
            app.start_recording()
            app.recording_started_monotonic -= 2
            app.stop_recording()
        self.assertIsNone(app.audio_stream)
        stream.close.assert_called_once()
        self.assertFalse(app.recording or app.transcribing)
        self.assertIn('microphone', app.operation_error.lower())
        self.assertFalse(app.control_state_data()['recording_ready'])
        worker.return_value.start.assert_called_once()

    def test_worker_start_failure_keeps_audio_and_releases_busy_state(self):
        block = app.np.full((160, 1), 0.25, dtype='float32')
        app.start_recording()
        app.audio_callback(block, len(block), None, None)
        with (patch.object(app.threading, 'Thread') as worker,
              patch.object(app, 'transcribe_audio', return_value='') as transcribe,
              patch.object(app.time, 'sleep')):
            worker.return_value.start.side_effect = RuntimeError('cannot start new thread')
            app.stop_recording()
        transcribe.assert_called_once()
        app.np.testing.assert_array_equal(transcribe.call_args.args[0], block)
        self.assertFalse(app.recording or app.transcribing or app.audio_chunks)

    def test_silence_check_is_precise_at_the_minimum_recording_length(self):
        frames = int(app.config.MIN_AUDIO_SECONDS * app.config.SAMPLE_RATE)
        for level, quiet in ((0.0, True), (0.99, True), (1.0, False), (1.01, False)):
            with self.subTest(level=level):
                samples = app.np.full((frames, 1), level * app.config.MIN_AUDIO_RMS, dtype='float32')
                self.assertEqual(app.prepare_speech(samples) is None, quiet)

    def test_quiet_speech_late_in_a_recording_keeps_all_samples_and_headroom(self):
        wave = app.np.zeros(17 * app.config.SAMPLE_RATE, dtype="float32")
        wave[-app.config.SAMPLE_RATE:] = 0.001
        wave[-1] = 0.25
        with patch("faster_whisper.vad.get_speech_timestamps", side_effect=[[], [{"start": 0}]]) as vad:
            result = app.prepare_speech(wave)
        self.assertEqual(vad.call_count, 2)
        self.assertEqual(len(result), len(wave))
        self.assertAlmostEqual(result.max(), 0.95)
        self.assertGreater(result[-2], wave[-2])
        self.assertEqual(wave[-1], 0.25)

    def test_normal_audio_and_digital_silence_do_not_invoke_the_detector(self):
        wave = app.np.full(16000, 0.25, dtype="float32")
        with patch("faster_whisper.vad.get_speech_timestamps") as vad:
            self.assertTrue(app.np.shares_memory(app.prepare_speech(wave), wave))
            for level in (0, float("nan"), float("inf")):
                self.assertIsNone(app.prepare_speech(app.np.full_like(wave, level)))
        vad.assert_not_called()

    def test_quiet_background_noise_is_not_sent_to_the_decoder(self):
        noise = app.np.random.default_rng(751).normal(0, 0.001, 32000).astype("float32")
        with patch.object(app, "decode_transcript") as decode:
            self.assertEqual(app.transcribe_audio(noise), "")
        decode.assert_not_called()
