param([switch]$CpuOnly, [switch]$SkipBackend)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$CudaDir = Join-Path $RepoRoot "build\cuda"

# Use only the pinned wheels' files, even in an environment with older CUDA packages.
$CudaLibraries = @(
    'cublas\bin\cublas64_12.dll'
    'cublas\bin\cublasLt64_12.dll'
    'cuda_nvrtc\bin\nvrtc64_120_0.dll'
    'cuda_nvrtc\bin\nvrtc-builtins64_129.dll'
    'cuda_runtime\bin\cudart64_12.dll'
)
if ($CpuOnly) { $CudaLibraries = @() }

function Assert-StagedCudaLibraries {
    $Expected = @($CudaLibraries | ForEach-Object { Split-Path -Leaf $_ })
    $Staged = @(Get-ChildItem -LiteralPath $CudaDir -File -Force -Recurse -Name)
    if (Compare-Object -ReferenceObject $Expected -DifferenceObject $Staged) {
        throw "Staged CUDA libraries do not match the requested build. Rebuild without -SkipBackend."
    }
}

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python environment missing. Create .venv in the repository root and install backend requirements."
}

# The dev shell runs the frozen sidecar directly from binaries.
& $Python (Join-Path $ScriptDir "prepare-starter.py") --download --sidecar
if ($LASTEXITCODE -ne 0) { throw "English starter model verification failed." }

if ($SkipBackend) {
    Assert-StagedCudaLibraries
    return
}

& $Python (Join-Path $ScriptDir "prepare-vulkan.py") --download --sidecar
if ($LASTEXITCODE -ne 0) { throw "Vulkan worker build failed." }

try {
    $PyInstallerVersion = & $Python -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller version check failed." }
} catch {
    throw "PyInstaller is not installed. Run: & '$Python' -m pip install -r '$RepoRoot\backend\requirements-build.txt'"
}

$Rustc = Get-Command rustc -ErrorAction SilentlyContinue
if (-not $Rustc) {
    $CargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
    if (Test-Path -LiteralPath (Join-Path $CargoBin "rustc.exe")) {
        $env:PATH = "$CargoBin;$env:PATH"
        $Rustc = Get-Command rustc -ErrorAction SilentlyContinue
    }
}
if (-not $Rustc) {
    throw "rustc is required to determine the Tauri sidecar target triple. Install Rust or add it to PATH."
}

$TargetTriple = (& rustc --print host-tuple).Trim()
if ($LASTEXITCODE -ne 0 -or -not $TargetTriple) {
    throw "rustc did not return a host target triple."
}

$BackendRoot = Join-Path $RepoRoot "backend"
$Source = Join-Path $BackendRoot "bubble_dictate.py"
$Icon = Join-Path $RepoRoot "desktop\src-tauri\icons\icon.ico"
$BuildRoot = Join-Path $RepoRoot "build\pyinstaller-backend"
$DistDir = Join-Path $BuildRoot "dist"
$WorkDir = Join-Path $BuildRoot "work"
$SpecDir = Join-Path $BuildRoot "spec"
$BinaryDir = Join-Path $RepoRoot "desktop\src-tauri\binaries"
$BuiltDir = Join-Path $DistDir "local-dictation-backend"
$BuiltExe = Join-Path $BuiltDir "local-dictation-backend.exe"
$BuiltRuntime = Join-Path $BuiltDir "_internal"
$SidecarExe = Join-Path $BinaryDir "local-dictation-backend-$TargetTriple.exe"
$SidecarRuntime = Join-Path $BinaryDir "_internal"

$PythonBits = (& $Python -c "import struct; print(struct.calcsize('P') * 8)").Trim()
if ($LASTEXITCODE -ne 0 -or $PythonBits -ne "64" -or $TargetTriple -ne "x86_64-pc-windows-msvc") {
    throw "The packaged app requires matching Windows x64 Python and Rust toolchains."
}

# Keep the optional CUDA libraries separate from the Python runtime.
New-Item -ItemType Directory -Force -Path $CudaDir | Out-Null
$ResolvedCudaDir = (Resolve-Path -LiteralPath $CudaDir).Path
$ResolvedRepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
if (-not $ResolvedCudaDir.StartsWith($ResolvedRepoRoot + "\", [StringComparison]::OrdinalIgnoreCase)) {
    throw "CUDA staging directory must stay inside the repository."
}
Get-ChildItem -LiteralPath $ResolvedCudaDir -File -Filter '*.dll' -Force | Remove-Item -Force
if (-not $CpuOnly) {
    $NvidiaDir = (& $Python -c "import site,pathlib; paths=[pathlib.Path(p)/'nvidia' for p in site.getsitepackages()]; print(next((str(p) for p in paths if p.is_dir()),''))").Trim()
    if (-not $NvidiaDir) { throw "CUDA libraries missing. Install backend\requirements-cuda.txt or build with -CpuOnly." }
    $CudaDlls = @(foreach ($Library in $CudaLibraries) {
        $Path = Join-Path $NvidiaDir $Library
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Required CUDA library missing: $Library" }
        Get-Item -LiteralPath $Path
    })
    foreach ($CudaDll in $CudaDlls) { Copy-Item -LiteralPath $CudaDll.FullName -Destination $ResolvedCudaDir -Force }
    $CudaBytes = ($CudaDlls | Measure-Object -Property Length -Sum).Sum
    Write-Host "Staged $($CudaDlls.Count) CUDA DLLs: $CudaBytes bytes (installed resources, not repeated startup extraction)."
}
Assert-StagedCudaLibraries

if (-not (Test-Path -LiteralPath $Source)) {
    throw "Backend source not found: $Source"
}
if (-not (Test-Path -LiteralPath $Icon)) {
    throw "Icon not found: $Icon"
}

if (Test-Path -LiteralPath $BuildRoot) {
    $ResolvedBuildRoot = (Resolve-Path -LiteralPath $BuildRoot).Path
    $ResolvedRepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
    if (-not $ResolvedBuildRoot.StartsWith($ResolvedRepoRoot + "\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Build directory must stay inside the repository."
    }
    Remove-Item -LiteralPath $BuildRoot -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $BinaryDir, $DistDir, $WorkDir, $SpecDir | Out-Null

Write-Host "Using Python: $Python"
Write-Host "Using PyInstaller: $PyInstallerVersion"
Write-Host "Target triple: $TargetTriple"

$DirectML = Join-Path $RepoRoot "build\directml"
if (-not (Test-Path -LiteralPath (Join-Path $DirectML "onnxruntime_directml-1.24.4.dist-info\METADATA"))) {
    & $Python -m pip install --require-hashes --no-deps --no-compile --target $DirectML -r (Join-Path $BackendRoot "requirements-directml.txt")
    if ($LASTEXITCODE) { throw "DirectML staging failed." }
}
$TinyTarget = Join-Path $RepoRoot "build\tinyasr"
& cargo build --release --locked --manifest-path (Join-Path $ScriptDir "tinyasr\Cargo.toml") --target-dir $TinyTarget
if ($LASTEXITCODE) { throw "TinyASR worker build failed." }
$PreviousPythonPath = $env:PYTHONPATH
try {
$env:PYTHONPATH = $DirectML
& $Python -c "import onnxruntime as o; assert o.__version__ == '1.24.4' and 'DmlExecutionProvider' in o.get_available_providers()"
if ($LASTEXITCODE) { throw "DirectML provider missing." }
# Skip the setuptools startup hook, PyAutoGUI's optional screenshot and
# inspection tools and the unused AVIF codec. The app uses only hotkey().
& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --noupx `
    --windowed `
    --exclude-module setuptools `
    --exclude-module mouseinfo `
    --exclude-module pygetwindow `
    --exclude-module pyscreeze `
    --exclude-module PIL._avif `
    --collect-data faster_whisper `
    --add-binary "$TinyTarget\release\tinyasr-worker.exe;tinyasr" `
    --add-binary "$DirectML\onnxruntime\capi\DirectML.dll;onnxruntime/capi" `
    --name local-dictation-backend `
    --icon $Icon `
    --distpath $DistDir `
    --workpath $WorkDir `
    --specpath $SpecDir `
    --paths $BackendRoot `
    $Source

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed; the previous sidecar will not be replaced."
}
} finally { $env:PYTHONPATH = $PreviousPythonPath }
if ((Get-FileHash (Join-Path $BuiltRuntime "onnxruntime\capi\onnxruntime_pybind11_state.pyd")).Hash -ne
    (Get-FileHash (Join-Path $DirectML "onnxruntime\capi\onnxruntime_pybind11_state.pyd")).Hash) {
    throw "The bundled inference runtime does not match the DirectML build."
}

if (-not (Test-Path -LiteralPath $BuiltExe -PathType Leaf)) {
    throw "PyInstaller did not produce expected executable: $BuiltExe"
}
if (-not (Test-Path -LiteralPath (Join-Path $BuiltRuntime "base_library.zip") -PathType Leaf)) {
    throw "PyInstaller did not produce the expected runtime: $BuiltRuntime"
}

# The pinned ONNX Runtime wheel embeds its engine in the Python extension.
# Its extra standalone C API is collected by a wildcard hook.
$StandaloneOrt = Join-Path $BuiltRuntime "onnxruntime\capi\onnxruntime.dll"
if (Test-Path -LiteralPath $StandaloneOrt -PathType Leaf) {
    Remove-Item -LiteralPath $StandaloneOrt
}

# Debug runs the staged executable directly. Replace its sibling runtime as a unit
# so a build cannot include obsolete files from an earlier dependency set.
if (Test-Path -LiteralPath $SidecarRuntime) {
    $PreviousRuntime = Get-Item -LiteralPath $SidecarRuntime
    if (-not $PreviousRuntime.FullName.StartsWith($ResolvedRepoRoot + "\", [StringComparison]::OrdinalIgnoreCase) -or
        $PreviousRuntime.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to replace an unexpected sidecar runtime directory."
    }
    Remove-Item -LiteralPath $PreviousRuntime.FullName -Recurse -Force
}
Copy-Item -LiteralPath $BuiltRuntime -Destination $SidecarRuntime -Recurse
Copy-Item -LiteralPath $BuiltExe -Destination $SidecarExe -Force
Write-Host "Backend sidecar written to: $SidecarExe"
