import json
import runpy
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

import bubble_dictate as app
from starter import StarterEnglish, _TokenLimit, even_out_levels, speech_crops, speech_windows


class StarterTests(unittest.TestCase):
    def test_auto_uses_the_bundled_cpu_model_without_constructing_whisper(self):
        values = dict(app.settings.DEFAULT_SETTINGS, model="Starter English")
        with (
            patch.object(app.settings, "local_model_path", return_value=Path("models")),
            patch.object(app, "graphics_vendors", return_value=[]),
            patch.object(app, "StarterEnglish") as create,
            patch.object(app.os, "cpu_count", return_value=2),
            patch.object(app, "make_model") as whisper,
        ):
            model, device = app.build_model(values)
            create.assert_called_once_with(Path("models"), threads=2)
            self.assertEqual((model, device), (create.return_value, "cpu"))
            whisper.assert_not_called()

    def test_long_audio_preserves_every_sample_and_prefers_a_pause(self):
        wave_data = np.ones(80 * 16000, dtype="float32")
        wave_data[17 * 16000:18 * 16000] = 0
        blocks = list(speech_windows(wave_data))
        self.assertTrue(17 * 16000 < len(blocks[0]) < 18 * 16000)
        self.assertTrue(all(0 < len(block) <= 24 * 16000 for block in blocks))
        np.testing.assert_array_equal(np.concatenate(blocks), wave_data)
        self.assertEqual(list(speech_windows(np.array([]))), [])

    def test_quiet_background_after_speech_skips_unnecessary_decoding(self):
        model = StarterEnglish.__new__(StarterEnglish)
        model.decode = Mock(return_value="Hello.")
        audio = np.full(43 * 16000, 0.0001, dtype="float32")
        audio[:16000] = 0.1
        with patch.object(app, "model", model), patch("faster_whisper.vad.get_speech_timestamps", return_value=[]):
            self.assertEqual(app.transcribe_audio(audio), "Hello.")
        model.decode.assert_called_once()

    def test_empty_starter_decode_recovers_late_speech_above_and_below_rms_floor(self):
        # Match a 17.21-second recording, including a word after the first 15s.
        spans = [{"start": 126400, "end": 140800}, {"start": 254400, "end": 265600}]
        for rms in (0.002984, 0.01):
            with self.subTest(rms=rms):
                audio = np.zeros(275392, dtype=np.float32)
                audio[121000:142000] = 1
                audio[250000:267000] = -0.5
                audio *= rms / np.sqrt(np.mean(audio**2))
                model = StarterEnglish.__new__(StarterEnglish)
                model.decode = Mock(side_effect=["", "Call me tomorrow."])
                with (patch.object(app, "model", model), patch.object(app, "log") as log,
                      patch("faster_whisper.vad.get_speech_timestamps", return_value=spans) as detect):
                    self.assertEqual(app.transcribe_audio(audio), "Call me tomorrow.")
                    self.assertEqual(model.decode.call_count, 2)
                    full = model.decode.call_args_list[0].args[0]
                    self.assertEqual(detect.call_args.args[0].size, len(audio))
                    leveled = even_out_levels(full)
                    np.testing.assert_array_equal(model.decode.call_args.args[0],
                                                  np.r_[leveled[120000:147200], leveled[248000:272000]])
                    self.assertIn("recovered=True", log.call_args.args[0])
                    self.assertNotIn("Call me", str(log.call_args_list))

    def test_single_phrase_retains_its_original_gain_on_retry(self):
        model = StarterEnglish.__new__(StarterEnglish)
        model.decode = Mock(side_effect=["", "Recovered."])
        audio = np.full(32000, 0.05, dtype=np.float32)
        with (patch("starter.even_out_levels", return_value=audio * 2) as balance,
              patch("faster_whisper.vad.get_speech_timestamps", return_value=[{"start": 9000, "end": 22000}]) as detect):
            self.assertEqual(model.transcribe(audio, app.prepare_speech), "Recovered.")
            self.assertIs(detect.call_args.args[0], balance.return_value)
            np.testing.assert_array_equal(model.decode.call_args.args[0], audio[2600:28400])

    def test_short_phrase_retries_only_after_empty_results_and_detects_once(self):
        model = StarterEnglish.__new__(StarterEnglish)
        audio = np.full(46240, 0.00472, dtype=np.float32)
        spans = [{"start": 15872, "end": 30208}]
        for answers, lengths in [
            (["OK"], [46240]),
            (["", "OK"], [46240, 27136]),
            (["", "", "OK"], [46240, 27136, 19136]),
            (["", "", "", "OK"], [46240, 27136, 19136, 16896]),
        ]:
            model.decode = Mock(side_effect=answers)
            with patch("faster_whisper.vad.get_speech_timestamps", return_value=spans) as detect:
                self.assertEqual(model.transcribe(audio, app.prepare_speech), "OK")
                self.assertEqual([len(c.args[0]) for c in model.decode.call_args_list], lengths)
                if len(answers) > 1:
                    detect.assert_called_once()
                    self.assertEqual(detect.call_args.kwargs["speech_pad_ms"], 0)
                else:
                    detect.assert_not_called()

    def test_overlapping_context_never_repeats_words_or_retries_identical_audio(self):
        audio = np.arange(32000, dtype=np.float32)
        spans = [{"start": 3000, "end": 13000}, {"start": 16000, "end": 30000}]
        # The large margin covers the full recording. Smaller margins overlap or leave a gap.
        crops = list(speech_crops(audio, spans))
        self.assertEqual([pad for pad, _ in crops], [150, 80])
        np.testing.assert_array_equal(crops[0][1], audio[600:32000])
        np.testing.assert_array_equal(crops[1][1], np.r_[audio[1720:14280], audio[14720:31280]])

    def test_unchanged_audio_is_never_decoded_twice(self):
        audio = np.full(16000, 0.05, dtype=np.float32)
        model = StarterEnglish.__new__(StarterEnglish)
        for text, spans, calls in [("OK", [], 1), ("", [], 1), ("", [{"start": 0, "end": 16000}], 2),
                                   ("", [{"start": 1000, "end": 15000}], 1),
                                   ("", [{"start": 2000, "end": 14000}], 2)]:
            model.decode = Mock(return_value=text)
            with patch("faster_whisper.vad.get_speech_timestamps", return_value=spans) as detect:
                self.assertEqual(model.transcribe(audio, app.prepare_speech), text)
                self.assertEqual(model.decode.call_count, calls)
                self.assertEqual(detect.call_count, 0 if text else 1)

    def test_speech_up_to_stop_gets_a_silent_boundary_on_the_last_crop(self):
        audio = np.full(16000, 0.05, dtype=np.float32)
        model = StarterEnglish.__new__(StarterEnglish)
        model.decode = Mock(side_effect=['', '', '', '', 'Have fun.'])
        spans = [{"start": 9728, "end": 16000}]
        with patch("faster_whisper.vad.get_speech_timestamps", return_value=spans):
            self.assertEqual(model.transcribe(audio, app.prepare_speech), 'Have fun.')
        np.testing.assert_array_equal(model.decode.call_args.args[0], np.pad(audio[8448:], (0, 1280)))

    def test_leveling_is_local_to_mixed_volume_and_preserves_the_input(self):
        steady = np.full(16000 * 10, 0.1, dtype="float32")
        self.assertIs(even_out_levels(steady), steady)
        mixed = np.concatenate([steady, steady * 0.01])
        result = even_out_levels(mixed)
        self.assertEqual(result.dtype, np.float32)
        self.assertGreater(result[-1], mixed[-1])
        self.assertLess(result[0], mixed[0])
        self.assertLessEqual(np.max(np.abs(result)), 1)

    def test_tight_speech_can_recover_from_token_limit_without_changing_successes(self):
        audio = np.full(8368, 0.05, dtype=np.float32)
        model = StarterEnglish.__new__(StarterEnglish)
        model.decode = Mock(side_effect=[_TokenLimit(), 'I will be there.'])
        with patch("faster_whisper.vad.get_speech_timestamps", return_value=[{"start": 512, "end": 8368}]):
            self.assertEqual(model.transcribe(audio, app.prepare_speech), 'I will be there.')
        np.testing.assert_array_equal(model.decode.call_args.args[0], np.pad(audio, (0, 1280)))
        for size, spans, error in [(8368, [], _TokenLimit()), (16001, [{}], _TokenLimit()),
                                   (8368, [{}], RuntimeError('driver error'))]:
            model.decode = Mock(side_effect=error)
            with patch("faster_whisper.vad.get_speech_timestamps", return_value=spans):
                with self.assertRaises(type(error)):
                    model.transcribe(np.ones(size, dtype=np.float32), app.prepare_speech)
            model.decode.assert_called_once()

    def test_cache_is_private_to_one_utterance_and_preserves_encoder_keys(self):
        model = StarterEnglish.__new__(StarterEnglish)
        model.start, model.stop, model.limit = 1, 2, 15
        model.encoder = Mock()
        model.encoder.run.return_value = [np.ones(3)]
        model.tokenizer = Mock()
        model.tokenizer.decode.return_value = " hello "
        model.cache_keys = ["cache.encoder.key", "cache.decoder.key"]
        model.empty_cache = {k: None for k in model.cache_keys}
        steps = []

        def step(_, inputs):
            pos = len(steps) % 3
            steps.append((bool(inputs["use_cache_branch"][0]), inputs["cache.encoder.key"],
                          inputs["cache.decoder.key"]))
            token = [3, 4, 2][pos]
            return np.eye(6)[None, token:token + 1], "first" if pos == 0 else "", pos

        model.decoder = Mock()
        model.decoder.run.side_effect = step
        for _ in range(2):
            self.assertEqual(model.transcribe(np.ones(16000, dtype="float32"), app.prepare_speech), "hello")
        self.assertEqual(steps, [(False, None, None), (True, "first", 0), (True, "first", 1)] * 2)
        model.tokenizer.decode.assert_called_with([3, 4], skip_special_tokens=True)
        model.limit = 1
        with self.assertRaisesRegex(RuntimeError, "shorter"):
            model.transcribe(np.ones(16000, dtype="float32"), app.prepare_speech)


class OfflineFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.folder / "clip.wav"
        self.output = self.folder / "clip.txt"
        self.enterContext(patch.multiple(app, model=None, active_device=None, log=Mock()))
        self.load = self.enterContext(patch.object(app, "load_model", return_value=object()))
        self.decode = self.enterContext(patch.object(app, "decode_transcript", return_value="Hello café."))

    def write_wave(self, channels=1):
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((channels, 2, 16000, 0, "NONE", "NONE"))
            audio.writeframes(np.full(16000, 4096, dtype="<i2").tobytes())

    def test_local_wav_output_is_exclusive_and_does_not_touch_history_or_clipboard(self):
        self.write_wave()
        self.assertEqual(app.parse_cli_action(["--transcribe-wav", str(self.source)]), "transcribe-wav")
        with patch.object(app, "add_transcript_to_history") as add, patch.object(app.pyperclip, "copy") as copy:
            self.assertEqual(app.transcribe_wav(self.source), self.output)
            with self.assertRaises(FileExistsError):
                app.transcribe_wav(self.source)
            add.assert_not_called()
            copy.assert_not_called()
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Hello café.\n")
        np.testing.assert_allclose(self.decode.call_args.args[1], 0.125)
        self.load.assert_called_once()

    def test_stereo_and_empty_results_create_no_text_file(self):
        self.write_wave(channels=2)
        with self.assertRaisesRegex(ValueError, "mono"):
            app.transcribe_wav(self.source)
        self.load.assert_not_called()
        self.write_wave()
        self.decode.return_value = ""
        with self.assertRaisesRegex(ValueError, "No speech"):
            app.transcribe_wav(self.source)
        self.assertFalse(self.output.exists())

    def test_detected_but_unrecognized_file_reports_the_decoder_outcome(self):
        self.write_wave()
        model = StarterEnglish.__new__(StarterEnglish)
        model.decode = Mock(return_value="")
        self.load.return_value = model
        with patch("faster_whisper.vad.get_speech_timestamps", return_value=[{"start": 4000, "end": 12000}]):
            with self.assertRaisesRegex(ValueError, "Speech detected, but no transcript"):
                app.transcribe_wav(self.source)
        self.assertFalse(self.output.exists())

    def test_model_staging_is_offline_by_default_and_rejects_unverified_payloads(self):
        script = Path(__file__).resolve().parents[2] / "scripts" / "prepare-starter.py"
        stage = runpy.run_path(str(script))["stage"]
        with patch.dict(stage.__globals__, ASSETS={"example": ("https://example.org", 3,
                        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")}):
            asset = self.folder / "example"
            asset.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "damaged"):
                stage(self.folder)
            asset.write_bytes(b"abc")
            stage(self.folder)
            marker = json.loads((self.folder / "starter.json").read_text(encoding="utf-8"))
            self.assertEqual(marker["id"], app.settings.STARTER_MODEL_ID)
            (self.folder / "unexpected").touch()
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                stage(self.folder)
