"""Offline English starter. Load the two pinned Moonshine Tiny graphs only on selection."""

import json
import math
from pathlib import Path

import numpy as np


SAMPLE_RATE = 16_000


def speech_windows(samples: np.ndarray):
    """Bound memory on long recordings. Cut inside a quiet 160 ms interval."""
    while samples.size > 24 * SAMPLE_RATE:
        start = 14 * SAMPLE_RATE
        frames = samples[start:21 * SAMPLE_RATE].reshape(-1, 320)
        energy = np.einsum("ij,ij->i", frames, frames)
        quiet = np.convolve(energy, np.ones(8), mode="valid").argmin()
        cut = start + (int(quiet) + 4) * 320
        yield samples[:cut]
        samples = samples[cut:]
    if samples.size:
        yield samples


def even_out_levels(samples: np.ndarray) -> np.ndarray:
    """Balance long speech only when sustained quiet and loud regions share a window."""
    hop = SAMPLE_RATE // 2
    frames = np.pad(samples, (0, -samples.size % hop)).reshape(-1, hop)
    rms = np.sqrt(np.einsum("ij,ij->i", frames, frames) / hop)
    low, high = np.percentile(rms, [20, 80])
    if low >= 0.003 or high < 10 * low:
        return samples
    gains = np.minimum(0.025 / np.maximum(rms, 0.0005), 10)
    curve = np.interp(np.arange(samples.size), np.arange(len(gains)) * hop + hop // 2, gains)
    return np.clip(samples * curve.astype(np.float32), -1, 1)


class StarterEnglish:
    def __init__(self, folder: Path, threads: int):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        self.start = config["decoder_start_token_id"]
        self.stop = config["eos_token_id"]
        self.limit = config["max_position_embeddings"] - 1
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))

        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
        options.enable_cpu_mem_arena = False
        providers = ["CPUExecutionProvider"]
        self.encoder = ort.InferenceSession(str(folder / "encoder.onnx"), options, providers=providers)
        # The merged decoder runs for each token. Cache its small allocations
        # without building a reuse plan across the two dynamic cache branches.
        options.enable_mem_reuse = False
        options.enable_cpu_mem_arena = True
        # ORT 1.26 cannot optimize the shared scale inside this merged decoder's If branches.
        self.decoder = ort.InferenceSession(
            str(folder / "decoder.onnx"), options, providers=providers,
            disabled_optimizers={"QDQSelectorActionTransformer"},
        )
        self.empty_cache = {
            x.name: np.empty((1, x.shape[1], 0, x.shape[3]), dtype=np.float32)
            for x in self.decoder.get_inputs() if x.name.startswith("past_key_values.")
        }
        self.cache_keys = [
            x.name.replace("present.", "past_key_values.") for x in self.decoder.get_outputs()[1:]
        ]
        if set(self.cache_keys) != set(self.empty_cache):
            raise ValueError("Incompatible English starter decoder. Repair the installation.")

    def decode(self, samples: np.ndarray) -> str:
        features, = self.encoder.run(None, {"input_values": samples[None]})
        inputs = dict(self.empty_cache, encoder_hidden_states=features,
                      input_ids=np.array([[self.start]], dtype=np.int64), use_cache_branch=np.array([False]))
        tokens = []
        for _ in range(min(self.limit, 16 + math.ceil(9 * samples.size / SAMPLE_RATE))):
            scores, *cache = self.decoder.run(None, inputs)
            token = int(scores[0, -1].argmax())
            if token == self.stop:
                return self.tokenizer.decode(tokens, skip_special_tokens=True).strip()
            tokens.append(token)
            inputs["input_ids"][0, 0] = token
            inputs["use_cache_branch"][0] = True
            # Only the first step returns encoder keys. Decoder keys grow with each wordpiece.
            for key, value in zip(self.cache_keys, cache, strict=True):
                if len(tokens) == 1 or ".decoder." in key:
                    inputs[key] = value
        raise RuntimeError("Starter English could not finish this section. Try a shorter phrase or another model.")

    def transcribe(self, audio: np.ndarray, prepare_speech) -> str:
        long_recording = audio.size > 24 * SAMPLE_RATE
        parts = []
        for block in speech_windows(audio):
            samples = prepare_speech(block)
            if samples is not None:
                parts.append(self.decode(even_out_levels(samples) if long_recording else samples))
        return " ".join(part for part in parts if part)
