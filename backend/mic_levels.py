"""Short-lived picker meters. The caller serializes driver work in its COM apartment."""

from contextlib import suppress
import math
import threading
import time

import config


_TIMEOUT = 1.5


class _Peak:
    sample = None

    def __call__(self, data, *_):
        if not data.size:
            return
        # Reduce in place without copying a frame or retaining its PortAudio buffer.
        level = max(abs(float(data.min())), abs(float(data.max())))
        level = min(level, 1.0) if math.isfinite(level) else 0.0
        now = time.monotonic()
        previous = self.sample
        # Hold short peaks across a UI poll. Publish both scalars together without a lock.
        if previous is None or level >= previous[1] or now - previous[0] >= 0.12:
            self.sample = now, level

    def read(self) -> float | None:
        sample = self.sample
        if sample is not None and time.monotonic() - sample[0] < 0.35:
            return sample[1]
        return None


def _close(stream):
    if stream is not None:
        with suppress(Exception):
            stream.close()


def _probe(sd, options):
    peak = _Peak()
    stream = None
    try:
        stream = sd.InputStream(
            samplerate=config.SAMPLE_RATE, channels=config.CHANNELS, dtype="float32",
            blocksize=config.SAMPLE_RATE // 25, callback=peak, **options,
        )
        stream.start()
        return stream, peak
    except Exception:
        _close(stream)
        return None


class MicLevels:
    def __init__(self, expire_hook):
        self._active = _Peak()
        self._watch_until = 0.0
        self._deadline = 0.0
        self._expire_hook = expire_hook
        self._timer = None
        self._probes = {}

    @property
    def monitoring(self) -> bool:
        return self._timer is not None or bool(self._probes)

    def reset(self) -> None:
        # An in-flight callback can only finish updating the old holder.
        self._active = _Peak()

    def feed(self, data) -> None:
        """Called by the real recording stream, even when idle."""
        active = self._active
        if time.monotonic() < self._watch_until:
            active(data)

    def current(self) -> float | None:
        self._watch_until = time.monotonic() + _TIMEOUT
        return self._active.read()

    def poll(self, sd, devices, selected: str | None) -> dict[str, float]:
        levels = {}
        inputs = {"default": {}, **{key: options for key, (_, options) in devices.items()}}
        if selected is not None:
            key = selected or "default"
            inputs.pop(key, None)
            level = self.current()
            if level is not None:
                levels["selected"] = levels[key] = level

        if self._timer is None:
            self._arm(_TIMEOUT)
            if self._timer is None:
                return levels
        for key in self._probes.keys() - inputs.keys():
            probe = self._probes.pop(key)
            if probe:
                _close(probe[0])
        for key, options in inputs.items():
            if key not in self._probes:
                self._probes[key] = _probe(sd, options)
            probe = self._probes[key]
            if probe is None:  # Retry failed devices only when the picker reopens.
                continue
            stream, peak = probe
            with suppress(Exception):
                if stream.active:
                    level = peak.read()
                    if level is not None:
                        levels[key] = level
                    continue
            _close(stream)
            self._probes[key] = None
        # A Bluetooth or USB device can take longer than the lease to open.
        # Start the idle timeout when the driver lock is about to be released.
        self._deadline = time.monotonic() + _TIMEOUT
        return levels

    def _arm(self, delay):
        try:
            self._timer = threading.Timer(delay, self._expire_hook)
            self._timer.daemon = True
            self._timer.start()
        except RuntimeError:
            self.close()

    def expire(self) -> None:
        """The timer hook enters the same driver context as poll() before calling here."""
        if self._timer is None:
            return
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            self.close()
        else:
            self._timer.cancel()
            self._arm(remaining)

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for probe in self._probes.values():
            if probe:
                _close(probe[0])
        self._probes.clear()
