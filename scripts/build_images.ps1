param(
    [string]$Server = $env:SYNCHRO_SERVER,
    [int]$Port = 22,
    [string]$KeyPath = "$env:USERPROFILE\.ssh\id_ed25519",
    [string]$RemoteDir = "/opt/synchro"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Archive = Join-Path $env:TEMP "synchro-images.tar"

if (-not $Server) {
    throw "Server is not set: pass -Server root@host or set SYNCHRO_SERVER"
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker Desktop is required. Install it and reopen the terminal."
}
if (-not (Test-Path $KeyPath)) {
    throw "SSH key not found: $KeyPath"
}

Write-Host "Checking local environment (.env)..."
Push-Location $Root
try {
    docker compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw "docker compose config failed: check .env and docker-compose.yml" }
} finally {
    Pop-Location
}

Write-Host "Building images locally..."
Push-Location $Root
try {
    # Keep the in-app "Versions" page in sync with the canonical CHANGELOG.
    Copy-Item (Join-Path $Root 'CHANGELOG.md') (Join-Path $Root 'frontend\public\changelog.md') -Force
    docker compose build backend web sandbox
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
    docker save synchro-backend:latest synchro-web:latest synchro-sandbox:latest -o $Archive
    if ($LASTEXITCODE -ne 0) { throw "docker save failed" }
} finally {
    Pop-Location
}

Write-Host "Uploading images..."
scp -i $KeyPath -P $Port -o BatchMode=yes $Archive "${Server}:/tmp/synchro-images.tar"
if ($LASTEXITCODE -ne 0) { throw "scp failed" }

# Ship docker-compose.yml too: new services/networks (e.g. the sandbox runner)
# are defined there, and the server's copy is otherwise stale.
Write-Host "Uploading docker-compose.yml..."
scp -i $KeyPath -P $Port -o BatchMode=yes (Join-Path $Root 'docker-compose.yml') "${Server}:${RemoteDir}/docker-compose.yml"
if ($LASTEXITCODE -ne 0) { throw "scp compose failed" }

Write-Host "Loading images and restarting services on $Server ..."
$remote = "set -eu; cd '$RemoteDir'; test -f .env; docker load -i /tmp/synchro-images.tar; docker compose up -d; docker image prune -f >/dev/null; i=0; while [ `$i -lt 30 ]; do if curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then rm -f /tmp/synchro-images.tar; curl -fsS http://127.0.0.1:8080/health; exit 0; fi; i=`$((i+1)); sleep 2; done; rm -f /tmp/synchro-images.tar; echo 'health check failed after 60s' >&2; exit 1"
ssh -i $KeyPath -p $Port -o BatchMode=yes $Server $remote
if ($LASTEXITCODE -ne 0) { throw "remote deploy failed" }

Write-Host "Done."
