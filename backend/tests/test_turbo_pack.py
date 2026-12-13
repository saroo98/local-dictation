import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile


def pin(data):
    return len(data), hashlib.sha256(data).hexdigest()


class TurboPackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.root / "turbo-cache"
        self.cache.mkdir()
        self.pack = self.root / "turbo-q5"
        self.stage = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/prepare-turbo.py"))["stage"]
        self.script = self.stage.__globals__
        archive = self.script["ARCHIVE"]
        with ZipFile(self.cache / archive, "w") as zipped:
            zipped.writestr("Release/whisper.dll", b"library")
            zipped.writestr("Release/whisper-cli.exe", b"unwanted")
            zipped.writestr("../escape.dll", b"unsafe")
        (self.cache / "model.bin").write_bytes(b"model")
        (self.cache / "whisper.h").write_bytes(b"header")

        def source(name):
            return ("https://example.org/" + name, *pin((self.cache / name).read_bytes()))

        self.compile = Mock(side_effect=lambda _, folder: (folder / "turbo-worker.exe").write_bytes(b"worker"))
        self.network = Mock(side_effect=AssertionError("Offline staging attempted a download"))
        self.enterContext(patch.dict(
            self.script,
            SOURCES={archive: source(archive), "model.bin": source("model.bin")},
            HEADERS={"whisper.h": source("whisper.h")},
            LIBRARIES={"whisper.dll": pin(b"library")},
            build_worker=self.compile, build_opener=self.network,
        ))

    def test_offline_pack_contains_only_allowlisted_files_and_correct_digests(self):
        self.stage(self.root)
        marker = json.loads((self.pack / "pack.json").read_text(encoding="utf-8"))
        self.assertEqual(marker["id"], "turbo-q5-b5907")
        self.assertEqual(set(marker["files"]), {"model.bin", "whisper.dll", "turbo-worker.exe", "NOTICE.txt"})
        self.assertEqual({p.name for p in self.pack.iterdir()}, marker["files"].keys() | {"pack.json"})
        for name, item in marker["files"].items():
            self.assertEqual((item["size"], item["sha256"]), pin((self.pack / name).read_bytes()))
        self.assertEqual((self.root / "turbo-headers/whisper.h").read_bytes(), b"header")
        self.assertFalse((self.root / "escape.dll").exists())
        self.network.assert_not_called()

    def test_install_is_explicit_and_never_overwrites_a_previous_pack(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            installed = self.root / "Local Dictation Models" / "Turbo Q5"
            self.stage(self.root)
            self.assertFalse(installed.exists())
            self.stage(self.root, install=True)
            self.assertEqual({p.name: pin(p.read_bytes()) for p in installed.iterdir()},
                             {p.name: pin(p.read_bytes()) for p in self.pack.iterdir()})
            (installed / "model.bin").write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                self.stage(self.root, install=True)
            self.assertEqual((installed / "model.bin").read_bytes(), b"existing")

    def test_bad_source_or_dll_never_replaces_a_valid_pack(self):
        self.stage(self.root)
        before = {p.name: p.read_bytes() for p in self.pack.iterdir()}
        self.compile.reset_mock()
        (self.cache / "model.bin").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "damaged model.bin"):
            self.stage(self.root)
        self.compile.assert_not_called()
        (self.cache / "model.bin").write_bytes(b"model")
        self.script["LIBRARIES"]["whisper.dll"] = pin(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Invalid pack file"):
            self.stage(self.root)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.pack.iterdir()})

    def test_rejects_foreign_files_and_reparse_points(self):
        self.pack.mkdir()
        (self.pack / "extra.dll").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected file"):
            self.stage(self.root)
        self.compile.assert_not_called()
        path = Mock()
        path.lstat.return_value = Mock(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with self.assertRaisesRegex(ValueError, "Unsafe staging path"):
            self.script["check_path"](path)

    def test_downloads_require_https_and_enforce_size_and_digest(self):
        download = self.script["download_file"]
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            download(self.root / "part", "http://example.org/model", *pin(b"model"))
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self.script["SecureRedirect"]().redirect_request(None, None, 302, "", {}, "http://example.org/model")
        self.network.side_effect = None
        for data in (b"oversize", b"wrong", b"tiny"):
            self.network.return_value.open.return_value = BytesIO(data)
            with self.assertRaises(ValueError):
                download(self.root / str(len(data)), "https://example.org/model", *pin(b"model"))

    def test_opt_in_repairs_only_the_damaged_input_and_preserves_it_on_download_failure(self):
        model = self.cache / "model.bin"
        model.write_bytes(b"wrong")
        self.network.side_effect = None
        fetch = self.network.return_value.open
        fetch.side_effect = [BytesIO(b"other"), BytesIO(b"model")]
        with self.assertRaisesRegex(ValueError, "Invalid download"):
            self.stage(self.root, download=True)
        self.assertEqual(model.read_bytes(), b"wrong")
        self.compile.assert_not_called()
        self.stage(self.root, download=True)
        self.assertEqual(model.read_bytes(), b"model")
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ["https://example.org/model.bin"] * 2)
