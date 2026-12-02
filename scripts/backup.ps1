# Back up the Mardana database to a single file (Windows).
#   .\scripts\backup.ps1 [-OutDir backups] [-Database insani] [-User insani]
# Asks for the database password. Not yet run on Windows by the author; see docs/OPERATIONS.md.
param([string]$OutDir = "backups", [string]$Database = "insani", [string]$User = "insani", [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin")
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$file = Join-Path $OutDir ("insani-" + (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ") + ".dump")
& (Join-Path $PgBin "pg_dump.exe") --format=custom --no-owner --no-privileges --host=localhost --username=$User --file=$file $Database
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
Write-Host "Backup written: $file"
