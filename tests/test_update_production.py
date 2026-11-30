import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")
GIT = shutil.which("git.exe")

HARNESS = r'''
param([string]$Script, [switch]$ExpectFailure)
$ErrorActionPreference = 'Stop'
$global:Task = [pscustomobject]@{
    TaskName = 'Circus Newsletter Delivery'; TaskPath = '\'; State = 'Ready'
}
function global:Get-ScheduledTask {
    param($TaskName, $TaskPath, $ErrorAction)
    return $global:Task
}
function global:Disable-ScheduledTask {
    param($TaskName, $TaskPath, $ErrorAction)
    $global:Task.State = 'Disabled'
}
function global:Enable-ScheduledTask {
    param($TaskName, $TaskPath, $ErrorAction)
    $global:Task.State = 'Ready'
}
$failed = $false
try { & $Script } catch {
    $failed = $true
    if (-not $ExpectFailure) { throw }
    Write-Output ('EXPECTED_ERROR:' + $_.Exception.Message)
}
if ($ExpectFailure) {
    if (-not $failed -or $global:Task.State -ne 'Disabled') {
        throw 'Failed update did not leave the task disabled'
    }
} elseif ($global:Task.State -ne 'Ready') { throw 'Task state was not restored' }
'''


@unittest.skipUnless(sys.platform == "win32" and POWERSHELL and GIT,
                     "Windows PowerShell deployment test")
class UpdateProductionTests(unittest.TestCase):
    def run_git(self, directory, *args):
        result = subprocess.run([GIT, *args], cwd=directory, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.strip()

    def test_fast_forward_checks_and_restores_task(self):
        with tempfile.TemporaryDirectory(prefix="circus deploy ") as temporary:
            base = Path(temporary)
            source = base / "source"
            production = base / "production"
            remote = base / "published.git"
            source.mkdir()
            self.run_git(base, "init", "--bare", str(remote))
            self.run_git(source, "init", "-b", "main")
            self.run_git(source, "config", "user.name", "Fixture")
            self.run_git(source, "config", "user.email", "fixture@example.com")
            (source / "scripts").mkdir()
            (source / "tests").mkdir()
            (source / "scripts/update_production.ps1").write_bytes(
                (PROJECT / "scripts/update_production.ps1").read_bytes())
            (source / "scripts/task_ownership.ps1").write_text(
                "function Get-CircusTaskOwnership { return $true }\n", encoding="utf-8")
            (source / "scripts/doctor.py").write_text("print('ready')\n", encoding="utf-8")
            (source / "tests/test_smoke.py").write_text(
                "import unittest\nclass Smoke(unittest.TestCase):\n"
                "    def test_ready(self): self.assertTrue(True)\n", encoding="utf-8")
            (source / ".gitignore").write_text(
                ".venv-host/\nprivate/\n__pycache__/\n*.pyc\n", encoding="utf-8")
            self.run_git(source, "add", ".")
            self.run_git(source, "commit", "-m", "initial")
            self.run_git(source, "remote", "add", "github", str(remote))
            self.run_git(source, "push", "-u", "github", "main")
            self.run_git(base, "clone", "-b", "main", str(remote), str(production))
            self.run_git(production, "checkout", "--detach")
            python = production / ".venv-host/Scripts/python.exe"
            python.parent.mkdir(parents=True)
            # A venv's python.exe depends on its adjacent pyvenv.cfg; the
            # standalone base executable works in this temporary checkout.
            shutil.copy2(getattr(sys, "_base_executable", sys.executable), python)
            (source / "README.md").write_text("new release\n", encoding="utf-8")
            self.run_git(source, "add", "README.md")
            self.run_git(source, "commit", "-m", "published change")
            self.run_git(source, "push", "github", "main")
            harness = base / "harness.ps1"
            harness.write_text(HARNESS, encoding="utf-8")
            result = subprocess.run(
                [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 str(harness), "-Script", str(production / "scripts/update_production.ps1")],
                capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("checks passed", result.stdout)
            self.assertEqual((production / "README.md").read_text(encoding="utf-8"),
                             "new release\n")
            self.assertEqual(self.run_git(production, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
            self.assertEqual(self.run_git(production, "rev-parse", "HEAD"),
                             self.run_git(source, "rev-parse", "HEAD"))
            backups = list((production / "private/deploy-backups").glob("*/source-before.zip"))
            self.assertEqual(len(backups), 1)

            (source / "scripts/doctor.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
            self.run_git(source, "add", "scripts/doctor.py")
            self.run_git(source, "commit", "-m", "failing check fixture")
            self.run_git(source, "push", "github", "main")
            failed = subprocess.run(
                [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 str(harness), "-Script", str(production / "scripts/update_production.ps1"),
                 "-ExpectFailure"], capture_output=True, text=True, timeout=90)
            self.assertEqual(failed.returncode, 0, failed.stdout + failed.stderr)
            self.assertIn("tasks remain disabled", failed.stdout + failed.stderr)


if __name__ == "__main__":
    unittest.main()
