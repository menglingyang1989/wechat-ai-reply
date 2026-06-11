param(
    [switch]$BotOnly,
    [switch]$Send
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    throw "Virtual environment not found. Run .\setup.ps1 first."
}

$botArgs = @("-m", "wechat_ai_reply", "--config", "config.yaml")
if (-not $BotOnly) {
    $botArgs += "--console"
}
if ($Send) {
    $botArgs += "--send"
}

.\.venv\Scripts\python.exe @botArgs
