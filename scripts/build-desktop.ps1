param([switch]$CpuOnly, [switch]$SkipBackend, [switch]$FixedWebView2)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepoRoot = Split-Path -Parent $PSScriptRoot
$DesktopRoot = Join-Path $RepoRoot "desktop"
$BuildTemp = Join-Path $RepoRoot "build\desktop-temp"
$TargetRoot = Join-Path $DesktopRoot "src-tauri\target"
if ($env:CARGO_TARGET_DIR) {
    $TargetRoot = if ([IO.Path]::IsPathRooted($env:CARGO_TARGET_DIR)) {
        $env:CARGO_TARGET_DIR
    } else {
        Join-Path (Join-Path $DesktopRoot "src-tauri") $env:CARGO_TARGET_DIR
    }
}
$OwnerProfile = [Environment]::GetFolderPath("UserProfile")
$CargoCache = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $OwnerProfile ".cargo" }
$PreviousEncodedFlags = $env:CARGO_ENCODED_RUSTFLAGS
$PreviousTemp = $env:TEMP
$PreviousTmp = $env:TMP

try {
    # Encoded arguments preserve paths containing spaces. Keep caller flags.
    $RustArguments = @()
    if ($PreviousEncodedFlags) {
        $RustArguments += $PreviousEncodedFlags.Split([char]31)
    } elseif ($env:RUSTFLAGS) {
        $RustArguments += @($env:RUSTFLAGS -split '\s+' | Where-Object { $_ })
    }
    $RustArguments += "--remap-path-prefix=$RepoRoot=C:\build\source"
    if ($CargoCache) {
        $RustArguments += "--remap-path-prefix=$CargoCache=C:\build\cargo-cache"
    }
    $env:CARGO_ENCODED_RUSTFLAGS = $RustArguments -join [char]31
    New-Item -ItemType Directory -Path $BuildTemp -Force | Out-Null
    $env:TEMP = $BuildTemp
    $env:TMP = $BuildTemp

    & (Join-Path $PSScriptRoot "build-backend-sidecar.ps1") -CpuOnly:$CpuOnly -SkipBackend:$SkipBackend
    if (-not $SkipBackend -and $LASTEXITCODE -ne 0) { throw "Backend build failed." }
    $BinaryDir = Join-Path $DesktopRoot "src-tauri\binaries"
    $Bundle = (Get-Content -LiteralPath (Join-Path $DesktopRoot "src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).bundle
    $Backend = Join-Path $BinaryDir "local-dictation-backend-x86_64-pc-windows-msvc.exe"
    if ($Bundle.externalBin -notcontains "binaries/local-dictation-backend" -or
        -not (Test-Path -LiteralPath $Backend -PathType Leaf) -or (Get-Item -LiteralPath $Backend).Length -eq 0) {
        throw "The Windows x64 installer requires a bundled speech engine. Rebuild the sidecar before packaging."
    }
    $Vulkan = Join-Path $RepoRoot "build\vulkan"
    $RequiredVulkan = @("turbo-worker.exe", "LICENSE-whisper.cpp.txt", "LICENSE-Whisper.txt", "NOTICE.txt")
    $StagedVulkan = @(Get-ChildItem -LiteralPath $Vulkan -File -Recurse -Force -Name)
    if ((Compare-Object $RequiredVulkan $StagedVulkan) -or
        $Bundle.resources.'../../build/vulkan/' -ne "vulkan/") {
        throw "Vulkan resources incomplete. Rebuild without -SkipBackend."
    }
    $NoticeArgs = @()
    if (-not $CpuOnly) { $NoticeArgs += "--cuda" }
    & (Join-Path $RepoRoot ".venv\Scripts\python.exe") (Join-Path $PSScriptRoot "prepare-notices.py") @NoticeArgs
    if ($LASTEXITCODE -ne 0) { throw "Could not stage dependency notices." }
    $RuntimeFiles = @(Get-ChildItem -LiteralPath (Join-Path $BinaryDir "_internal") -File -Recurse -Force)
    if ($RuntimeFiles.Name -match '^(cudnn|cublas|nvblas|nvrtc|cudart).*\.dll$') {
        throw "Unexpected CUDA libraries in the Python runtime. Check the pinned backend wheels."
    }
    foreach ($RequiredFile in @("tinyasr-worker.exe", "base_library.zip", "python3[0-9]*.dll", "ctranslate2.dll", "libportaudio64bit.dll",
            "silero_vad_v6.onnx", "tokenizers.pyd", "onnxruntime_pybind11_state.pyd", "onnxruntime_providers_shared.dll", "DirectML.dll")) {
        if (-not ($RuntimeFiles.Name -like $RequiredFile)) {
            throw "Backend runtime missing $RequiredFile. Rebuild the sidecar before packaging."
        }
    }

    Push-Location -LiteralPath $DesktopRoot
    try {
        $BuildArgs = @("build")
        if ($FixedWebView2) {
            $Browser = Join-Path $BinaryDir "WebView2\msedgewebview2.exe"
            $Signature = Get-AuthenticodeSignature -LiteralPath $Browser
            if ($Signature.Status -ne "Valid" -or $Signature.SignerCertificate.Subject -notmatch "CN=Microsoft Corporation,") {
                throw "Expected a signed Microsoft WebView2 fixed runtime in src-tauri\binaries\WebView2."
            }
            $BuildArgs += @("--config", "src-tauri/tauri.fixed.conf.json")
        }
        & npm.cmd run tauri -- @BuildArgs
        if ($LASTEXITCODE -ne 0) { throw "Desktop build failed." }
    } finally {
        Pop-Location
    }

    # Include the runtime files now shipped separately from the executable.
    $Needles = @($RepoRoot, $OwnerProfile) | Where-Object { $_ }
    $Artifacts = @(
        (Join-Path $TargetRoot "release\local-dictation-desktop.exe")
    ) + @(Get-ChildItem -LiteralPath $BinaryDir -Filter '*.exe' -File | ForEach-Object { $_.FullName }) + $RuntimeFiles.FullName
    foreach ($Artifact in $Artifacts) {
        $Bytes = [IO.File]::ReadAllBytes($Artifact)
        $Text = [Text.Encoding]::UTF8.GetString($Bytes)
        $WideText = [Text.Encoding]::Unicode.GetString($Bytes)
        foreach ($Needle in $Needles) {
            foreach ($Variant in @($Needle, $Needle.Replace('\', '/'))) {
                if ($Text.IndexOf($Variant, [StringComparison]::OrdinalIgnoreCase) -ge 0 -or
                    $WideText.IndexOf($Variant, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    throw "Personal build path found in $([IO.Path]::GetFileName($Artifact)). Do not publish this artifact."
                }
            }
        }
    }
    Write-Output "Desktop build and personal build-path checks passed."
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $PreviousEncodedFlags
    $env:TEMP = $PreviousTemp
    $env:TMP = $PreviousTmp
}
