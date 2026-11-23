# Register the optional bot at startup; disabled by default for inspection.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [string]$Account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name,
    [switch]$Enabled
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath $Root).Path
if ($Root.StartsWith('\\') -or [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($Root)).DriveType -eq 'Network') {
    throw 'Run this on the bot host using its local installation path (for example C:\...), not a network share or mapped drive.'
}
$python = Join-Path $Root '.venv-bot\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run setup_discord_bot.ps1 first.' }
$settingsPath = Join-Path $Root 'config\settings.json'
if (-not (Test-Path -LiteralPath $settingsPath -PathType Leaf)) { throw 'Configure settings.json first.' }
$settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json -ErrorAction Stop
if ($settings.discord_bot.enabled -ne $true) { throw 'Set discord_bot.enabled to true first.' }
if (-not (Test-Path -LiteralPath (Join-Path $Root 'config\secrets\discord-bot-token.dpapi') -PathType Leaf)) {
    throw 'Run configure_discord_bot.py locally first.'
}
. (Join-Path $PSScriptRoot 'task_ownership.ps1')
$taskName = 'Circus Newsletter Discord Bot'
Assert-CircusTaskCanBeRegistered -TaskName $taskName -Root $Root
$runtime = [System.IO.Path]::GetTempFileName()
try {
    [xml]$xml = Get-Content -LiteralPath (Join-Path $Root 'config\discord-bot-task.xml') -Raw
    $xml.SelectSingleNode("//*[local-name()='Principal']/*[local-name()='UserId']").InnerText = [string]$Account
    $xml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='Command']").InnerText = [string]$python
    $xml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='WorkingDirectory']").InnerText = [string]$Root
    $xml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='Arguments']").InnerText = '"' + (Join-Path $Root 'scripts\run_discord_bot.py') + '"'
    $enabledNode = $xml.Task.Settings.SelectSingleNode("*[local-name()='Enabled']")
    if ($null -eq $enabledNode) {
        $enabledNode = $xml.CreateElement('Enabled', $xml.DocumentElement.NamespaceURI)
        $null = $xml.Task.Settings.AppendChild($enabledNode)
    }
    $enabledNode.InnerText = if ($Enabled) { 'true' } else { 'false' }
    [System.IO.File]::WriteAllText($runtime, $xml.OuterXml, [System.Text.Encoding]::Unicode)
    & schtasks.exe /Create /F /TN $taskName /XML $runtime /RU $Account /RP '*'
    if ($LASTEXITCODE -ne 0) { throw "Bot task registration failed with code $LASTEXITCODE" }
} finally {
    Remove-Item -LiteralPath $runtime -ErrorAction SilentlyContinue
}
Write-Host "Registered $taskName; enabled=$([bool]$Enabled)"
