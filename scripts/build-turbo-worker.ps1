param(
    [Parameter(Mandatory)][string]$IncludeDir,
    [Parameter(Mandatory)][string]$OutputDir
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$VsWhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$VisualStudio = & $VsWhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $VisualStudio) { throw "Install Visual Studio Build Tools with the x64 C++ compiler." }
$DevCmd = Join-Path $VisualStudio 'Common7\Tools\VsDevCmd.bat'
$Headers = (Resolve-Path -LiteralPath $IncludeDir).Path
$Source = Join-Path $PSScriptRoot 'turbo-worker.cpp'
$Destination = (New-Item -ItemType Directory -Force -Path $OutputDir).FullName
$Executable = Join-Path $Destination 'turbo-worker.exe'
$Object = Join-Path ([IO.Path]::GetTempPath()) "$([guid]::NewGuid()).obj"

try {
    $Command = 'call "{0}" -no_logo -arch=x64 -host_arch=x64 >nul && cl.exe /nologo /std:c++17 /O2 /MT /EHsc /utf-8 /Brepro /I"{1}" /Fo"{2}" /Fe"{3}" "{4}" /link /MACHINE:X64 /INCREMENTAL:NO /Brepro' -f $DevCmd, $Headers, $Object, $Executable, $Source
    & $env:ComSpec /d /v:off /c $Command
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
        throw "Failed to build the Windows x64 Turbo worker."
    }
} finally {
    if (Test-Path -LiteralPath $Object) { Remove-Item -LiteralPath $Object -Force }
}
