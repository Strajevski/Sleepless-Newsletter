# Optional Sleepless Nights Discord bot

Sleepless Nights is a separate Python process in the newsletter installation. It reads the
configured runtime archive and provides read-only `/sleepless` commands. It does not fetch
mail, generate issues, or send email. Administrative commands are not included.

The bot uses Discord's Gateway, so no public web endpoint or Interactions Endpoint URL is
needed. Each newsletter installation uses its own Discord application and bot token.

## 1. Create and install a Discord application

In the Discord Developer Portal, create an application and bot user. Enable Guild Install,
and authorize the `bot` and `applications.commands` scopes. Grant View Channels, Send
Messages, and Attach Files. Leave privileged intents off. Install it in the intended
server. You may leave Public Bot off; in that case the application owner must use a
custom OAuth2 authorization link to install it.

Copy the Application ID, Server ID, and the channel ID for automatic bot notifications.
The Public Key is not needed. Leave Interactions Endpoint URL empty. Keep the bot token
private and enter it only in step 4. The bot will remain offline until the process starts.

## 2. Add optional settings

Use the installation's private `config/settings.json`, not the tracked example. Add this
object alongside its existing top-level sections:

```json
"discord_bot": {
  "enabled": true,
  "application_id": "YOUR_APPLICATION_ID",
  "guild_id": "YOUR_SERVER_ID",
  "notification_channel_id": "YOUR_CHANNEL_ID"
}
```

Use Discord ID strings. `notification_channel_id` may be empty to disable automatic bot
alerts while keeping slash commands. Keep `notifications.discord_enabled` independent:

| Webhook switch | Bot switch | Result |
| --- | --- | --- |
| false | false | Neither integration runs. |
| true | false | Existing webhook alerts only. |
| false | true | Bot commands and bot alerts when a channel is configured. |
| true | true | Bot commands; the configured webhook owns alerts. If its credential is absent or marked invalid, the bot sends pending alerts. |

Both transports use `state/discord-delivered.json` and the same event keys. Turning on a
new transport baselines events already in the archive instead of flooding the channel.
The bot never stores a token in `settings.json`.

The installation root contains `config`, `scripts`, and `templates`. Runtime files are
under `storage.data_directory`, resolved relative to that installation when the value
is relative. All bot archive paths use `data_directory(root)`, so a different data
location needs no code edits. The server and channel IDs are also per-installation
settings, never code constants.

Set `storage.data_directory` to the directory **containing** `issues`, not to
`issues` itself. For example, if an installation keeps archives under
`D:\NewsletterData\issues`, set the value to `D:\\NewsletterData` in JSON.
The offline check reports `Archive directory: not yet present` until that
location exists. This is expected in a new dev installation, but submission
and issue commands need a populated archive to return content.

## 3. Install the optional bot environment

On the Windows host that will run the bot, use Python 3.11 or newer and run from the
installation folder:

Open PowerShell **on that host** (for example, through Remote Desktop). Check
`$env:COMPUTERNAME`, then change to the local installation path such as `C:\...`.
Do not run setup or token entry from a `\\Nas\...` prompt on another computer:
Python would execute there, and a DPAPI token created there would not work on
the NAS. A mapped network drive has the same problem. The configured
`storage.data_directory` may still point to a different data location.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_discord_bot.ps1
```

This creates `.venv-bot` and installs only `requirements-discord-bot.txt`. It does not
change `.venv-host`, start the bot, or contact the newsletter mailbox. You can supply
`-Root` and `-Python` to select another installation and Python executable.

## 4. Enter the token locally

Run this **on the bot host**, under the Windows account that will run its scheduled task:

```powershell
.\.venv-bot\Scripts\python.exe scripts\configure_discord_bot.py
```

Paste the bot token only at the hidden `Discord bot token` prompt. The token is stored
as `config/secrets/discord-bot-token.dpapi` using the existing Windows DPAPI store and
restricted directory ACL. It is bound to the machine, so repeat this step when moving
from dev to production. Do not copy the DPAPI file, put the token in JSON, or pass it
on a command line.

On some Windows terminals, Ctrl+V at Python's hidden prompt enters a control
character instead of pasting. If that happens, copy the token to the clipboard
and pipe it directly to the helper instead:

```powershell
Get-Clipboard -Raw | .\.venv-bot\Scripts\python.exe scripts\configure_discord_bot.py --stdin
```

The token does not appear in the command line or output. Clear your clipboard
afterward if desired. The helper rejects control characters and whitespace in
either entry mode.

To check local storage without contacting Discord:

```powershell
.\.venv-bot\Scripts\python.exe scripts\configure_discord_bot.py --check
.\.venv-bot\Scripts\python.exe scripts\check_discord_bot.py
```

Use the virtual environment's Python for both checks. Running `python
scripts\check_discord_bot.py` may select a global Python without `discord.py`.

## 5. Test interactively

Run exactly one copy of an application at a time. If a dev copy uses the same Discord
application, stop it before starting production. Start the bot in a terminal:

```powershell
.\.venv-bot\Scripts\python.exe scripts\run_discord_bot.py
```

The bot registers its commands for the configured server on startup. In that server,
try `/sleepless schedule`, then `/sleepless status`, followed by submissions and issue
commands for a known archive week. If a week is omitted for `/sleepless issue`, the
current newsletter week is used. Use `2026-W47` or `2026-47` style when a week is supplied.
Submission contents include the archived text body, not the original image or file
attachments. Long submission text is returned as a `.txt` attachment. A preview with referenced
images is returned as a ZIP containing its HTML and those images. If the package is
over Discord's upload limit, the bot tries `issue.txt`.

The bot writes operational errors to the configured runtime `logs/discord-bot.log`.
The connection is outbound; no inbound port or public web server is required. Stop
the interactive process with Ctrl+C after testing.

## 6. Register Windows startup

After interactive checks pass, stop the interactive bot with Ctrl+C. On the
machine that will keep the bot online, open **PowerShell as Administrator**
in its local installation folder and register a bot task **disabled**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_discord_bot_task.ps1
```

The installer checks task ownership, the optional environment, bot settings, and the
local token, then prompts for the Windows account password through Task Scheduler.
Enter that password only in the local prompt.
Inspect its working directory, Python path, action, and account. Enable and start it:

```powershell
Enable-ScheduledTask -TaskName 'Circus Newsletter Discord Bot'
Start-ScheduledTask -TaskName 'Circus Newsletter Discord Bot'
Get-ScheduledTask -TaskName 'Circus Newsletter Discord Bot'
```

The task starts at boot and retries a failed process up to three times. It is separate
from the newsletter's Final Build and Delivery tasks. Use the same Windows account
that configured the token and has read access to the installation and archive. The
bot needs write access to the runtime `logs` and `state` directories for its log and
notification journal.

## Updates and migration

Move source through Git, then install or update the optional bot dependencies on the
target host. Keep private `settings.json`, the roster, the archive, state, delivery
journals, and credentials on that host. Do not copy a virtual environment or DPAPI
credential between machines. Preserve `state/discord-delivered.json` when moving
runtime data; it prevents repeat alerts. Stop the dev bot before starting another copy
with the same token.

## Disable or uninstall

Set `discord_bot.enabled` to false and stop the task to disable commands. To preview
removal of the bot's owned startup task without affecting the newsletter:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_discord_bot.ps1
```

Add `-Apply` to remove the task after a confirmation prompt. Add `-RemoveEnvironment`
and/or `-RemoveCredential` to the preview and apply commands for those optional files.
The bot uninstall preserves the newsletter archive, webhook, delivery journals,
settings, and source. The main newsletter uninstall also recognises the bot task and
environment when removing a complete local installation.
