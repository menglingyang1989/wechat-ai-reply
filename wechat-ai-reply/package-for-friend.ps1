$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$dist = Join-Path $PSScriptRoot "dist"
$stage = Join-Path $dist "wechat-ai-reply"
$zip = Join-Path $dist "wechat-ai-reply-share.zip"

New-Item -ItemType Directory -Force -Path $dist | Out-Null

$distFull = [System.IO.Path]::GetFullPath($dist)
$stageFull = [System.IO.Path]::GetFullPath($stage)
if (-not $stageFull.StartsWith($distFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to clean an unexpected path: $stageFull"
}
if (Test-Path $stageFull) {
    Remove-Item -LiteralPath $stageFull -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $stageFull | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stageFull "data") | Out-Null

$files = @(
    "config.yaml",
    ".env.example",
    "requirements.txt",
    "setup.ps1",
    "run.ps1",
    "start.bat",
    "FRIEND_README.txt",
    "README.md",
    "VIDEO_ANALYSIS.md"
)

foreach ($file in $files) {
    if (Test-Path $file) {
        Copy-Item -LiteralPath $file -Destination $stageFull -Force
    }
}

Copy-Item -LiteralPath "wechat_ai_reply" -Destination $stageFull -Recurse -Force

Get-ChildItem -LiteralPath $stageFull -Directory -Recurse -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $stageFull -File -Recurse |
    Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
    Remove-Item -Force

if (Test-Path "data\knowledge.txt") {
    Copy-Item -LiteralPath "data\knowledge.txt" -Destination (Join-Path $stageFull "data\knowledge.txt") -Force
} else {
    "# Put your business knowledge here." | Set-Content -LiteralPath (Join-Path $stageFull "data\knowledge.txt") -Encoding UTF8
}

if (Test-Path $zip) {
    Remove-Item -LiteralPath $zip -Force
}
Compress-Archive -Path (Join-Path $stageFull "*") -DestinationPath $zip -Force

Write-Host "Package created:"
Write-Host $zip
Write-Host ""
Write-Host "This package intentionally excludes .env, .venv, logs, events, and local runtime files."
