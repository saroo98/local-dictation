import unittest
from unittest.mock import patch

import bubble_dictate as app


class AutoDeviceTests(unittest.TestCase):
    def setUp(self):
        self.values = dict(app.settings.DEFAULT_SETTINGS, model="Fast", device_mode="auto")
        self.vendors = self.enterContext(patch.object(app, "graphics_vendors", return_value=[0x1002]))
        self.local = self.enterContext(patch.object(app.settings, "model_is_available_locally", return_value=True))
        self.amd = self.enterContext(patch.object(app.whisper_vulkan, "available", return_value=True))
        self.enterContext(patch.object(app.whisper_vulkan, "runtime_available", return_value=True))
        self.vulkan = self.enterContext(patch.object(app.whisper_vulkan, "Vulkan"))
        self.cuda = self.enterContext(patch.object(app, "make_cuda_model"))
        self.cpu = self.enterContext(patch.object(app, "make_cpu_model"))
        self.enterContext(patch.object(app, "warm_up_model"))
        self.enterContext(patch.object(app, "log"))

    def test_radeon_uses_installed_vulkan_even_without_standard_weights(self):
        self.local.return_value = False
        self.assertEqual(app.build_model(self.values), (self.vulkan.return_value, "amd"))
        self.vulkan.return_value.transcribe.assert_called_once()
        self.cuda.assert_not_called()
        self.cpu.assert_not_called()
        self.assertEqual(self.values["device_mode"], "auto")

    def test_radeon_no_pack_or_failed_warmup_uses_cpu_without_cuda(self):
        self.vulkan.return_value.transcribe.side_effect = RuntimeError("driver")
        self.assertEqual(app.build_model(self.values)[1], "cpu")
        self.vulkan.return_value.close.assert_called_once()
        self.amd.return_value = False
        self.assertEqual(app.build_model(self.values)[1], "cpu")
        self.vulkan.assert_called_once()
        self.cuda.assert_not_called()

    def test_no_discrete_gpu_and_manual_cpu_skip_accelerators(self):
        self.vendors.return_value = [0x8086]
        self.assertEqual(app.build_model(self.values)[1], "cpu")
        self.vendors.return_value = [0x1002, 0x10DE]
        self.assertEqual(app.build_model(dict(self.values, device_mode="cpu"))[1], "cpu")
        self.cuda.assert_not_called()
        self.vulkan.assert_not_called()
        self.assertEqual(app.build_model(self.values)[1], "cuda")

    def test_starter_uses_directml_on_amd_and_recovers_on_cpu(self):
        with (patch.object(app.settings, "local_model_path", return_value="starter"),
              patch.object(app, "StarterEnglish", side_effect=[object(), RuntimeError(), object()]) as engine):
            values = dict(self.values, model="Starter English")
            self.assertEqual(app.build_model(values)[1], "amd")
            self.assertTrue(engine.call_args.kwargs["amd"])
            self.assertEqual(app.build_model(values)[1], "cpu")
            self.assertNotIn("amd", engine.call_args.kwargs)
        self.cuda.assert_not_called()
