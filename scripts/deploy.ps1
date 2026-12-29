param(
    [string]$Server = $env:SYNCHRO_SERVER,
    [int]$Port = 22,
    [string]$KeyPath = "$env:USERPROFILE\.ssh\id_ed25519",
    [string]$RemoteDir = "/opt/synchro"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Archive = Join-Path $env:TEMP "synchro-deploy.tar.gz"

if (-not $Server) {
    throw "Server is not set: pass -Server root@host or set SYNCHRO_SERVER"
}
if (-not (Test-Path $KeyPath)) {
    throw "SSH key not found: $KeyPath"
}

Write-Host "Packing $Root ..."
Push-Location $Root
try {
    tar -czf $Archive `
        --exclude=.git `
        --exclude=.env `
        --exclude=_scratch `
        --exclude=backend/.venv `
        --exclude=backend/__pycache__ `
        --exclude=backend/.pytest_cache `
        --exclude=backend/.ruff_cache `
        --exclude=backend/*.db `
        --exclude=backend/bug_reports `
        --exclude=backend/diagnostics `
        --exclude=frontend/node_modules `
        --exclude=frontend/dist `
        --exclude=frontend/.vite `
        --exclude=desktop/target `
        --exclude=desktop/*/target `
        --exclude=desktop/Synchro-Setup.exe `
        --exclude=*.wav `
        .
    if ($LASTEXITCODE -ne 0) { throw "tar failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

Write-Host "Uploading ..."
scp -i $KeyPath -P $Port -o BatchMode=yes $Archive "${Server}:/tmp/synchro-deploy.tar.gz"
if ($LASTEXITCODE -ne 0) { throw "scp failed with exit code $LASTEXITCODE" }

Write-Host "Deploying on $Server ..."
$remote = "set -eu; mkdir -p '$RemoteDir'; rm -rf '$RemoteDir/frontend/src' '$RemoteDir/frontend/public' '$RemoteDir/backend/app' '$RemoteDir/backend/alembic' '$RemoteDir/backend/tests'; tar -xzf /tmp/synchro-deploy.tar.gz -C '$RemoteDir'; cd '$RemoteDir'; test -f .env; docker compose build; docker compose up -d; docker image prune -f >/dev/null; i=0; while [ `$i -lt 45 ]; do if curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then curl -fsS http://127.0.0.1:8080/health; exit 0; fi; i=`$((i+1)); sleep 2; done; echo 'health check failed after 90s' >&2; exit 1"
ssh -i $KeyPath -p $Port -o BatchMode=yes $Server $remote
if ($LASTEXITCODE -ne 0) { throw "deploy failed with exit code $LASTEXITCODE" }

Write-Host "Done."
