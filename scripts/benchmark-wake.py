"""Time the shortcut callback through ingestion of a simulated 10 ms buffer.

No real microphone, model, keyboard hook, clipboard or network is used.
"""

import argparse
import json
import os
from pathlib import Path
from queue import Queue
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, sleep
from types import SimpleNamespace


def benchmark(backend):
    sys.path.insert(0, str(backend.resolve(strict=True)))
    import bubble_dictate as app

    app.root = app.create_hidden_event_root()
    app.backend_owner = "api"
    app.model, app.audio_stream = object(), SimpleNamespace(active=True)
    app.show_bubble_window = lambda: None
    app.log = lambda *args, **kwargs: None
    sample = app.np.full((160, 1), 0.1, dtype="float32")
    arrived = Queue()
    elapsed = []
    start = app.start_recording

    def simulate(source):
        start(source)
        app.audio_callback(sample, len(sample), None, None)
        with app.state_lock:
            assert app.recording and len(app.audio_chunks) == 1
            app.recording = False
            arrived.put(perf_counter())
        return True

    def run():
        for i in range(100):
            sleep(0.001 * (i % 23))
            before = perf_counter()
            app.on_hotkey_toggle()
            elapsed.append(round(1000 * (arrived.get(timeout=2) - before), 4))
        app.root.after(0, app.root.quit)

    app.start_recording = simulate
    if hasattr(app, "run_api_hotkeys"):
        Thread(target=app.run_api_hotkeys, daemon=True).start()
    else:
        app.root.after(0, app.drain_hotkey_events)
    app.root.after(1, Thread(target=run, daemon=True).start)
    app.root.after(10000, app.root.quit)
    app.root.mainloop()
    app.shutting_down = True
    app.hotkey_events.put(None)
    app.root.destroy()
    if len(elapsed) != 100:
        raise TimeoutError("Missed shortcut or callback")
    return dict(median_ms=median(elapsed), p95_ms=sorted(elapsed)[94], samples_ms=elapsed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1] / "backend")
    args = parser.parse_args()
    with TemporaryDirectory() as profile:
        os.environ["LOCAL_DICTATION_DATA_DIR"] = profile
        print(json.dumps(benchmark(args.backend)))
