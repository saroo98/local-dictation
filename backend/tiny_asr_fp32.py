"""Repack pinned TinyASR training weights as unquantized TZF for the local worker."""

import json
import math
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile, TemporaryDirectory

import numpy as np

from starter_assets import download_file, verify


# Original FP32 checkpoints, tokenizer and runtime metadata at tiny_asr.REVISION.
SOURCES = {
    "en.tzf": ("en-ru-uk", (
        ("model.safetensors", 264887600, "e5c47d158af0c31fe0dde7471876b967f6b0cadb99964caa9e2e3108dc72f461"),
        ("config.json", 1949, "cef99850fb16254d358eeab9153c60947e45a57544afb219e67d8637278f5a99"),
        ("tokens.json", 38868, "008f37348ae8075df2ba0ad6a0772d5a924dfe54da2c23948d9e34cc4032093d"),
    )),
    "ku.tzf": ("ku", (
        ("model.safetensors", 266192700, "22f5b5989d273d3972f63aee9649e4bd29e4dae72a056878b59701ad3996ec50"),
        ("config.json", 1467, "b47711434b47df32839e9a0952df2156d57bae6bcb56823a84679d5a4c83660e"),
        ("tokens.json", 24901, "59e9cc901f288212f2670b3110faebc2ce89552fd5629cf5dfaa6afa7443559e"),
    )),
}


def _export(folder, out):
    def string(value):
        data = value.encode("utf8")
        out.write(struct.pack("<H", len(data)))
        out.write(data)

    config = json.loads((folder / "config.json").read_bytes())
    tokens = json.loads((folder / "tokens.json").read_bytes())
    out.write(config["format"].encode("ascii"))
    for section in ("runtime_config", "text_config"):
        items = config[section]
        out.write(struct.pack("<I", len(items)))
        for key, value in items.items():
            string(key)
            if section == "runtime_config":
                out.write(struct.pack("<i", value))
            else:
                string(value)

    # The input hash is checked before parsing. Copy one tensor at a time.
    with (folder / "model.safetensors").open("rb") as source:
        length, = struct.unpack("<Q", source.read(8))
        tensors = json.loads(source.read(length))
        start = source.tell()
        if tensors.pop("__metadata__")["weight_origin"] != "original":
            raise ValueError("Expected original TinyASR weights.")
        names = [name for name in tensors if not name.startswith(("simple_am_proj.", "simple_lm_proj.", "ctc_output."))]
        out.write(struct.pack("<I", len(names)))
        for name in names:
            tensor = tensors[name]
            shape = tensor["shape"] or [1]
            first, last = tensor["data_offsets"]
            if tensor["dtype"] != "F32" or last - first != 4 * math.prod(shape):
                raise ValueError("Unexpected TinyASR tensor.")
            source.seek(start + first)
            data = source.read(last - first)
            if len(data) != last - first:
                raise ValueError("Incomplete TinyASR checkpoint.")
            # Fold the Zapformer projection scale as in upstream export_tzf_zapformer.py.
            if config["architecture"] == "zapformer" and name.startswith("encoder.encoders.") and name.endswith(".proj.weight"):
                data = np.frombuffer(data, dtype="<f4") * np.float32(shape[1] ** -0.5 / 0.3)
            string(name)
            out.write(struct.pack("<BB" + "I" * len(shape), 0, len(shape), *shape))
            out.write(bytes(-out.tell() % 4))
            out.write(data)
    out.write(struct.pack("<I", len(tokens)))
    for token in tokens:
        string(token)


def download(target, base, size, digest):
    pack, assets = SOURCES[target.name]
    with TemporaryDirectory() as tmp:
        for name, length, sha in assets:
            download_file(Path(tmp) / name, f"{base}/checkpoints/float32/{pack}/{name}", length, sha)
        with NamedTemporaryFile(dir=target.parent, prefix=target.name + ".", suffix=".incomplete", delete=False) as stream:
            part = Path(stream.name)
        try:
            with part.open("wb") as out:
                _export(Path(tmp), out)
            if not verify(part, size, digest):
                raise ValueError("TinyASR full-precision model failed verification.")
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
