# Run on the production Windows host, from any directory, after publishing main.
param(
    [string]$Remote = 'origin',
    [string]$Branch = 'main'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'task_ownership.ps1')

function Invoke-Git([string[]]$Arguments) {
    & git @Arguments
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed (exit $LASTEXITCODE)" }
}

function Invoke-Python([string]$Python, [string[]]$Arguments) {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python check failed (exit $LASTEXITCODE): $($Arguments -join ' ')" }
}

$taskNames = @('Circus Newsletter Intake', 'Circus Newsletter Final Build',
               'Circus Newsletter Delivery', 'Circus Newsletter Discord Bot')
$paused = @()
$botWasRunning = $false
$codeChanged = $false
$checksPassed = $false

Push-Location -LiteralPath $root
try {
    $top = [string](Invoke-Git @('rev-parse', '--show-toplevel'))
    if ([System.IO.Path]::GetFullPath($top).TrimEnd('\', '/') -ne $root.TrimEnd('\', '/')) {
        throw "The script is not in the production Git checkout: $root"
    }
    $currentBranch = & git symbolic-ref --quiet --short HEAD
    if ($LASTEXITCODE -notin @(0, 1)) { throw 'Could not identify the checked-out Git branch.' }
    if ($LASTEXITCODE -eq 0 -and $currentBranch -ne $Branch) {
        throw "Checkout is on '$currentBranch', expected '$Branch' or detached HEAD."
    }
    # Some Windows installations report a tracked file as modified solely
    # because its stat/line-ending metadata is stale. Compare content instead.
    & git diff --quiet --exit-code
    if ($LASTEXITCODE -ne 0) { throw 'The production checkout has unstaged content changes.' }
    & git diff --cached --quiet --exit-code
    if ($LASTEXITCODE -ne 0) { throw 'The production checkout has staged changes.' }
    if (@(Invoke-Git @('ls-files', '--others', '--exclude-standard')).Count) {
        throw 'The production checkout has untracked files.'
    }
    $null = Invoke-Git @('remote', 'get-url', $Remote)
    $python = Join-Path $root '.venv-host\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Production Python is missing: $python"
    }

    # Download first, while the existing installation is still running normally.
    Invoke-Git @('fetch', '--tags', $Remote, $Branch)
    $oldCommit = [string](Invoke-Git @('rev-parse', 'HEAD'))
    $newCommit = [string](Invoke-Git @('rev-parse', 'FETCH_HEAD'))
    if ($newCommit -eq $oldCommit) {
        Write-Host "Already up to date: $($oldCommit.Substring(0, 7))"
        return
    }
    & git merge-base --is-ancestor HEAD FETCH_HEAD
    if ($LASTEXITCODE -ne 0) { throw 'The fetched commit is not a fast-forward of production. No files were changed.' }
    Write-Host "Updating $($oldCommit.Substring(0, 7)) -> $($newCommit.Substring(0, 7))"
    Invoke-Git @('diff', '--stat', 'HEAD', 'FETCH_HEAD')

    $allTasks = @(Get-ScheduledTask -ErrorAction Stop)
    $owned = @($allTasks | Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -in $taskNames })
    if (-not $owned.Count) { throw 'No Circus Newsletter tasks were found for this installation.' }
    foreach ($task in $owned) {
        if (-not (Get-CircusTaskOwnership -Task $task -Root $root)) {
            throw "Task '$($task.TaskName)' does not belong to this checkout. No tasks were changed."
        }
        if ($task.State -eq 'Running' -and $task.TaskName -ne 'Circus Newsletter Discord Bot') {
            throw "Task '$($task.TaskName)' is running. Retry after it finishes."
        }
        if ($task.State -eq 'Running' -and $task.TaskName -eq 'Circus Newsletter Discord Bot') {
            $botWasRunning = $true
        }
    }

    # Pause only tasks that were enabled. A disabled task remains disabled.
    foreach ($task in $owned) {
        if ($task.State -ne 'Disabled') {
            Disable-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction Stop | Out-Null
            $paused += $task
        }
    }
    foreach ($task in $owned) {
        $fresh = Get-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction Stop
        if ($task.TaskName -eq 'Circus Newsletter Discord Bot' -and $botWasRunning) {
            Stop-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction Stop
        } elseif ($fresh.State -eq 'Running') {
            throw "Task '$($task.TaskName)' started during the pause. Retry after it finishes."
        }
    }
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $running = @($owned | Where-Object {
            (Get-ScheduledTask -TaskName $_.TaskName -TaskPath $_.TaskPath -ErrorAction Stop).State -eq 'Running'
        })
        if (-not $running.Count) { break }
        Start-Sleep -Seconds 1
    }
    if ($running.Count) { throw 'A newsletter task did not stop within 30 seconds.' }

    # Keep a recoverable source snapshot and copies of ignored private configuration.
    $backup = Join-Path $root ('private\deploy-backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    New-Item -ItemType Directory -Path $backup -Force -ErrorAction Stop | Out-Null
    Invoke-Git @('archive', '--format=zip', "--output=$(Join-Path $backup 'source-before.zip')", 'HEAD')
    foreach ($relative in @('config\settings.json', 'config\roster.json',
                            'config\relays.local.json', 'config\mail.json')) {
        $source = Join-Path $root $relative
        if (Test-Path -LiteralPath $source -PathType Leaf) {
            $destination = Join-Path $backup $relative
            New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
            Copy-Item -LiteralPath $source -Destination $destination -ErrorAction Stop
        }
    }
    Write-Host "Backup: $backup"

    Invoke-Git @('merge', '--ff-only', 'FETCH_HEAD')
    $codeChanged = $true
    Invoke-Python $python @('-m', 'unittest', 'discover', '-s', 'tests')
    Invoke-Python $python @('scripts\doctor.py', '--offline')
    $checksPassed = $true
    Write-Host "Production updated to $($newCommit.Substring(0, 7)); checks passed."
} finally {
    if ($checksPassed -or -not $codeChanged) {
        foreach ($task in $paused) {
            Enable-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction Stop | Out-Null
        }
        if ($botWasRunning) {
            Start-ScheduledTask -TaskName 'Circus Newsletter Discord Bot' -TaskPath '\' -ErrorAction Stop
        }
        if ($paused.Count) { Write-Host 'Previous task enabled states restored.' }
    } else {
        Write-Warning 'Checks failed after the code update. Newsletter tasks remain disabled; inspect the failure and backup before resuming.'
    }
    Pop-Location
}
