# Publish a Windows release

[Build and test](build.md) · [Verification](verification.md) · [Releases](https://github.com/saroo98/local-dictation/releases)

## What triggers the notification

Version 0.4.1 and later check [GitHub's latest full release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release).
Publish a stable release with a tag such as `v0.4.2` and select **Set as the latest release**.
The three numeric parts must be newer than the installed version. Publishing a
branch, pushing a tag alone, updating the notes or publishing a prerelease
does not notify users of a new stable version.

Eligible users see one notice per new version after a successful check with
the main window visible. **Help/About → Check for updates** works immediately
and also works when automatic checks are disabled. The app opens the release
page in the browser so users can choose an installer. No update server,
access token or configuration change in previous installations is needed.

## Prepare the build

1. Set the same version in `desktop/src-tauri/tauri.conf.json`, `Cargo.toml`
   and the application entry in `Cargo.lock`. Run the [checks](build.md#checks).
2. Follow the [publication review](release-preparation.md). Check staged files,
   history, notices, pinned model files and personal build paths. Keep local
   settings, logs, recordings and test profiles out of the upload.
3. Build the CPU edition with `scripts/build-desktop.ps1 -CpuOnly`. Save the
   NSIS installer as `Local-Dictation-x64-CPU.exe` in an empty staging folder.
   Build the NVIDIA edition with the CUDA requirements and `-FixedWebView2`.
   Use a current Microsoft-signed browser runtime. Save the second installer
   as `Local-Dictation-x64-NVIDIA.exe` before building anything else.
4. Verify both payloads, including the speech executable, runtime, notices and
   Starter English model. Test offline recognition with a disposable profile.
   Check new installations and upgrades separately. Record untested scenarios.
   Sign before hashing if a signing identity is available.
5. Generate `SHA256SUMS.txt` in the staging folder using PowerShell.

```powershell
$ErrorActionPreference = 'Stop'
$files = 'Local-Dictation-x64-CPU.exe', 'Local-Dictation-x64-NVIDIA.exe'
$lines = foreach ($file in $files) {
    (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() + '  ' + $file
}
$lines | Set-Content -LiteralPath SHA256SUMS.txt -Encoding ascii
```

## Publish and verify

1. Merge the reviewed source to `master`. Tag that exact commit with the release
   version prefixed by `v` and push the tag. Confirm that the remote tag
   resolves to the reviewed commit.
2. [Draft a GitHub release](https://github.com/saroo98/local-dictation/releases/new)
   for that tag. Include edition guidance, changes, migration steps and any
   limitations. Attach the two installers and checksum file with the exact
   names above. The README's download links depend on them.
3. Compare the size and [digest of each uploaded asset](https://docs.github.com/en/rest/releases/assets#get-a-release-asset)
   with the local files. Publish the verified draft as the latest stable release.
4. Check the public [latest release endpoint](https://api.github.com/repos/saroo98/local-dictation/releases/latest),
   both download links and the public checksums. Confirm that an older version
   recognizes the update and that the published version reports it is current.
