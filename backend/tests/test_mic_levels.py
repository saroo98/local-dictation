import threading
import unittest
from unittest.mock import Mock, patch
import weakref

import numpy as np

import mic_levels


DEVICES = {"a": ("First", {"device": 1}), "b": ("Second", {"device": 2})}


class MicLevelsTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch.object(mic_levels, "time"))
        self.clock.monotonic.return_value = 10.0
        self.timer = self.enterContext(patch.object(mic_levels.threading, "Timer"))
        self.streams = {}

        def open_input(**options):
            stream = Mock(active=True, callback=options["callback"])
            self.streams[options.get("device")] = stream
            return stream

        self.driver = Mock()
        self.driver.InputStream.side_effect = open_input
        self.meters = mic_levels.MicLevels(lambda: self.meters.expire())
        self.addCleanup(self.meters.close)

    def test_active_only_does_no_driver_work_and_sleeps_when_unwatched(self):
        self.meters.feed(None)  # Dormant path must not touch the frame.
        self.assertIsNone(self.meters.current())
        samples = np.array([[-0.75], [0.25]], dtype=np.float32)
        ref = weakref.ref(samples)
        self.meters.feed(samples)
        del samples
        self.assertIsNone(ref())
        self.assertEqual(self.meters.current(), 0.75)
        self.clock.monotonic.return_value += 1.6
        self.meters.feed(None)
        self.assertIsNone(self.meters.current())
        self.timer.assert_not_called()
        self.driver.InputStream.assert_not_called()
        self.assertFalse(self.meters.monitoring)

    def test_switch_discards_saved_peaks_even_if_callback_finishes_after_reset(self):
        self.meters.current()
        self.meters.feed(np.array([0.75]))
        samples = Mock(size=1)

        def switch():
            self.meters.reset()
            return -1.0

        samples.min.side_effect = switch
        samples.max.return_value = 1.0
        self.meters.feed(samples)
        self.assertIsNone(self.meters.current())
        self.meters.feed(np.array([-0.25]))
        self.assertEqual(self.meters.current(), 0.25)

    def test_all_reuses_selected_and_forwards_only_scalar_peaks(self):
        settings = object()
        devices = dict(DEVICES, b=("Second", {"device": 2, "extra_settings": settings}))
        self.meters.poll(self.driver, devices, "a")
        self.assertTrue(self.meters.monitoring)
        self.assertEqual(set(self.streams), {None, 2})
        self.assertIs(self.driver.InputStream.call_args.kwargs["extra_settings"], settings)
        self.meters.feed(np.array([0.25]))
        self.streams[None].callback(np.array([-2.0]), 1, None, None)
        samples = np.array([0.5, -0.625], dtype=np.float32)
        ref = weakref.ref(samples)
        self.streams[2].callback(samples, 2, None, None)
        del samples
        self.assertIsNone(ref())
        self.assertEqual(self.meters.poll(self.driver, devices, "a"),
                         {"default": 1.0, "selected": 0.25, "a": 0.25, "b": 0.625})
        self.assertEqual(self.driver.InputStream.call_count, 2)
        self.assertEqual(self.meters.current(), 0.25)
        self.meters.close()
        self.meters.close()
        self.assertFalse(self.meters.monitoring)
        for stream in self.streams.values():
            stream.close.assert_called_once()
        self.assertEqual(self.meters.current(), 0.25)

    def test_default_active_and_device_removal(self):
        self.meters.poll(self.driver, DEVICES, "")
        self.assertEqual(set(self.streams), {1, 2})
        self.meters.feed(np.array([-0.5]))
        levels = self.meters.poll(self.driver, {}, "")
        self.assertEqual(levels, {"default": 0.5, "selected": 0.5})
        for stream in self.streams.values():
            stream.close.assert_called_once()

    def test_hold_decay_and_invalid_samples(self):
        self.meters.current()
        self.meters.feed(np.array([-0.5]))
        self.clock.monotonic.return_value += 0.05
        self.meters.feed(np.array([0.0]))
        self.assertEqual(self.meters.current(), 0.5)
        self.clock.monotonic.return_value += 0.1
        self.meters.feed(np.array([0.125]))
        self.assertEqual(self.meters.current(), 0.125)
        self.clock.monotonic.return_value += 0.2
        self.meters.feed(np.array([np.nan]))
        self.assertEqual(self.meters.current(), 0.0)

    def test_busy_and_broken_inputs_do_not_disrupt_other_meters_or_retry_every_poll(self):
        busy, working = Mock(), Mock(active=True)
        busy.start.side_effect = OSError("in use")
        busy.close.side_effect = OSError("detached")
        def open_input(**options):
            if "device" not in options:
                raise OSError("missing")
            if options["device"] == 1:
                return busy
            options["callback"](np.zeros(3))
            return working

        self.driver.InputStream.side_effect = open_input
        for _ in range(2):
            self.assertEqual(self.meters.poll(self.driver, DEVICES, None), {"b": 0.0})
        self.assertEqual(self.driver.InputStream.call_count, 3)
        busy.close.assert_called_once()
        working.active = False
        self.assertEqual(self.meters.poll(self.driver, DEVICES, None), {})
        working.close.assert_called_once()

    def test_slow_open_gets_a_full_lease_and_stale_readings_are_not_silence(self):
        def open_slow(**options):
            self.clock.monotonic.return_value += 2
            self.callback = options["callback"]
            return Mock(active=True)

        self.driver.InputStream.side_effect = open_slow
        self.assertEqual(self.meters.poll(self.driver, {}, None), {})
        self.meters.expire()
        self.assertTrue(self.meters.monitoring)
        self.callback(np.zeros(3))
        self.assertEqual(self.meters.poll(self.driver, {}, None), {"default": 0})
        self.clock.monotonic.return_value += 0.4
        self.assertEqual(self.meters.poll(self.driver, {}, None), {})
        self.driver.InputStream.assert_called_once()

    def test_expiration_rechecks_deadline_under_driver_lock_and_current_does_not_extend_it(self):
        self.meters.poll(self.driver, DEVICES, "")
        delay, expire = self.timer.call_args.args
        self.assertEqual(delay, 1.5)
        self.clock.monotonic.return_value += 1.0
        self.meters.poll(self.driver, DEVICES, "")
        self.timer.assert_called_once()
        self.clock.monotonic.return_value += 0.5
        expire()
        self.assertEqual(self.timer.call_args.args[0], 1.0)
        self.streams[1].close.assert_not_called()
        self.clock.monotonic.return_value += 1.0
        self.meters.current()
        expire()
        self.assertFalse(self.meters.monitoring)
        for stream in self.streams.values():
            stream.close.assert_called_once()

    def test_no_timer_means_no_background_streams(self):
        self.timer.return_value.start.side_effect = RuntimeError("out of threads")
        self.meters.poll(self.driver, DEVICES, "")
        self.driver.InputStream.assert_not_called()


class MeterTimeoutTests(unittest.TestCase):
    def test_timer_uses_driver_context_hook(self):
        expired = threading.Event()
        lock = threading.Lock()
        driver = Mock()

        def expire():
            with lock:
                meters.expire()
                expired.set()

        with patch.object(mic_levels, "_TIMEOUT", 0.03):
            meters = mic_levels.MicLevels(expire)
            self.addCleanup(meters.close)
            with lock:
                meters.poll(driver, {}, None)
            self.assertTrue(expired.wait(2))
            driver.InputStream.return_value.close.assert_called_once()
