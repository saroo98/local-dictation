"""Build both Windows installers, stage a verified GitHub draft, then publish it explicitly."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "desktop/src-tauri"
REPO = "saroo98/local-dictation"
API = f"https://api.github.com/repos/{REPO}"
EDITIONS = {"CPU": "-CpuOnly", "NVIDIA": "-FixedWebView2"}
NAMES = [f"Local-Dictation-x64-{edition}.exe" for edition in EDITIONS]
SUMS = "SHA256SUMS.txt"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def checksums(folder):
    return "".join(f"{sha(folder / name)}  {name}\n" for name in NAMES).encode("ascii")


def verify_assets(assets, folder):
    require(sorted(a["name"] for a in assets) == [*NAMES, SUMS], "Unexpected or missing release assets.")
    for asset in assets:
        path = folder / asset["name"]
        require(asset["state"] == "uploaded" and asset["size"] == path.stat().st_size
                and asset.get("digest") == "sha256:" + sha(path), f"Upload mismatch for {path.name}")


def build(folder, version, commit):
    require(not os.getenv("CARGO_TARGET_DIR"), "Use the default Cargo target directory for a release.")
    require(not folder.exists(), f"Move the existing {folder} aside before rebuilding.")
    folder.mkdir(parents=True)
    setup = TAURI / f"target/release/bundle/nsis/Local Dictation_{version}_x64-setup.exe"
    for name, option in zip(NAMES, EDITIONS.values()):
        subprocess.run(["powershell.exe", "-NoProfile", "-File", str(ROOT / "scripts/build-desktop.ps1"), option],
                       cwd=ROOT, check=True)
        shutil.copyfile(setup, folder / name)
    require(git("rev-parse", "HEAD") == commit and not git("status", "--porcelain"), "Source changed during build.")
    (folder / SUMS).write_bytes(checksums(folder))
    (folder / "commit").write_text(commit, encoding="ascii")
    print(f"Test both installers in {folder} before drafting.")


def token():
    value = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if value:
        return value
    info = subprocess.run(["git", "credential", "fill"], cwd=ROOT, text=True, capture_output=True,
                          input=f"protocol=https\nhost=github.com\npath={REPO}.git\n\n", check=True)
    return dict(line.split("=", 1) for line in info.stdout.splitlines() if "=" in line)["password"]


def release(folder, version, commit, publish):
    tag = "v" + version
    headers = {"Authorization": "Bearer " + token(), "User-Agent": "Local-Dictation-Release"}

    def api(route, method="GET", **data):
        body = json.dumps(data).encode() if data else None
        req = urllib.request.Request(API + route, body, {**headers, "Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.load(response)

    require(api("/commits/master")["sha"] == commit, "Merge this exact commit to master first.")
    latest = api("/releases/latest")["tag_name"].removeprefix("v")
    require(tuple(map(int, version.split("."))) > tuple(map(int, latest.split("."))), "Version must increase.")
    draft = next((r for r in api("/releases?per_page=100") if r["tag_name"] == tag), None)
    if not draft:
        require(not publish, "Create and review a draft first.")
        existing = api("/git/matching-refs/tags/" + tag)
        if any(ref["ref"] == "refs/tags/" + tag for ref in existing):
            require(api("/commits/" + tag)["sha"] == commit, "Tag points to a different build.")
        else:
            api("/git/refs", "POST", ref="refs/tags/" + tag, sha=commit)
        draft = api("/releases", "POST", tag_name=tag, target_commitish=commit,
                    name="Local Dictation " + version, draft=True, generate_release_notes=True)
    require(draft["draft"] and not draft["prerelease"] and api("/commits/" + tag)["sha"] == commit,
            "Expected a matching stable release draft.")
    route = "/releases/" + str(draft["id"])
    if not publish:
        for name in [*NAMES, SUMS]:
            if any(a["name"] == name for a in draft["assets"]):
                continue
            path = folder / name
            with path.open("rb") as file:
                connection = http.client.HTTPSConnection("uploads.github.com", timeout=900, blocksize=256 * 1024)
                try:
                    connection.request("POST", f"/repos/{REPO}{route}/assets?name={name}", file,
                                       {**headers, "Content-Length": str(path.stat().st_size),
                                        "Content-Type": "text/plain" if name == SUMS else "application/octet-stream"})
                    response = connection.getresponse()
                    require(response.status == 201, f"Upload failed for {name} ({response.status}).")
                finally:
                    connection.close()
    reviewed = api(route)
    require(reviewed["tag_name"] == tag and reviewed["draft"] and not reviewed["prerelease"], "Draft changed.")
    verify_assets(reviewed["assets"], folder)
    if publish:
        api(route, "PATCH", draft=False, make_latest="true")
        with urllib.request.urlopen(API + "/releases/latest", timeout=60) as response:
            public = json.load(response)
        require(public["tag_name"] == tag, "Published. Check the public latest endpoint for propagation.")
        verify_assets(public["assets"], folder)
        print(public["html_url"])
    else:
        print("Review the draft and edit the generated notes at", draft["html_url"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["build", "check", "draft", "publish"])
    args = parser.parse_args()
    version = json.loads((TAURI / "tauri.conf.json").read_bytes())["version"]
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Use a stable version such as 0.6.0.")
    package = tomllib.loads((TAURI / "Cargo.toml").read_text())["package"]
    locked = tomllib.loads((TAURI / "Cargo.lock").read_text(encoding="utf8"))["package"]
    require(package["version"] == version and any(p["name"] == package["name"] and p["version"] == version
            for p in locked), "Set the same version in tauri.conf.json, Cargo.toml and Cargo.lock.")
    folder = ROOT / "build" / ("release-" + version)
    require(not git("status", "--porcelain"), "Review and commit the source first.")
    commit = git("rev-parse", "HEAD")
    if args.step == "build":
        build(folder, version, commit)
    else:
        require(all((folder / name).is_file() for name in [*NAMES, SUMS, "commit"]), "Run build first.")
        require((folder / "commit").read_text() == commit, "Build and checkout differ.")
        require((folder / SUMS).read_bytes() == checksums(folder), "An installer or checksum changed.")
        if args.step == "check":
            print("Verified", folder)
        else:
            release(folder, version, commit, args.step == "publish")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, http.client.HTTPException) as error:
        raise SystemExit(f"Release step failed: {error}") from None
