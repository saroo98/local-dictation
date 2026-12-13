import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from faster_whisper.audio import pad_or_trim

import bubble_dictate as app


class AutoDetectionTests(unittest.TestCase):
    def setUp(self):
        self.model = SimpleNamespace(
            model=SimpleNamespace(
                is_multilingual=True,
                detect_language=Mock(return_value=[[("<|fa|>", 0.98), ("<|en|>", 0.02)]]),
            ),
            encode=Mock(side_effect=lambda frames: object()),
            detect_language=Mock(return_value=("ar", 0.7, [])),
        )
        self.features = np.ones((3, 1001), dtype=np.float32)
        self.decoder = app.with_shared_first_window(self.model)

    def test_short_clip_shares_one_encode_and_leaves_model_unchanged(self):
        result = self.decoder.detect_language(features=self.features)
        self.assertEqual(result, ("fa", 0.98, [("fa", 0.98), ("en", 0.02)]))
        first = self.decoder.encode(pad_or_trim(self.features[:, :-1]))
        self.assertIs(first, self.model.model.detect_language.call_args.args[0])
        self.model.encode.assert_called_once()
        self.model.detect_language.assert_not_called()
        self.assertIsNot(first, self.decoder.encode(pad_or_trim(self.features[:, :-1])))
        self.assertEqual(self.model.encode.call_count, 2)

    def test_uncertain_short_speech_retains_the_original_language_decision(self):
        self.model.model.detect_language.return_value = [[("<|en|>", 0.32)]]
        result = self.decoder.detect_language(features=self.features, language_detection_segments=1)
        self.assertEqual(result[0], "ar")
        self.model.detect_language.assert_called_once_with(features=self.features, language_detection_segments=1)
        self.decoder.encode(pad_or_trim(self.features[:, :-1]))
        self.model.encode.assert_called_once()

    def test_long_clip_and_changed_seek_do_not_reuse_the_wrong_window(self):
        features = np.ones((3, 3800), dtype=np.float32)
        self.model.model.detect_language.return_value = [[("<|en|>", 0.32)]]
        self.decoder.detect_language(features=features)
        self.model.detect_language.assert_not_called()
        different = np.zeros((3, 3000), dtype=np.float32)
        self.decoder.encode(different)
        self.assertEqual(self.model.encode.call_count, 2)
        self.assertIs(self.model.encode.call_args.args[0], different)

    def test_fixed_language_and_english_only_models_use_the_stock_decoder(self):
        self.model.transcribe = Mock(return_value=([SimpleNamespace(text=" hello")], None))
        with patch.object(app, "with_shared_first_window") as optimize:
            for language, multilingual in (("English (US)", True), ("Auto Detect", False)):
                self.model.model.is_multilingual = multilingual
                with patch.dict(app.SETTINGS, language=language):
                    self.assertEqual(app.decode_transcript(self.model, np.zeros(10)), "hello")
            optimize.assert_not_called()
