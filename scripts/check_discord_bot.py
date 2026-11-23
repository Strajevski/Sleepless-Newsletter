"""Offline check of optional bot settings and local credentials; never connects to Discord."""

import argparse
import importlib.metadata
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from circus_newsletter.bot_installation import require_local_bot_root
from circus_newsletter.secret_store import DISCORD_BOT_SECRET_NAME, read_secret
from circus_newsletter.settings import data_directory, load_settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    root = args.root.resolve()
    require_local_bot_root(root)
    config = load_settings(root)["discord_bot"]
    if not config["enabled"]:
        raise ValueError("Set discord_bot.enabled to true for a bot installation")
    try:
        importlib.metadata.version("discord.py")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit(
            "discord.py is missing from this Python environment. On the bot host, "
            "run scripts\\setup_discord_bot.ps1 if needed, then use "
            ".\\.venv-bot\\Scripts\\python.exe scripts\\check_discord_bot.py "
            "from the installation root."
        ) from exc
    if not read_secret(root, DISCORD_BOT_SECRET_NAME).strip():
        raise ValueError("Bot token is empty")
    archive = data_directory(root) / "issues"
    print("Discord bot settings, dependency, and local token: ready")
    print("Archive directory:", "present" if archive.is_dir() else "not yet present")
    print("No Discord, mailbox, or SMTP connection was made")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
