"""Offline English starter. Load the two pinned Moonshine Tiny graphs only on selection."""

import json
import math
from pathlib import Path

import numpy as np


SAMPLE_RATE = 16_000
END_PADDING = SAMPLE_RATE * 80 // 1000


class _TokenLimit(RuntimeError):
    pass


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


def speech_crops(samples: np.ndarray, spans: list[dict]):
    """Keep all detected words. Shrink only the silence around them."""
    previous = samples.size
    for pad_ms in (400, 150, 80):
        pad = SAMPLE_RATE * pad_ms // 1000
        parts = []
        end = 0
        for span in spans:
            # Adjacent margins can overlap. Never feed the same samples twice.
            start = max(end, span["start"] - pad)
            end = min(samples.size, span["end"] + pad)
            if end > start:
                parts.append(samples[start:end])
        kept = sum(part.size for part in parts)
        if 0 < kept < previous:
            yield pad_ms, parts[0] if len(parts) == 1 else np.concatenate(parts)
            previous = kept


def graphics_vendors():
    """DirectML device IDs use DXGI EnumAdapters order, including integrated graphics."""
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, Structure, byref, c_size_t, c_uint, c_wchar, windll

    class Description(Structure):
        _fields_ = [("name", c_wchar * 128), ("vendor", c_uint), ("ids", c_uint * 3),
                    ("memory", c_size_t * 3), ("luid", c_uint * 2)]

    class Object(IUnknown):
        _iid_ = GUID("{AEC22FB8-76F3-4639-9BE0-28EB43A67A2E}")
        _methods_ = [COMMETHOD([], HRESULT, name) for name in
                     ("SetPrivateData", "SetPrivateDataInterface", "GetPrivateData", "GetParent")]

    class Adapter(Object):
        _iid_ = GUID("{2411E7E1-12AC-4CCF-BD14-9798E8534DC0}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumOutputs"),
                     COMMETHOD([], HRESULT, "GetDesc", (["out"], POINTER(Description), "desc"))]

    class Factory(Object):
        _iid_ = GUID("{7B7166EC-21C7-44AE-B21A-C9AE321AE369}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAdapters", (["in"], c_uint, "index"),
                               (["out"], POINTER(POINTER(Adapter)), "adapter"))]

    factory = POINTER(Factory)()
    if windll.dxgi.CreateDXGIFactory(byref(Factory._iid_), byref(factory)) != 0:
        raise RuntimeError("Windows could not enumerate graphics adapters.")
    from _ctypes import COMError
    vendors = []
    for index in range(64):
        try:
            adapter = factory.EnumAdapters(index)
        except COMError as exc:
            if exc.hresult & 0xffffffff != 0x887A0002:  # DXGI_ERROR_NOT_FOUND ends enumeration.
                raise
            break
        vendors.append(adapter.GetDesc().vendor)
    return vendors


def amd_adapter():
    for index, vendor in enumerate(graphics_vendors()):
        if vendor == 0x1002:
            return index
    raise RuntimeError("No compatible AMD graphics card found. Choose Auto or CPU.")


class StarterEnglish:
    def __init__(self, folder: Path, threads: int, *, amd=False):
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
        if amd:
            if "DmlExecutionProvider" not in ort.get_available_providers():
                raise RuntimeError("This build lacks DirectML support. Choose Auto or CPU.")
            options.enable_mem_pattern = False
            providers.insert(0, ("DmlExecutionProvider", {"device_id": amd_adapter()}))
        self.encoder = ort.InferenceSession(str(folder / "encoder.onnx"), options, providers=providers)
        if amd and "DmlExecutionProvider" not in self.encoder.get_providers():
            raise RuntimeError("DirectML could not start. Check your AMD driver or choose CPU.")
        # Keep small incremental cache updates on the CPU to avoid per-token GPU transfers.
        providers = ["CPUExecutionProvider"]
        # The merged decoder runs for each token. Cache its small allocations
        # without building a reuse plan across the two dynamic cache branches.
        # Fold the decoder's constant embedding weights once instead of
        # dequantizing the same projection again for every token.
        options.add_session_config_entry("session.disable_quant_qdq", "1")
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
        raise _TokenLimit("Starter English could not finish this section. Try a shorter phrase or another model.")

    def transcribe(self, audio: np.ndarray, prepare_speech, *, log=lambda _: None, diagnostics=None) -> str:
        long_recording = audio.size > 24 * SAMPLE_RATE
        parts = []
        for block in speech_windows(audio):
            samples = prepare_speech(block)
            if samples is None:
                log("Starter English: no speech passed the input check.")
                continue
            if long_recording:
                samples = even_out_levels(samples)
            try:
                text = self.decode(samples)
            except _TokenLimit:
                # Very tight speech can repeat tokens without an end marker.
                # Give detected speech one silent boundary, without recording longer.
                if samples.size > SAMPLE_RATE:
                    raise
                from faster_whisper.vad import get_speech_timestamps

                if not get_speech_timestamps(samples, min_speech_duration_ms=100, min_silence_duration_ms=150):
                    raise
                text = self.decode(np.pad(samples, (0, END_PADDING)))
                if not text:
                    raise
            if not text:
                # Moonshine can emit EOS when even 400 ms of context
                # outweighs a short utterance. Detect once, then trim in stages.
                from faster_whisper.vad import get_speech_timestamps

                # Balance quiet follow-up phrases for detection. Preserve the
                # original gain when decoding a single isolated utterance.
                detected = samples if long_recording else even_out_levels(samples)
                spans = get_speech_timestamps(detected, min_speech_duration_ms=100,
                                              min_silence_duration_ms=150, speech_pad_ms=0)
                if len(spans) > 1:
                    samples = detected
                if spans and diagnostics is not None:
                    diagnostics["speech_detected"] = True
                kept, pad_ms = samples.size if spans else 0, None
                cropped = samples
                for pad_ms, cropped in speech_crops(samples, spans):
                    kept = cropped.size
                    text = self.decode(cropped)
                    if text:
                        break
                # Stop can coincide with the final phoneme. Only retry after
                # exhausting the existing crops, and never replace usable text.
                if not text and samples.size <= SAMPLE_RATE and spans and spans[-1]["end"] == samples.size:
                    text = self.decode(np.pad(cropped, (0, END_PADDING)))
                log(f"Starter English: empty decode, speech spans={len(spans)}, "
                    f"kept frames={kept}/{samples.size}, padding_ms={pad_ms}, recovered={bool(text)}.")
            if text:
                parts.append(text)
        return " ".join(parts)
