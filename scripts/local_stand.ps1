# Local stand for the project workspace (A4).
#
# Brings up the backend on SQLite with the agent core + project workspace flags
# ON and the mock provider (no paid model calls). The seeded test project
# "Переработка документации Synchro" is created idempotently.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File scripts/local_stand.ps1            # seed + run API
#   powershell -ExecutionPolicy Bypass -File scripts/local_stand.ps1 -SeedOnly  # just seed
#   powershell -ExecutionPolicy Bypass -File scripts/local_stand.ps1 -Email you@example.com
#
# Files live in _scratch/ (never committed). Frontend: `cd frontend; npm run dev`
# with VITE pointing at http://127.0.0.1:8000 (see docs/06-contracts/project-workspace-design.md, §9).

param(
    [string]$Email = "",
    [switch]$SeedOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$scratch = Join-Path $root "_scratch"
New-Item -ItemType Directory -Force -Path $scratch | Out-Null

$env:SYNCHRO_ENVIRONMENT = "development"
# SQLite file and workspace live in _scratch/ so the repo stays clean.
$env:SYNCHRO_DATABASE_URL = "sqlite+aiosqlite:///" + (Join-Path $scratch "local_stand.db")
$env:SYNCHRO_WORKSPACE_DIR = Join-Path $scratch "local_stand_workspace"
$env:SYNCHRO_JWT_SECRET = "local-stand-jwt-secret-at-least-32-chars"
$env:SYNCHRO_SECRETS_KEY = "local-stand-secrets-key-at-least-32-chars"
$env:SYNCHRO_ALLOW_REGISTRATION = "true"
# Agent core + project workspace, all off by default in production.
$env:SYNCHRO_AGENT_JOURNAL_ENABLED = "true"
$env:SYNCHRO_AGENT_MESSAGE_QUEUE_ENABLED = "true"
$env:SYNCHRO_PROJECT_WORKSPACE_ENABLED = "true"
# Mock provider: the stand runs without calling a paid model. Point SYNCHRO_AI_*
# at a real provider to exercise real answers.
$env:SYNCHRO_AI_PROVIDER = "mock"
$env:SYNCHRO_DEFAULT_MODEL = "test-model"
$env:SYNCHRO_AVAILABLE_MODELS = "test-model"

$python = Join-Path $root "backend\.venv\Scripts\python.exe"
Push-Location (Join-Path $root "backend")
try {
    # SQLite schema is created by the seed CLI (create_all); PostgreSQL uses alembic.
    if ($Email -eq "") { $Email = "owner@example.com" }
    & $python -m app.seed_workspace --email $Email --password "local-stand-password"
    if ($SeedOnly) { return }
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
