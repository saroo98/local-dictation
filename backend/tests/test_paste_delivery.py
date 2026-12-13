import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import bubble_dictate as app


class PasteDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(
            app, current_recording_session_id=7, recording=False, transcribing=False,
            waiting_for_target_click=True, latest_transcript="Example", shutting_down=False,
            paste_after_transcription=False, ignore_global_left_click_until=0,
            history_write_error="", history_revision=0, operation_error="", root=None,
            pending_clipboard_sequence=None,
        ))
        self.enterContext(patch.object(app, "log"))
        self.enterContext(patch.object(app, "log_exception"))
        self.enterContext(patch.object(app, "transcribe_audio", return_value="Example"))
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
        def click(_text):
            app.on_global_mouse_click(10, 20, app.mouse.Button.left, False)

        self.save.side_effect = self.copy.side_effect = click
        with patch.object(app.threading, "Thread") as worker:
            self.transcribe()
        worker.assert_not_called()
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_called_once_with("ctrl", "v")
        self.sleep.assert_called_once_with(app.AUTO_PASTE_DELAY_SECONDS)
        self.assertFalse(app.waiting_for_target_click)

    def test_auto_paste_keeps_original_field_identity(self):
        self.focus.side_effect = [(1, (2,)), (1, (3,)), (1, (3,)), (1, (3,))]
        self.transcribe()
        self.hotkey.assert_not_called()
        self.assertTrue(app.waiting_for_target_click)

    def test_replacement_between_copy_and_sequence_sample_aborts_delivery(self):
        self.read.return_value = "Replacement"
        self.transcribe()
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)
        self.assertEqual(app.latest_transcript, "Example")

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

    def test_click_keeps_release_delay_and_reuses_verified_copy(self):
        self.focus.return_value = None
        self.transcribe()
        self.focus.return_value = (1, (2,))
        app.paste_after_target_click(click_point=(10, 20))
        self.sleep.assert_called_once_with(app.config.PASTE_DELAY_SECONDS)
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_called_once_with("ctrl", "v")

    def test_retry_after_busy_clipboard_never_overwrites_a_copy_during_the_wait(self):
        self.copy.side_effect = [OSError("busy"), None]
        self.transcribe()
        self.assertTrue(app.waiting_for_target_click)
        self.sleep.side_effect = lambda _: setattr(self.sequence, "return_value", 11)
        app.paste_after_target_click(click_point=(10, 20))
        self.copy.assert_called_once_with("Example")
        self.hotkey.assert_not_called()
        self.assertFalse(app.waiting_for_target_click)

    def test_session_change_during_target_recheck_prevents_clipboard_overwrite(self):
        def probe(_point):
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
        app.paste_after_target_click(click_point=(10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v")
        state = app.control_state_data()
        self.assertEqual(state["latestTranscript"], "Example")
        self.assertNotIn("Clipboard", state["error"])
        self.assertIn("disk full", state["error"])
        self.assertFalse(state["waiting_for_target_click"])

    def test_feedback_error_after_dispatch_cannot_duplicate_paste(self):
        self.bubble.side_effect = RuntimeError("window closed")
        app.paste_after_target_click(click_point=(10, 20))
        app.paste_after_target_click(click_point=(10, 20))
        self.hotkey.assert_called_once_with("ctrl", "v")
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
        self.hotkey.assert_called_once_with("ctrl", "v")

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
            element.CurrentHasKeyboardFocus = True
            user32.GetForegroundWindow.side_effect = [1, 2]
            self.assertIsNone(app.focused_editable_target())
