Development and production are checkouts of the same clean Git history. GitHub (when configured) and the local bare remote store that history; a portable release is an archive of a selected commit, not an independently maintained source tree.

Make and test changes in the development checkout, commit them, and push them to the canonical remote. Production should be updated only to a tested commit or release tag. Publishing development commits does not automatically deploy them.

Before updating production, inspect `git status`, back up the affected files and private configuration, and pause the existing newsletter tasks while no task or manual operation is running. Fetch the intended release, inspect its changes, update the checkout, run the automated tests and offline doctor, then restore the previous task enabled states. Do not run setup or task installers as part of an ordinary source update unless that release explicitly requires an installation migration.

## Routine production update

Commit and test changes in development, then publish the intended commit with `git push github main` (and `git push origin main` for the local bare remote). On the production Windows host, use an elevated PowerShell session under the installation's Windows account:

```powershell
cd 'C:\Newsletter'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\update_production.ps1
```

The script defaults to the `origin` remote and `main` branch. It accepts production's detached HEAD or a checked-out `main`, and requires a fast-forward with no staged, unstaged content, or untracked files. A status-only line-ending change does not block it. If the production checkout names the published remote differently, inspect `git remote -v` and pass `-Remote github` (or the correct name). It verifies task ownership, waits for the ordinary newsletter tasks to be idle, pauses their triggers, stops a running Discord bot, saves a source and private-configuration backup under ignored `private/deploy-backups/`, updates Git, runs the test suite and offline doctor with `.venv-host`, then restores the tasks that were enabled. If checks fail after updating code, the tasks remain disabled for inspection. It does not install dependencies or migrate configuration; releases that need those steps require a separate plan.

Replace `C:\Newsletter` in the example with the production checkout path.

The script must already exist in the production checkout. For its first deployment, back up the checkout and private configuration, disable the enabled Circus tasks, wait for intake and delivery to finish, and stop the Discord bot. Then, on the production host, run:

```powershell
git fetch origin main
git merge --ff-only FETCH_HEAD
.\.venv-host\Scripts\python.exe -m unittest discover -s tests
.\.venv-host\Scripts\python.exe scripts\doctor.py --offline
```

Restore only the tasks that were previously enabled after the checks pass; restart the bot if it was running. This works from production's detached HEAD without moving its old local `main` branch. Later updates can use the script. Do not run it from a network share on another computer: Task Scheduler and protected credentials belong to the production host.

Keep mailbox identity, credentials, roster, relay mapping and runtime data private. `config/settings.json`, legacy `config/mail.json`, `config/roster.json`, `config/relays.local.json`, `config/secrets/`, issues, submissions, journals, logs and local environments are ignored. Inspect staged files before every public commit. Schedule and model configuration files are tracked; review local configuration changes before updating or committing them.

The initial consolidation retains production's three existing task registrations and their timings. The portable installers' two-task layout is available for new installations, but replacing an existing task layout is a separate operational change. Do not register duplicate task layouts.

The retired repositories and migration backups contain private history and configuration. Keep them private and never add them as public remotes or merge their history into the clean repository. They are recovery copies, not active development branches.
