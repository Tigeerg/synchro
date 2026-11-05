param(
    [string]$Server = "root@OLD_SERVER_IP",
    [int]$Port = 37313,
    [string]$KeyPath = "$env:USERPROFILE\.ssh\id_ed25519",
    [string]$RemoteDir = "/opt/synchro"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Archive = Join-Path $env:TEMP "synchro-deploy.tar.gz"

if (-not (Test-Path $KeyPath)) {
    throw "SSH key not found: $KeyPath"
}

Write-Host "Packing $Root ..."
Push-Location $Root
try {
    tar -czf $Archive `
        --exclude=.git `
        --exclude=.env `
        --exclude=backend/.venv `
        --exclude=backend/__pycache__ `
        --exclude=backend/.pytest_cache `
        --exclude=backend/.ruff_cache `
        --exclude=backend/*.db `
        --exclude=frontend/node_modules `
        --exclude=frontend/dist `
        --exclude=frontend/.vite `
        .
    if ($LASTEXITCODE -ne 0) { throw "tar failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

Write-Host "Uploading ..."
scp -i $KeyPath -P $Port -o BatchMode=yes $Archive "${Server}:/tmp/synchro-deploy.tar.gz"
if ($LASTEXITCODE -ne 0) { throw "scp failed with exit code $LASTEXITCODE" }

Write-Host "Deploying on $Server ..."
ssh -i $KeyPath -p $Port -o BatchMode=yes $Server "set -eu; mkdir -p '$RemoteDir'; tar -xzf /tmp/synchro-deploy.tar.gz -C '$RemoteDir'; cd '$RemoteDir'; test -f .env; docker compose build; docker compose up -d; docker image prune -f >/dev/null; sleep 8; curl -fsS http://127.0.0.1:8080/health"
if ($LASTEXITCODE -ne 0) { throw "deploy failed with exit code $LASTEXITCODE" }

Write-Host "Done."
