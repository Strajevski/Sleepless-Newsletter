import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")

HARNESS = r'''
param([string]$Root, [string]$Script)
$ErrorActionPreference = 'Stop'
function global:Get-ScheduledTask { param($TaskName, $TaskPath, $ErrorAction) @() }
function global:schtasks.exe {
    $index = [Array]::IndexOf($args, '/XML')
    if ($index -lt 0) { throw 'Missing task XML argument' }
    [xml]$global:CapturedXml = Get-Content -LiteralPath $args[$index + 1] -Raw
    $global:LASTEXITCODE = 0
}
& $Script -Root $Root -Account 'NAS\fixture'
if ($null -eq $global:CapturedXml) { throw 'Task XML was not generated' }
$command = $global:CapturedXml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='Command']").InnerText
$arguments = $global:CapturedXml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='Arguments']").InnerText
$directory = $global:CapturedXml.SelectSingleNode("//*[local-name()='Exec']/*[local-name()='WorkingDirectory']").InnerText
$enabled = $global:CapturedXml.SelectSingleNode("//*[local-name()='Settings']/*[local-name()='Enabled']").InnerText
if ($command -ne (Join-Path $Root '.venv-bot\Scripts\python.exe') -or
    $arguments -ne ('"' + (Join-Path $Root 'scripts\run_discord_bot.py') + '"') -or
    $directory -ne $Root -or $enabled -ne 'false') { throw 'Generated task values are wrong' }
Write-Output 'BOT_TASK_XML_OK'
'''


@unittest.skipUnless(sys.platform == "win32" and POWERSHELL, "Windows PowerShell task test")
class BotTaskInstallerTests(unittest.TestCase):
    def test_generated_task_xml_with_mocked_registration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / "config/secrets").mkdir(parents=True)
            (root / "config/settings.json").write_text('{"discord_bot":{"enabled":true}}',
                                                        encoding="utf-8")
            (root / "config/secrets/discord-bot-token.dpapi").write_bytes(b"fixture")
            (root / "config/discord-bot-task.xml").write_bytes(
                (PROJECT / "config/discord-bot-task.xml").read_bytes())
            (root / ".venv-bot/Scripts").mkdir(parents=True)
            (root / ".venv-bot/Scripts/python.exe").write_bytes(b"fixture")
            harness = root / "task-harness.ps1"
            harness.write_text(HARNESS, encoding="utf-8")
            result = subprocess.run(
                [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness),
                 "-Root", str(root), "-Script", str(PROJECT / "scripts/install_discord_bot_task.ps1")],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("BOT_TASK_XML_OK", result.stdout)
