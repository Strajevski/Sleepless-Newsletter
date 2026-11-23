# Optional bot dependency environment. Does not start the bot or read the token.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath $Root).Path
if ($Root.StartsWith('\\') -or [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($Root)).DriveType -eq 'Network') {
    throw 'Run this on the bot host using its local installation path (for example C:\...), not a network share or mapped drive.'
}
$environment = Join-Path $Root '.venv-bot'
if (-not (Test-Path -LiteralPath (Join-Path $environment 'Scripts\python.exe') -PathType Leaf)) {
    & $Python -m venv $environment
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the bot environment.' }
}
$botPython = Join-Path $environment 'Scripts\python.exe'
& $botPython -m pip install -r (Join-Path $Root 'requirements-discord-bot.txt')
if ($LASTEXITCODE -ne 0) { throw 'Could not install optional bot dependencies.' }
Write-Host "Bot environment ready: $environment"
