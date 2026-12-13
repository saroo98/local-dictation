import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import bubble_dictate as app


class PasteDeliveryTests(unittest.TestCase):
    def setUp(self):
        def inline_worker(*, target, daemon, kwargs=None):
            return SimpleNamespace(start=lambda: target(**(kwargs or {})))

        self.enterContext(patch.multiple(
            app, current_recording_session_id=7, recording=False, transcribing=False,
            waiting_for_target_click=True, latest_transcript="Example", shutting_down=False,
            paste_after_transcription=None, ignore_global_left_click_until=0, no_speech=False,
            history_write_error="", history_revision=0, operation_error="", root=None,
            pending_clipboard_sequence=None, pending_clipboard_retry=False,
        ))
        self.log = self.enterContext(patch.object(app, "log"))
        self.enterContext(patch.object(app, "log_exception"))
        self.enterContext(patch.object(app.threading, "Thread", side_effect=inline_worker))
        self.decode = self.enterContext(patch.object(app, "transcribe_audio", return_value="Example"))
        self.sleep = self.enterContext(patch.object(app.time, "sleep"))
        self.save = self.enterContext(patch.object(app, "add_transcript_to_history"))
        self.copy = self.enterContext(patch.object(app.pyperclip, "copy"))
        self.read = self.enterContext(patch.object(app.pyperclip, "paste", return_value="Example"))
        self.hotkey = self.enterContext(patch.object(app.pyautogui, "hotkey"))
        self.focus = self.enterContext(patch.object(app, "focused_editable_target", return_value=(1, (2,))))
        self.bubble = self.enterContext(patch.object(app, "set_bubble"))
        self.window_check = self.enterContext(patch.object(app, "click_is_inside_bubble", return_value=False))
        self.sequence = self.enterContext(patch.object(app.ctypes.windll.user32, "GetClipboardSequenceNumber", return_value=10))

    def transcribe(self):
        app.latest_transcript = None
        app.transcribing = True
        app.waiting_for_target_click = False
        app.process_recording([app.np.zeros(10)], 7)

    def test_idle_click_avoids_window_queries(self):
        app.waiting_for_target_click = False
        app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
        self.window_check.assert_not_called()

    def test_empty_speech_reports_no_result_and_preserves_previous_text(self):
        app.transcribing = True
        app.waiting_for_target_click = False
        self.decode.return_value = ""
        app.process_recording([app.np.zeros(10)], 7)
        state = app.control_state_data()
        self.assertTrue(state["no_speech"])
        self.assertEqual(state["latestTranscript"], "Example")
        self.assertFalse(state["waiting_for_target_click"])
        self.save.assert_not_called()
        self.copy.assert_not_called()
        self.hotkey.assert_not_called()
        self.decode.return_value = "Example"
        self.transcribe()
        self.assertFalse(app.control_state_data()["no_speech"])

    def test_click_queued_before_next_session_cannot_deliver_its_result(self):
        with patch.object(app.threading, "Thread") as thread:
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
        queued = thread.call_args.kwargs
        app.current_recording_session_id = 8
        app.latest_transcript = "Next"
        queued["target"](**queued["kwargs"])
        self.focus.assert_not_called()
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_click_during_save_cannot_deliver_before_history_and_clipboard(self):
        attempts = []

        def click(_text):
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
            attempts.append(self.hotkey.call_count)

        self.save.side_effect = self.copy.side_effect = click
        self.transcribe()
        self.assertEqual(attempts, [0, 0])
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)
        self.assertFalse(app.waiting_for_target_click)

    def test_auto_paste_has_only_the_short_pre_dispatch_guard(self):
        self.transcribe()
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)
        self.sleep.assert_called_once_with(0.04)

    def test_auto_paste_keeps_original_field_identity(self):
        def switch_fields(_audio):
            self.focus.return_value = (1, (3,))
            return "Example"

        self.decode.side_effect = switch_fields
        self.transcribe()
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_deliberate_click_during_inference_replaces_auto_target_once(self):
        def select(_audio):
            self.focus.return_value = (2, (4,))
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
            clock.return_value += 1
            return "Example"

        self.decode.side_effect = select
        with patch.object(app.time, "monotonic", return_value=10) as clock:
            self.transcribe()
        self.sleep.assert_not_called()
        self.focus.assert_called_with((10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_click_during_inference_cannot_follow_focus_to_a_third_field(self):
        def select_then_switch(_audio):
            self.focus.return_value = (2, (4,))
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
            self.focus.return_value = (3, (5,))
            return "Example"

        self.decode.side_effect = select_then_switch
        self.transcribe()
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_click_during_inference_counts_elapsed_time_toward_release_guard(self):
        def select(_audio):
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
            clock.return_value += 0.015
            return "Example"

        self.decode.side_effect = select
        with patch.object(app.time, "monotonic", return_value=10) as clock:
            self.transcribe()
        self.sleep.assert_called_once()
        self.assertAlmostEqual(self.sleep.call_args.args[0], 0.025)
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_late_auto_probe_cannot_override_a_click_or_block_inference(self):
        def click(_audio):
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)
            return "Example"

        self.decode.side_effect = click
        with patch.object(app.threading, "Thread") as workers:
            self.transcribe()
        initial, manual = (call.kwargs["target"] for call in workers.call_args_list)
        self.focus.assert_not_called()
        self.copy.assert_called_once_with("Example")
        initial()
        self.hotkey.assert_not_called()
        manual()
        self.focus.assert_called_with((10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_worker_fallback_keeps_focus_probes_off_the_caller(self):
        app.process_recording([app.np.zeros(10)], 7, allow_paste=False)
        self.focus.assert_not_called()
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_publishing_early_does_not_overwrite_a_newer_copy_from_history(self):
        published = []

        def copy_history():
            published.append((app.control_state_data()["latestTranscript"], self.save.call_count))
            self.sequence.return_value = 22

        with patch.object(app, "notify_state_changed", side_effect=copy_history):
            self.transcribe()
        self.assertEqual(published, [("Example", 1)])
        self.copy.assert_not_called()
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)

    def test_state_and_health_omit_private_paste_details(self):
        app.paste_after_transcription = app.PasteTarget(7, (100, 200), identity=(7, (1, 2)))
        app.pending_clipboard_sequence = 12345
        for data in (app.control_state_data(), app.control_health_data()):
            for name in ("pending_clipboard_sequence", "pending_clipboard_retry", "paste_after_transcription"):
                self.assertNotIn(name, data)

    def test_replacement_between_copy_and_sequence_sample_aborts_delivery(self):
        self.read.return_value = "Replacement"
        self.transcribe()
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)
        self.assertEqual(app.latest_transcript, "Example")

    def test_missing_clipboard_metadata_cannot_prevent_publication(self):
        self.sequence.side_effect = OSError("unavailable")
        self.transcribe()
        self.save.assert_called_once_with("Example")
        self.assertEqual(app.latest_transcript, "Example")
        self.assertFalse(app.transcribing)
        self.hotkey.assert_not_called()

    def test_changed_clipboard_is_neither_pasted_nor_overwritten_during_delay(self):
        self.sleep.side_effect = lambda _: setattr(self.sequence, "return_value", 11)
        self.transcribe()
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)

    def test_copy_of_another_item_cancels_pending_click_paste(self):
        self.focus.return_value = None
        self.transcribe()
        self.assertTrue(app.waiting_for_target_click)
        self.sequence.return_value = 11
        self.focus.return_value = (1, (2,))
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)
        self.assertEqual(app.latest_transcript, "Example")

    def test_click_counts_lookup_toward_release_guard_and_verifies_copy_once(self):
        self.focus.return_value = None
        self.transcribe()
        self.read.assert_not_called()
        self.focus.return_value = (1, (2,))
        with patch.object(app.time, "monotonic", side_effect=[10, 10.015]):
            app.paste_after_target_click(click_point=(10, 20))
        self.sleep.assert_called_once()
        self.assertAlmostEqual(self.sleep.call_args.args[0], 0.025)
        self.read.assert_called_once_with()
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_slow_target_lookup_adds_no_extra_click_delay(self):
        app.pending_clipboard_sequence = 10
        with patch.object(app.time, "monotonic", side_effect=[10, 10.120]):
            app.paste_after_target_click(click_point=(10, 20))
        self.sleep.assert_not_called()
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_click_waits_once_for_keyboard_focus_on_the_clicked_control(self):
        app.pending_clipboard_sequence = 10
        self.focus.side_effect = [(1, (2,)), None, (1, (2,))]
        app.paste_after_target_click(click_point=(10, 20))
        self.focus.assert_any_call((10, 20), require_focus=False)
        self.assertEqual(self.focus.call_count, 3)
        self.sleep.assert_called_with(0.04)
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_focus_retry_cannot_switch_to_another_control(self):
        app.pending_clipboard_sequence = 10
        self.focus.side_effect = [(1, (2,)), None, (1, (3,))]
        app.paste_after_target_click(click_point=(10, 20))
        self.assertEqual(self.focus.call_count, 3)
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_busy_read_retries_verification_without_rewriting_the_clipboard(self):
        self.copy.side_effect = lambda _: setattr(self.sequence, "return_value", 11)
        self.read.side_effect = [OSError("sensitive detail"), "Example"]
        self.transcribe()
        self.assertNotIn("sensitive detail", str(self.log.call_args_list))
        self.assertTrue(app.waiting_for_target_click)
        self.assertEqual(app.pending_clipboard_sequence, 11)
        self.hotkey.assert_not_called()
        app.paste_after_target_click(click_point=(10, 20))
        self.assertEqual(self.read.call_count, 2)
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)
        self.assertFalse(app.waiting_for_target_click)

    def test_copy_after_busy_read_cancels_verification_retry(self):
        self.copy.side_effect = lambda _: setattr(self.sequence, "return_value", 11)
        self.read.side_effect = OSError("busy")
        self.transcribe()
        self.assertTrue(app.waiting_for_target_click)
        self.sequence.return_value = 12
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.read.assert_called_once_with()
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)

    def test_retry_after_busy_clipboard_never_overwrites_a_copy_during_the_wait(self):
        self.copy.side_effect = [OSError("busy"), None]
        self.transcribe()
        self.assertTrue(app.waiting_for_target_click)
        self.sleep.side_effect = lambda _: setattr(self.sequence, "return_value", 11)
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)

    def test_later_user_copy_cancels_retry_after_a_busy_clipboard(self):
        self.copy.side_effect = [OSError("busy"), None]
        self.transcribe()
        self.sequence.return_value = 11
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)
        self.assertEqual(app.latest_transcript, "Example")

    def test_session_change_during_target_recheck_prevents_clipboard_overwrite(self):
        def probe(_point, *, require_focus=True):
            if self.focus.call_count == 2:
                app.current_recording_session_id = 8
            return (1, (2,))

        self.focus.side_effect = probe
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_not_called()
        self.hotkey.assert_not_called()

    def test_successful_retry_clears_clipboard_failure_but_keeps_history_warning(self):
        self.save.side_effect = OSError("disk full")
        self.copy.side_effect = [OSError("busy"), None]
        self.transcribe()
        self.assertIn("Clipboard", app.control_state_data()["error"])
        self.hotkey.assert_not_called()
        announced = []
        self.bubble.side_effect = lambda *_: announced.append(app.control_state_data()["error"])
        app.paste_after_target_click(click_point=(10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)
        state = app.control_state_data()
        self.assertEqual(state["latestTranscript"], "Example")
        self.assertNotIn("Clipboard", state["error"])
        self.assertIn("disk full", state["error"])
        self.assertEqual(announced, [state["error"]])
        self.assertFalse(state["waiting_for_target_click"])

    def test_feedback_error_after_dispatch_cannot_duplicate_paste(self):
        self.bubble.side_effect = RuntimeError("window closed")
        app.paste_after_target_click(click_point=(10, 20))
        app.paste_after_target_click(click_point=(10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)
        self.assertFalse(app.waiting_for_target_click)

    def test_clear_invalidates_an_inflight_paste_without_stopping_recording(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            with patch.object(app.config, "TRANSCRIPT_HISTORY_FILE", path):
                self.sleep.side_effect = lambda _: app.control_clear_history()
                app.paste_after_target_click(click_point=(10, 20))
                self.hotkey.assert_not_called()
                self.copy.assert_not_called()
                self.assertEqual(app.control_state_data()["latestTranscript"], "")
                self.assertFalse(app.waiting_for_target_click)
                app.current_recording_session_id = 8
                app.recording = True
                app.control_clear_history()
                self.assertEqual(app.current_recording_session_id, 8)

    def test_failed_clear_leaves_latest_transcript_and_pending_delivery(self):
        with patch.object(app.persistence, "atomic_write_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                app.control_clear_history()
        self.assertEqual(app.latest_transcript, "Example")
        self.assertTrue(app.waiting_for_target_click)
        self.assertEqual(app.history_revision, 0)

    def test_quick_history_stays_open_until_copy_succeeds(self):
        self.copy.side_effect = [OSError("busy"), None]
        with (
            patch.object(app, "quick_history_popover", object()),
            patch.object(app, "schedule_on_tk", side_effect=lambda callback: callback()),
            patch.object(app, "close_quick_history_popover") as close,
            patch.object(app.threading, "Thread") as thread,
        ):
            app.copy_quick_history_text("Example")
            thread.call_args.kwargs["target"]()
            close.assert_not_called()
            self.bubble.assert_called_with(app.config.ERROR_LABEL, app.config.ERROR_BG)
            app.copy_quick_history_text("Example")
            thread.call_args.kwargs["target"]()
            close.assert_called_once()
            self.bubble.assert_called_with(app.config.PASTED_LABEL, app.config.PASTED_BG)

    def test_history_paste_reuses_copy_off_the_tk_thread(self):
        self.read.return_value = "Earlier"
        with patch.object(app.threading, "Thread") as thread:
            app.paste_history_text("Earlier")
        self.copy.assert_not_called()
        thread.call_args.kwargs["target"]()
        self.copy.assert_called_once_with("Earlier")
        self.hotkey.assert_called_once_with("ctrl", "v", _pause=False)

    def test_clear_cancels_queued_history_copy_and_paste_even_if_session_id_stays_the_same(self):
        with patch.object(app.persistence, "atomic_write_json"), patch.object(app.threading, "Thread") as thread:
            for session, recording in ((0, False), (7, True)):
                with self.subTest(session=session):
                    app.current_recording_session_id = session
                    app.recording = recording
                    app.copy_history_text("Example")
                    copy = thread.call_args.kwargs["target"]
                    app.paste_history_text("Example")
                    paste = thread.call_args.kwargs["target"]
                    app.control_clear_history()
                    self.assertEqual(app.current_recording_session_id, session)
                    copy()
                    paste()
        self.copy.assert_not_called()
        self.hotkey.assert_not_called()

    def test_clear_during_legacy_paste_delay_cancels_injection_in_session_zero(self):
        app.current_recording_session_id = 0
        self.sleep.side_effect = lambda _: app.control_clear_history()
        with patch.object(app.persistence, "atomic_write_json"), patch.object(app.threading, "Thread") as thread:
            app.paste_history_text("Example")
            thread.call_args.kwargs["target"]()
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()

    def test_same_second_exports_do_not_replace_existing_files(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(app, "datetime") as clock,
            patch.object(app, "default_export_dir", return_value=Path(directory)),
        ):
            clock.now.return_value = datetime(2026, 1, 1)
            first = app.write_history_export("first", "Plain Text")
            second = app.write_history_export("second", "Plain Text")
            self.assertEqual(first.read_text(), "first")
            self.assertEqual(second.read_text(), "second")


class FocusIdentityTests(unittest.TestCase):
    def test_focus_must_stay_with_the_clicked_control_and_foreground_window(self):
        element = MagicMock(CurrentIsEnabled=True, CurrentControlType=50004, CurrentHasKeyboardFocus=True)
        element.GetCurrentPattern.return_value.QueryInterface.return_value.CurrentIsReadOnly = False
        element.GetRuntimeId.return_value = (2, 3)
        with (
            patch.object(app, "window_is_app_owned", return_value=False),
            patch.object(app.ctypes.windll, "user32") as user32,
            patch.object(app.comtypes, "CoInitializeEx"),
            patch.object(app.comtypes, "CoUninitialize"),
            patch("comtypes.client.GetModule"),
            patch("comtypes.client.CreateObject") as create,
        ):
            automation = create.return_value
            automation.GetFocusedElement.return_value = element
            clicked_id = automation.ElementFromPoint.return_value.GetRuntimeId
            clicked_id.return_value = (2, 3)
            user32.GetForegroundWindow.return_value = 1
            self.assertEqual(app.focused_editable_target((10, 20)), (1, (2, 3)))
            clicked_id.return_value = (2, 4)
            self.assertIsNone(app.focused_editable_target((10, 20)))
            element.CurrentHasKeyboardFocus = False
            self.assertIsNone(app.focused_editable_target())
            automation.ElementFromPoint.return_value = element
            self.assertEqual(app.focused_editable_target((10, 20), require_focus=False), (1, (2, 3)))
            self.assertIsNone(app.focused_editable_target((10, 20)))
            element.CurrentIsEnabled = False
            self.assertIsNone(app.focused_editable_target((10, 20), require_focus=False))
            element.CurrentIsEnabled = True
            element.CurrentHasKeyboardFocus = True
            user32.GetForegroundWindow.side_effect = [1, 2]
            self.assertIsNone(app.focused_editable_target())
