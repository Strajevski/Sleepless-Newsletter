# Preview by default. Removes only this installation's optional bot task.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$Apply,
    [switch]$Yes,
    [switch]$RemoveEnvironment,
    [switch]$RemoveCredential
)
$ErrorActionPreference = 'Stop'
if ($Yes -and -not $Apply) { throw '-Yes requires -Apply.' }
$Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\', '/')
if ($Root.StartsWith('\\') -or $Root -eq [System.IO.Path]::GetPathRoot($Root).TrimEnd('\', '/')) {
    throw 'Select a local installation folder, not a share or volume root.'
}
$drive = [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($Root))
if ($drive.DriveType -eq [System.IO.DriveType]::Network) { throw 'Mapped network drives are not removal targets.' }
$ancestor = $Root
while ($ancestor) {
    if (Test-Path -LiteralPath $ancestor) {
        if ((Get-Item -LiteralPath $ancestor -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw 'A link or junction is present in the installation path.'
        }
    }
    $parent = Split-Path -Parent $ancestor
    if ($parent -eq $ancestor) { break }
    $ancestor = $parent
}
if (-not (Test-Path -LiteralPath (Join-Path $Root 'circus_newsletter') -PathType Container)) {
    throw 'The selected folder is not a newsletter installation.'
}
. (Join-Path $PSScriptRoot 'task_ownership.ps1')
$taskName = 'Circus Newsletter Discord Bot'
$task = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
if ($task -and -not (Get-CircusTaskOwnership -Task $task -Root $Root)) {
    throw 'The bot task belongs to another or unrecognised installation.'
}
$environment = [System.IO.Path]::GetFullPath((Join-Path $Root '.venv-bot'))
if (-not $environment.StartsWith($Root + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Bot environment is outside the selected installation.'
}
if ($RemoveEnvironment -and (Test-Path -LiteralPath $environment)) {
    foreach ($item in @((Get-Item -LiteralPath $environment -Force)) +
                     @(Get-ChildItem -LiteralPath $environment -Recurse -Force -ErrorAction Stop)) {
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw 'The bot environment contains a link or junction; inspect it manually.'
        }
        if ($item.PSIsContainer -and $item.Name -in @('issues', 'state', 'revisions', 'announcements')) {
            throw 'The bot environment contains private runtime data; inspect it manually.'
        }
    }
    $settings = Get-Content -LiteralPath (Join-Path $Root 'config\settings.json') -Raw | ConvertFrom-Json
    $dataPath = [string]$settings.storage.data_directory
    if (-not $dataPath) { $dataPath = '.' }
    $dataFull = if ([System.IO.Path]::IsPathRooted($dataPath)) {
        [System.IO.Path]::GetFullPath($dataPath)
    } else { [System.IO.Path]::GetFullPath((Join-Path $Root $dataPath)) }
    if ($dataFull -eq $environment -or $dataFull.StartsWith($environment + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Runtime data is configured inside the bot environment.'
    }
}
$credential = Join-Path $Root 'config\secrets\discord-bot-token.dpapi'
Write-Host "Installation: $Root"
if ($task) { Write-Host "Remove owned task: $taskName" }
if ($RemoveEnvironment -and (Test-Path -LiteralPath $environment)) { Write-Host "Remove bot environment: $environment" }
if ($RemoveCredential -and (Test-Path -LiteralPath $credential)) { Write-Host "Remove bot credential: $credential" }
Write-Host 'Newsletter tasks, webhook, settings, archives, journals, and source will remain.'
if (-not $Apply) { Write-Host 'Preview only. Use -Apply to apply this plan.'; return }
if (-not $Yes -and (Read-Host 'Type UNINSTALL BOT to apply this plan') -cne 'UNINSTALL BOT') {
    Write-Host 'Cancelled.'
    return
}
if ($task) {
    $current = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop
    if (-not (Get-CircusTaskOwnership -Task $current -Root $Root)) { throw 'Task ownership changed.' }
    $null = Disable-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop
    if ($current.State -eq 'Running') { Stop-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop }
    $current = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop
    if ($current.State -eq 'Running') { throw 'Bot task did not stop; environment was preserved.' }
    Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false -ErrorAction Stop
}
if ($RemoveEnvironment -and (Test-Path -LiteralPath $environment)) {
    if ((Get-Item -LiteralPath $environment -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
        throw 'Bot environment became a link or junction; removal stopped.'
    }
    $references = @(Get-ScheduledTask -ErrorAction Stop | Where-Object {
        @($_.Actions | Where-Object { [string]$_.Execute -like "$environment\*" }).Count -gt 0
    })
    if ($references.Count) { throw 'Another task references the bot environment.' }
    Remove-Item -LiteralPath $environment -Recurse -Force -ErrorAction Stop
}
if ($RemoveCredential -and (Test-Path -LiteralPath $credential)) {
    Remove-Item -LiteralPath $credential -Force -ErrorAction Stop
}
Write-Host 'Optional bot uninstall complete.'
