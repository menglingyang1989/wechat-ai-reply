$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    $created = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3.11 -m venv .venv *> $null
        $created = $LASTEXITCODE -eq 0
        if (-not $created) {
            py -3 -m venv .venv *> $null
            $created = $LASTEXITCODE -eq 0
        }
    }
    if (-not $created) {
        python -m venv .venv
    }
}

.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Please fill DEEPSEEK_API_KEY before running."
}

Write-Host "Setup complete."
