import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

release = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/release.py"))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in release["NAMES"]:
            (self.folder / name).write_bytes(name.encode())
        (self.folder / release["SUMS"]).write_bytes(release["checksums"](self.folder))
        self.assets = [dict(name=p.name, state="uploaded", size=p.stat().st_size,
                            digest="sha256:" + release["sha"](p)) for p in self.folder.iterdir()]

    def test_only_complete_matching_assets_pass(self):
        verify = release["verify_assets"]
        verify(self.assets, self.folder)
        for assets in [self.assets[1:], self.assets * 2]:
            with self.assertRaises(SystemExit):
                verify(assets, self.folder)
        (self.folder / release["NAMES"][0]).write_bytes(b"unverified")
        with self.assertRaises(SystemExit):
            verify(self.assets, self.folder)

    def test_draft_uploads_both_editions_and_can_resume_without_duplicates(self):
        draft = dict(id=4, tag_name="v1.2.3", draft=True, prerelease=False, assets=[], html_url="test")
        routes = {"/commits/master": {"sha": "abc"}, "/commits/v1.2.3": {"sha": "abc"},
                  "/releases/latest": {"tag_name": "v1.2.2"}, "/releases?per_page=100": [],
                  "/git/matching-refs/tags/v1.2.3": [], "/git/refs": {}, "/releases": draft,
                  "/releases/4": draft}

        def github(req, **kwargs):
            if req.method == "POST" and req.full_url.endswith("/releases"):
                self.assertTrue(json.loads(req.data)["draft"])
                routes["/releases?per_page=100"].append(draft)
            return io.BytesIO(json.dumps(routes[req.full_url.removeprefix(release["API"])]).encode())

        def upload(method, url, file, headers):
            name = url.split("?name=")[1]
            self.assertEqual(method, "POST")
            self.assertEqual(file.read(), (self.folder / name).read_bytes())
            draft["assets"].append(next(a for a in self.assets if a["name"] == name))

        with (patch.dict("os.environ", GH_TOKEN="test"), patch("urllib.request.urlopen", github),
              patch("http.client.HTTPSConnection") as conn, patch("builtins.print")):
            conn.return_value.request.side_effect = upload
            conn.return_value.getresponse.return_value.status = 201
            for _ in range(2):
                release["release"](self.folder, "1.2.3", "abc", False)
            self.assertEqual(conn.call_count, 3)

    def test_publish_requires_verified_draft_and_matching_commit(self):
        draft = dict(id=4, tag_name="v1.2.3", draft=True, prerelease=False, assets=self.assets, html_url="test")
        routes = {"/commits/master": {"sha": "abc"}, "/commits/v1.2.3": {"sha": "abc"},
                  "/releases/latest": {"tag_name": "v1.2.2"}, "/releases?per_page=100": [draft],
                  "/releases/4": draft}
        writes = []

        def github(req, **kwargs):
            if isinstance(req, str):
                return io.BytesIO(json.dumps(dict(draft, draft=False)).encode())
            if req.method != "GET":
                writes.append((req.method, json.loads(req.data)))
            return io.BytesIO(json.dumps(routes[req.full_url.removeprefix(release["API"])]).encode())

        with (patch.dict("os.environ", GH_TOKEN="test"), patch("urllib.request.urlopen", github),
              patch("builtins.print")):
            publish = release["release"]
            with self.assertRaisesRegex(SystemExit, "Merge"):
                publish(self.folder, "1.2.3", "other", True)
            digest = self.assets[0].pop("digest")
            with self.assertRaisesRegex(SystemExit, "Upload mismatch"):
                publish(self.folder, "1.2.3", "abc", True)
            self.assertFalse(writes)
            self.assets[0]["digest"] = digest
            publish(self.folder, "1.2.3", "abc", True)
            self.assertEqual(writes, [("PATCH", {"draft": False, "make_latest": "true"})])
