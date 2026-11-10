# Builds a single self-contained Synchro-Setup.exe for Windows.
#
# Steps:
#   1. cargo build --release for the whole workspace (desktop/agent/mcp/lsp,
#      and the installer in its non-bundled fallback form).
#   2. Rebuild synchro-installer with SYNCHRO_BUNDLE_DIR set so it embeds the
#      release binaries, producing one ready-to-run .exe.
#   3. Copy it to <desktop>\Synchro-Setup.exe.
#
# A non-technical user double-clicks Synchro-Setup.exe: the files land in
# %LOCALAPPDATA%\Synchro, a Desktop shortcut is created and Synchro opens.

$ErrorActionPreference = 'Stop'

$windows = $PSScriptRoot
$packaging = Split-Path $windows -Parent
$desktop = Split-Path $packaging -Parent
$release = Join-Path $desktop 'target\release'
$setup = Join-Path $desktop 'Synchro-Setup.exe'

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    throw "cargo not found on PATH - install the Rust toolchain first."
}

Push-Location $desktop
try {
    Write-Host "==> cargo build --release (workspace)"
    cargo build --release
    if ($LASTEXITCODE -ne 0) { throw 'workspace release build failed' }

    Write-Host "==> building self-contained installer (bundled payload)"
    $env:SYNCHRO_BUNDLE_DIR = $release -replace '\\', '/'
    cargo build --release -p synchro-installer
    if ($LASTEXITCODE -ne 0) { throw 'installer build failed' }

    Copy-Item (Join-Path $release 'synchro-installer.exe') $setup -Force
    Write-Host "Created: $setup"
    Write-Host "Size: $((Get-Item $setup).Length) bytes"
} finally {
    if (Test-Path Env:\SYNCHRO_BUNDLE_DIR) { Remove-Item Env:\SYNCHRO_BUNDLE_DIR }
    Pop-Location
}