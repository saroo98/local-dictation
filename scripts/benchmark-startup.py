"""Measure packaged startup with the default model and an isolated profile.

Close Local Dictation first. This opens the input stream but never starts recording.
With --shell the test terminates its own desktop process to exercise job cleanup.
"""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
import uuid


def request(command, **args):
    with socket.create_connection(("127.0.0.1", 49731), timeout=0.02) as client:
        client.settimeout(2)
        client.sendall(json.dumps({"cmd": command, "args": args}).encode() + b"\n")
        with client.makefile("rb") as response:
            result = json.loads(response.readline(65536))
        if not result["ok"]:
            raise RuntimeError(result["error"])
        return result["data"]


def require_free_port():
    try:
        request("health")
    except (ConnectionRefusedError, TimeoutError):
        return
    raise RuntimeError("Another backend is running. Close it first.")


def measure(binary, profile, shell, memory, starter=False):
    require_free_port()
    token = uuid.uuid4().hex
    env = dict(os.environ, LOCAL_DICTATION_DATA_DIR=profile, HF_HUB_OFFLINE="1")
    if starter:
        env.update(HF_HOME=profile, HF_HUB_CACHE=str(Path(profile) / "empty-cache"))
    if not shell:
        env["LOCAL_DICTATION_LAUNCH_ID"] = token
    first_response = None
    start = perf_counter()
    process = subprocess.Popen([binary] if shell else [binary, "--api"], cwd=binary.parent, env=env)
    try:
        while perf_counter() - start < 120:
            if process.poll() is not None:
                raise RuntimeError(f"Process exited with code {process.returncode}")
            try:
                health = request("health")
            except (ConnectionRefusedError, TimeoutError):
                continue
            if not health["launch_id"] or (not shell and health["launch_id"] != token):
                raise RuntimeError("Unexpected backend ownership")
            elapsed = round((perf_counter() - start) * 1000, 1)
            if first_response is None:
                first_response = elapsed
            if health["error"]:
                raise RuntimeError(health["error"])
            if health["recording_ready"]:
                if starter and (health["model"] != "Starter English" or health["device"] != "cpu"):
                    raise RuntimeError("Empty-cache launch did not use the bundled CPU model.")
                result = dict(model=health["model"], device=health["device"], health_ms=first_response, ready_ms=elapsed)
                if memory:
                    import psutil
                    info = psutil.Process(health["pid"]).memory_info()
                    result.update(working_set_bytes=info.rss, peak_working_set_bytes=info.peak_wset)
                return result
            sleep(0.01)
        raise TimeoutError("Backend not ready in 120 seconds")
    finally:
        try:
            if not shell and first_response is not None and process.poll() is None:
                request("shutdown-owned-backend", launch_id=token)
                process.wait(timeout=15)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
        if shell:
            sleep(1.5)
            require_free_port()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--shell", action="store_true", help="Launch desktop executable instead of sidecar")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--starter", action="store_true", help="Use an empty model cache and require offline English readiness")
    source.add_argument("--turbo", action="store_true", help="Require the installed NVIDIA Turbo Q5 add-on")
    parser.add_argument("--memory", action="store_true", help="Include backend working set on Windows (requires psutil)")
    parser.add_argument("--device", choices=["cpu", "cuda", "auto"], default="auto")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.starter and args.device == "cuda":
        parser.error("Starter English requires CPU or Auto.")
    if args.turbo and args.device == "cpu":
        parser.error("Turbo Q5 requires CUDA or Auto.")
    with TemporaryDirectory() as profile:
        settings = {"device_mode": args.device, "hotkey": ""}
        if args.turbo:
            settings["model"] = "Turbo Q5"
        Path(profile, "settings.json").write_text(json.dumps(settings))
        for run in range(1, args.runs + 1):
            result = measure(args.binary.resolve(strict=True), profile, args.shell, args.memory, args.starter)
            if args.turbo and (result["model"] != "Turbo Q5" or result["device"] != "cuda"):
                raise RuntimeError("Launch did not use Turbo Q5 on CUDA.")
            print(json.dumps(dict(launch=run, **result)), flush=True)
