"""Build the Windows x64 Vulkan worker with MSVC, CMake, Ninja and the Vulkan SDK."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from starter_assets import download_file, verify


REVISION = "5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec"  # whisper.cpp b5907
ASSETS = {
    "whisper.zip": (
        f"https://codeload.github.com/ggml-org/whisper.cpp/zip/{REVISION}",
        11390674, "57b04e08778680fc59979126ec9159d90e6771f918296a7dd6019f7156463529"),
    "LICENSE-Whisper.txt": (
        "https://raw.githubusercontent.com/openai/whisper/86098128c0b4f24f0e2aa2994de830614b474227/LICENSE",
        1063, "b5d65a59060e68c4ff940e1eddfa6f94b2d68fdf58ed7f4dd57721c997e35e9d"),
}
NOTICE = f"""Whisper.cpp and ggml, MIT, Copyright (c) 2023-2026 The ggml authors
https://github.com/ggml-org/whisper.cpp/tree/{REVISION}
Whisper models, MIT, Copyright (c) 2022 OpenAI
https://github.com/openai/whisper
GGML conversions by Georgi Gerganov
https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1
Requires the system Vulkan 1.2 driver. Model downloads contain weights only.
"""
OUTPUTS = {"turbo-worker.exe", "LICENSE-whisper.cpp.txt", "LICENSE-Whisper.txt", "NOTICE.txt"}


def compiler_environment(sdk):
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    vs = subprocess.check_output([
        vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property", "installationPath", "-utf8",
    ], encoding="utf-8").strip()
    dev = Path(vs) / "Common7/Tools/VsDevCmd.bat"
    if not vs or not dev.is_file():
        raise ValueError("Visual Studio C++ x64 build tools are required.")
    cmd = f'"{os.environ["ComSpec"]}" /d /v:off /s /c "call "{dev}" -no_logo -arch=x64 -host_arch=x64 >nul && set"'
    lines = subprocess.check_output(cmd, encoding="oem").splitlines()
    env = {k.upper(): v for line in lines if "=" in line for k, v in [line.split("=", 1)] if k}
    env.update(VULKAN_SDK=str(sdk), GIT_CEILING_DIRECTORIES=str(ROOT / "build"),
               CL=f'/d1trimfile:"{ROOT}"')
    return env


def compile_worker(work, sdk):
    env = compiler_environment(sdk)
    cmake = shutil.which("cmake.exe", path=env["PATH"])
    cl = shutil.which("cl.exe", path=env["PATH"])
    if not cmake or not cl or not shutil.which("ninja.exe", path=env["PATH"]):
        raise ValueError("Install the C++ CMake tools for Windows, including Ninja.")
    src, obj = work / f"whisper.cpp-{REVISION}", work / "obj"
    subprocess.run([
        cmake, "-S", src, "-B", obj, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded", "-DCMAKE_POLICY_DEFAULT_CMP0091=NEW",
        "-DCMAKE_POLICY_VERSION_MINIMUM=3.5", "-DCMAKE_C_FLAGS=/Brepro", "-DCMAKE_CXX_FLAGS=/Brepro /EHsc",
        "-DBUILD_SHARED_LIBS=OFF", "-DGGML_VULKAN=ON", "-DGGML_OPENMP=OFF", "-DGGML_NATIVE=OFF",
        "-DGGML_SSE42=OFF", "-DGGML_AVX=OFF", "-DGGML_AVX2=OFF", "-DGGML_BMI2=OFF",
        "-DWHISPER_BUILD_EXAMPLES=OFF", "-DWHISPER_BUILD_SERVER=OFF", "-DWHISPER_BUILD_TESTS=OFF",
    ], env=env, check=True)
    subprocess.run([cmake, "--build", obj, "--target", "whisper", "--parallel", "6"], env=env, check=True)
    ggml = obj / "ggml/src"
    exe = work / "turbo-worker.exe"
    subprocess.run([
        cl, "/nologo", "/std:c++17", "/O2", "/MT", "/EHsc", "/utf-8", "/Brepro", "/DLOCAL_DICTATION_VULKAN",
        f"/I{sdk / 'Include'}", f"/I{src / 'include'}", f"/I{src / 'ggml/include'}",
        f"/Fo{obj / 'worker.obj'}", f"/Fe{exe}", ROOT / "scripts/turbo-worker.cpp",
        obj / "src/whisper.lib", ggml / "ggml.lib", ggml / "ggml-base.lib", ggml / "ggml-cpu.lib",
        ggml / "ggml-vulkan/ggml-vulkan.lib", sdk / "Lib/vulkan-1.lib", "delayimp.lib", "advapi32.lib",
        "/link", "/DELAYLOAD:vulkan-1.dll", "/INCREMENTAL:NO", "/MACHINE:X64", "/Brepro",
    ], env=env, check=True)
    binary = exe.read_bytes().lower()
    for path in (ROOT, Path.home()):
        for variant in (str(path), path.as_posix()):
            if any(variant.lower().encode(enc) in binary for enc in ("utf-8", "utf-16-le")):
                raise ValueError("Personal build path found in the Vulkan worker.")


def check_folder(target):
    target.mkdir(exist_ok=True)
    if target.is_symlink() or target.is_junction():
        raise ValueError("Vulkan staging requires regular directories.")
    for path in target.iterdir():
        if path.name not in OUTPUTS or path.is_symlink() or not path.is_file():
            raise ValueError(f"Unexpected Vulkan resource: {path.name}")


def stage(build, download=False):
    cache = build / "amd"
    target = build / "vulkan"
    for folder in (build, cache):
        folder.mkdir(exist_ok=True)
        if folder.is_symlink() or folder.is_junction():
            raise ValueError("Vulkan staging requires regular directories.")
    check_folder(target)
    sdk = Path(os.environ.get("VULKAN_SDK", cache / "SDK")).resolve()
    if not (sdk / "Bin/glslc.exe").is_file():
        raise ValueError("Set VULKAN_SDK to the Windows x64 Vulkan SDK (tested with 1.4.363.1).")
    for name, (url, size, sha256) in ASSETS.items():
        path = cache / name
        if path.is_symlink():
            raise ValueError(f"Unexpected link: {name}")
        if not verify(path, size, sha256):
            if not download:
                raise ValueError(f"Missing or damaged {name}. Run scripts/prepare-vulkan.py --download.")
            download_file(path, url, size, sha256)
    # Only the hash-pinned source is compiled. No driver or model is bundled.
    with TemporaryDirectory(dir=cache) as scratch:
        work = Path(scratch)
        with ZipFile(cache / "whisper.zip") as archive:
            archive.extractall(work)
        compile_worker(work, sdk)
        shutil.copyfile(work / f"whisper.cpp-{REVISION}/LICENSE", work / "LICENSE-whisper.cpp.txt")
        shutil.copyfile(cache / "LICENSE-Whisper.txt", work / "LICENSE-Whisper.txt")
        (work / "NOTICE.txt").write_text(NOTICE, encoding="utf-8", newline="\n")
        for name in OUTPUTS:
            (work / name).replace(target / name)
    return target


def copy_sidecar(source, binaries):
    binaries.mkdir(exist_ok=True)
    if binaries.is_symlink() or binaries.is_junction():
        raise ValueError("Unexpected sidecar directory.")
    target = binaries / "vulkan"
    check_folder(target)
    with TemporaryDirectory(dir=binaries) as scratch:
        for name in OUTPUTS:
            path = Path(scratch) / name
            shutil.copyfile(source / name, path)
            path.replace(target / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing or damaged pinned sources over HTTPS")
    parser.add_argument("--sidecar", action="store_true", help="Also stage beside the development backend")
    args = parser.parse_args()
    output = stage(ROOT / "build", args.download)
    if args.sidecar:
        copy_sidecar(output, ROOT / "desktop/src-tauri/binaries")
    print("Built Vulkan resources in", output)
