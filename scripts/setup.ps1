# One-command local setup for ValueHealth Track A (Windows PowerShell).
# Run from the repository root. This does not delete the Docker volume.
$ErrorActionPreference = "Stop"

function Invoke-Step {
    param([string]$Label, [scriptblock]$Command)
    Write-Host "`n== $Label ==" -ForegroundColor Cyan
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "Step failed: $Label (exit code $LASTEXITCODE)"
    }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker CLI not found. Install/start Docker Desktop first."
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python not found. Install Python 3.11+ and ensure python is on PATH."
}

Invoke-Step "Start PostgreSQL" { docker compose up -d db }

Write-Host "Waiting for PostgreSQL health..."
$healthy = $false
for ($attempt = 1; $attempt -le 30; $attempt++) {
    $status = docker inspect --format='{{.State.Health.Status}}' valuehealth-postgres 2>$null
    if ($LASTEXITCODE -eq 0 -and $status -eq "healthy") {
        $healthy = $true
        break
    }
    Start-Sleep -Seconds 2
}
if (-not $healthy) {
    docker compose logs db
    throw "PostgreSQL did not become healthy within 60 seconds."
}

# Apply idempotent schema, additive migrations, and indexes on both fresh
# and already-initialized local volumes.
$setupFiles = @(
    "sql/schema.sql",
    "sql/migrations/001_add_bill_manager_note.sql",
    "sql/migrations/002_seed_kickoff_policy_rules.sql",
    "sql/indexes.sql"
)
foreach ($file in $setupFiles) {
    $remote = "/tmp/" + [System.IO.Path]::GetFileName($file)
    Invoke-Step "Copy $file into PostgreSQL container" {
        docker compose cp $file "db:$remote"
    }
    Invoke-Step "Apply $file" {
        docker compose exec -T db psql -v ON_ERROR_STOP=1 -U valuehealth -d valuehealth -f $remote
    }
}

Invoke-Step "Generate deterministic synthetic seed data" { python scripts/generate_data.py }
Invoke-Step "Create employee-grouped development/test split" { python scripts/split_data.py }
Invoke-Step "Load seed data into PostgreSQL" { python scripts/load_data.py }

Write-Host "`nSETUP COMPLETE" -ForegroundColor Green
Write-Host "PostgreSQL is ready. Start the application with: docker compose up --build -d"
Write-Host "API health: http://localhost:8000/health"
Write-Host "API version: http://localhost:8000/version"
Write-Host "Streamlit: http://localhost:8501"
