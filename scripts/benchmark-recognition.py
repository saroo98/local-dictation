"""Time the Windows backend on fixed synthetic English speech. Requires a local model.

Run once per backend and device. Compare only runs with matching audio hashes.
Only the short clip's first_ms is the first speech inference after model warm-up.
"""

import argparse
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch


PHRASES = {
    "short": "Call me tomorrow.",
    "medium": "Please send me the final report before the meeting tomorrow morning.",
    "long": (
        "The train arrives at the station just after lunch. If the weather stays dry, "
        "we can walk across the river and meet the rest of the team at the little "
        "park next to the library."
    ),
}


def synthetic_speech():
    from comtypes.client import CreateObject
    import numpy as np

    voice = CreateObject("SAPI.SpVoice", dynamic=True)
    voices = voice.GetVoices("Language=409")  # US English
    if not voices.Count:
        voices = voice.GetVoices("Language=809")  # UK English
    if not voices.Count:
        raise RuntimeError("An English (US or UK) Windows SAPI voice is required.")
    voice.Voice = voices.Item(0)
    voice.Rate = 0
    voice.Volume = 100
    clips = []
    for label, phrase in PHRASES.items():
        stream = CreateObject("SAPI.SpMemoryStream", dynamic=True)
        stream.Format.Type = 18  # SAFT16kHz16BitMono
        voice.AudioOutputStream = stream
        voice.Speak(phrase, 0)
        pcm = bytes(stream.GetData())
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        clips.append((label, audio, sha256(pcm).hexdigest()))
    return voice.Voice.GetDescription(), clips


def word_error_rate(reference, transcript):
    """Word-level edit distance divided by reference length, ignoring case and punctuation."""
    words = re.findall(r"\w+", reference.casefold())
    heard = re.findall(r"\w+", transcript.casefold())
    previous = list(range(len(heard) + 1))
    for i, word in enumerate(words, 1):
        row = [i]
        for j, candidate in enumerate(heard, 1):
            row.append(min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (word != candidate)))
        previous = row
    return round(previous[-1] / len(words), 5)


def timed(function, *args, **kwargs):
    start = perf_counter()
    result = function(*args, **kwargs)
    return result, round((perf_counter() - start) * 1000, 3)


def libri_clips(path):
    import pyarrow.parquet as pq
    from faster_whisper import decode_audio

    for row in pq.read_table(path, columns=["audio", "text"]).to_pylist():
        yield decode_audio(BytesIO(row["audio"]["bytes"])), row["text"]


def wav_clips(folder):
    """Read a local data.json array with file and text fields. Never execute dataset code."""
    from faster_whisper import decode_audio

    for row in json.loads((folder / "data.json").read_text(encoding="utf-8")):
        path = (folder / row["file"]).resolve(strict=True)
        if not path.is_relative_to(folder.resolve()) or path.suffix.lower() != ".wav":
            raise ValueError("Expected a WAV file in the corpus folder.")
        if row.get("sha256") and sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Audio checksum mismatch.")
        yield decode_audio(str(path)), row["text"]


def benchmark_speech(app, clips):
    """Report scores without saving speech or text."""
    errors = words = 0
    elapsed = []
    for audio, reference in clips:
        transcript, ms = timed(app.transcribe_audio, audio)
        elapsed.append(ms)
        count = len(re.findall(r"\w+", reference.casefold()))
        errors += round(count * word_error_rate(reference, transcript))
        words += count
    return dict(samples=len(elapsed), reference_words=words, errors=errors,
                wer=errors / words, median_ms=median(elapsed), times_ms=elapsed)


def measure_stage(app, name, report, key):
    original = getattr(app, name)

    def measured(*args, **kwargs):
        result, report[key] = timed(original, *args, **kwargs)
        return result

    return patch.object(app, name, measured)


def benchmark(args):
    sys.path.insert(0, str(args.backend.resolve()))
    import bubble_dictate as app

    if app.config.SAMPLE_RATE != 16000 or not app.config.LOCAL_FILES_ONLY:
        raise RuntimeError("Expected a 16 kHz offline backend.")
    expected = "Starter English" if args.starter else "Turbo Q5" if args.turbo else "Benchmark"
    custom = [{"name": expected, "source": str(args.model.resolve())}] if args.model else []
    app.SETTINGS = app.settings.merge_settings(app.SETTINGS, {
        "model": expected, "custom_models": custom, "language": args.language, "device_mode": args.device,
    })
    if app.SETTINGS["model"] != expected:
        raise ValueError("--model must be a complete local faster-whisper snapshot.")
    app.initialize_logging()
    voice, clips = synthetic_speech()
    report = {"voice": voice, "device": args.device, "language": args.language, "runs": args.runs, "clips": []}
    with (
        measure_stage(app, f"make_{args.device}_model", report, "construction_ms"),
        measure_stage(app, "warm_up_model", report, "warmup_ms"),
    ):
        (app.model, app.active_device), report["build_ms"] = timed(app.build_model, app.SETTINGS)
    if app.active_device != args.device:
        raise RuntimeError("The backend selected a different device.")
    if args.turbo:
        report["compute_type"] = "Whisper large-v3-turbo Q5_0"
    else:
        report["compute_type"] = "Moonshine Tiny quantized" if args.starter else app.model.model.compute_type
    for label, audio, digest in clips:
        results = [timed(app.transcribe_audio, audio) for _ in range(args.runs)]
        transcripts, elapsed = zip(*results)
        report["clips"].append({
            "label": label,
            "reference": PHRASES[label],
            "audio_sha256": digest,
            "duration_s": len(audio) / app.config.SAMPLE_RATE,
            "first_ms": elapsed[0],
            "repeat_ms": elapsed[1:],
            "median_repeat_ms": median(elapsed[1:]),
            "transcripts": transcripts,
            "wer": [word_error_rate(PHRASES[label], text) for text in transcripts],
        })
    if args.librispeech:
        report["librispeech"] = benchmark_speech(app, libri_clips(args.librispeech))
    if args.wav_folder:
        report["wav_folder"] = benchmark_speech(app, wav_clips(args.wav_folder))
    if args.turbo:
        app.model.close()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1] / "backend")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", type=Path, help="Local faster-whisper snapshot directory")
    source.add_argument("--starter", action="store_true", help="Measure the staged offline English starter")
    source.add_argument("--turbo", action="store_true", help="Measure the installed NVIDIA Turbo Q5 add-on")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--language", choices=("English (US)", "Auto Detect"), default="English (US)")
    parser.add_argument("--cpu-pair", nargs=2, type=int, metavar=("A", "B"),
                        help="Limit this test process to two logical CPUs and simulate os.cpu_count() == 2 (requires psutil)")
    parser.add_argument("--runs", type=int, default=6, help="Total calls per clip, including the first")
    parser.add_argument("--librispeech", type=Path, help="Optional local validation Parquet (requires pyarrow)")
    parser.add_argument("--wav-folder", type=Path, help="Optional folder with a reference data.json and WAV files")
    args = parser.parse_args()
    if args.starter and (args.device != "cpu" or args.language != "English (US)"):
        parser.error("Starter English requires CPU and English (US).")
    if args.turbo and args.device != "cuda":
        parser.error("Turbo Q5 requires --device cuda.")
    if args.runs < 2:
        parser.error("--runs must be at least 2.")
    if not (args.backend / "bubble_dictate.py").is_file():
        parser.error("--backend must contain bubble_dictate.py.")
    assert word_error_rate("Call me.", "CALL me") == 0
    assert word_error_rate("Call me.", "call her") == 0.5
    with TemporaryDirectory() as profile, redirect_stdout(StringIO()), ExitStack() as stack:
        if args.cpu_pair:
            import psutil
            if args.device != "cpu" or len(set(args.cpu_pair)) != 2:
                parser.error("--cpu-pair needs two distinct CPU indices in CPU mode.")
            process = psutil.Process()
            stack.callback(process.cpu_affinity, process.cpu_affinity())
            process.cpu_affinity(args.cpu_pair)
            stack.enter_context(patch.object(os, "cpu_count", return_value=2))
        os.environ.update(LOCAL_DICTATION_DATA_DIR=profile, HF_HOME=profile, HF_HUB_OFFLINE="1")
        report = benchmark(args)
        if args.cpu_pair:
            report["simulated_cpu_pair"] = args.cpu_pair
    print(json.dumps(report, indent=2))
