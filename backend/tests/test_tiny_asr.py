import hashlib
import io
import json
import struct
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bubble_dictate as app
import model_removal
import settings
import tiny_asr as tiny
import tiny_asr_fp32 as fp


class TinyASRTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder))
        self.choice = next(iter(tiny.PACKS))
        self.values = dict(settings.DEFAULT_SETTINGS, model=self.choice)

    def test_catalog_download_selection_and_safe_removal(self):
        def asset(name):
            return name, 1, hashlib.sha256(b"x").hexdigest()

        with (patch.dict(tiny.PACKS, {self.choice: asset("en-fa.tzf.gz")}),
              patch.object(tiny, "VAD", asset("vad.gz")),
              patch.object(tiny, "download_file", side_effect=lambda file, *_: file.write_bytes(b"x")) as fetch,
              patch.object(settings, "load_settings", return_value=self.values)):
            models = {m["tier"]: m for m in app.control_models_data({})}
            self.assertTrue(tiny.PACKS.keys() <= models.keys())
            self.assertFalse(models[self.choice]["available"])
            folder = app._download_model_for_choice(self.choice)
            self.assertEqual(fetch.call_count, 2)
            self.assertTrue(tiny.available(self.choice, check=True))
            self.assertEqual(settings.local_model_path(self.choice), folder)
            self.assertTrue(settings.model_tier_details(self.choice)["available"])
            with self.assertRaisesRegex(ValueError, "Switch"):
                model_removal.remove(self.choice, self.values)
            (folder / "vad.gz").write_bytes(b"y")
            with self.assertRaisesRegex(ValueError, "Download"):
                tiny.TinyASR(self.choice)
            unexpected = folder / "keep"
            unexpected.touch()
            with self.assertRaisesRegex(ValueError, "unexpected"):
                model_removal.remove(self.choice, settings.DEFAULT_SETTINGS)
            unexpected.unlink()
            model_removal.remove(self.choice, settings.DEFAULT_SETTINGS)
            self.assertFalse(folder.exists())

    def test_only_supported_languages_and_cpu_execution(self):
        with patch.object(tiny, "TinyASR") as engine, patch.object(app, "graphics_vendors") as detect:
            for choice in tiny.PACKS:
                for lang in [*tiny.languages(choice), "Auto Detect"]:
                    self.assertEqual(app.build_model(dict(self.values, model=choice, language=lang)),
                                     (engine.return_value, "cpu"))
                    engine.assert_called_with(choice, lang)
            detect.assert_not_called()
            for change in [{"language": "Arabic"}, {"device_mode": "amd"}, {"device_mode": "cuda"}]:
                with self.assertRaisesRegex(ValueError, "TinyASR"):
                    app.build_model(dict(self.values, **change))

    def test_full_language_selection_and_english_lock(self):
        self.assertEqual(tiny.languages(tiny.ENGLISH_FULL), ["English (US)"])
        with patch.object(tiny.TinyASR, "_start"), patch.object(tiny.Turbo, "transcribe") as pipe:
            engine = tiny.TinyASR(tiny.ENGLISH_FULL)
            engine.transcribe(b"", None)
            pipe.assert_called_once_with(b"", "en", warmup=False)
        for choice in (tiny.KURDISH, tiny.KURDISH_FULL):
            self.assertEqual(settings.model_tier_details(choice)["tiny_languages"], ["Kurdish", *tiny.DIALECTS])
            for language, code in tiny.DIALECTS.items():
                values = dict(self.values, model=choice, language=language)
                settings.validate_model_language(values)
                self.assertEqual(settings.validate_settings(values)["language"], language)
                with patch.object(app, "SETTINGS", values):
                    self.assertEqual(app.effective_language(), code)
                with self.assertRaisesRegex(ValueError, "Kurdish Full"):
                    settings.validate_model_language(dict(values, model="Balanced"))

    def test_installed_kurdish_packs_keep_their_order(self):
        with patch.object(tiny, "available", side_effect=lambda name: name in (tiny.KURDISH, tiny.KURDISH_FULL)):
            for order, first, second in (("Speed", tiny.KURDISH, tiny.KURDISH_FULL),
                                         ("Accuracy", tiny.KURDISH_FULL, tiny.KURDISH)):
                choices = settings.model_choices(order=order)
                self.assertLess(choices.index(first), choices.index(second))

    def test_fp32_export_scales_zapformer_and_keeps_float_weights(self):
        root = Path(os.environ["LOCALAPPDATA"])
        config = dict(format="TZF7", architecture="zapformer", runtime_config={}, text_config={})
        (root / "config.json").write_text(json.dumps(config))
        (root / "tokens.json").write_text('["token"]')
        tensor = dict(dtype="F32", shape=[1, 4], data_offsets=[0, 16])
        meta = {"__metadata__": {"weight_origin": "original"},
                "simple_am_proj.weight": tensor, "encoder.encoders.0.proj.weight": tensor}
        header = json.dumps(meta).encode()
        (root / "model.safetensors").write_bytes(struct.pack("<Q", len(header)) + header
                                                + struct.pack("<4f", 3, 6, -3, 0))
        data = io.BytesIO()
        fp._export(root, data)
        self.assertTrue(data.getvalue().startswith(b"TZF7" + struct.pack("<3I", 0, 0, 1)))
        self.assertTrue(data.getvalue().endswith(struct.pack("<4fIH", 5, 10, -5, 0, 1, 5) + b"token"))
        target = root / "ku.tzf"
        target.write_bytes(b"keep")
        with patch.object(fp, "download_file"), patch.object(fp, "_export"), self.assertRaises(ValueError):
            fp.download(target, "https://example.invalid", 1, "incorrect")
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertFalse(list(root.glob("*.incomplete")))

    def test_existing_custom_registration_wins(self):
        custom = [{"name": self.choice, "source": "example/existing"}]
        old = dict(self.values, custom_models=custom)
        self.assertEqual(settings.merge_settings(settings.DEFAULT_SETTINGS, old, persisted=True), old)
        self.assertEqual(settings.model_tier_to_repo(self.choice, custom), "example/existing")
        self.assertNotIn("tiny_languages", settings.model_tier_details(self.choice, Path(os.environ["LOCALAPPDATA"]), custom))
