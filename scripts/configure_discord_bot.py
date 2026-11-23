"""Store the Discord bot token locally without placing it in settings.json."""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from circus_newsletter.bot_installation import require_local_bot_root
from circus_newsletter.secret_store import DISCORD_BOT_SECRET_NAME, read_secret, store_secret


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--check", action="store_true", help="Check local token storage without contacting Discord")
    args = parser.parse_args()
    root = args.root.resolve()
    require_local_bot_root(root)
    if args.check:
        if not read_secret(root, DISCORD_BOT_SECRET_NAME).strip():
            raise RuntimeError("Stored bot token is empty")
        print("Bot token is stored and readable locally; Discord connection was not tested")
        return 0
    token = getpass.getpass("Discord bot token (hidden): ").strip()
    if not token:
        raise ValueError("Bot token is empty")
    store_secret(root, DISCORD_BOT_SECRET_NAME, token)
    print("Bot token stored locally; no Discord request was made")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
