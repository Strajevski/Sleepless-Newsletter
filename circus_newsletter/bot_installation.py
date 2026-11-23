"""Checks for the machine-local bot installation and credential store."""

import ctypes
import os
from pathlib import Path


def require_local_bot_root(root: Path) -> None:
    """Reject a network installation before storing a machine-bound token."""
    if os.name != "nt":
        return
    anchor = root.anchor
    if anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(anchor) == 4:
        raise RuntimeError(
            "The bot installation is on a network path. Open PowerShell on the bot host "
            "and use that machine's local installation path (for example C:\\...), "
            "then run this command again. The DPAPI token is bound to the machine "
            "where Python runs."
        )


def validate_bot_token(value: str) -> None:
    """Catch failed Windows console paste before a network login attempt."""
    if not value:
        raise ValueError("Bot token is empty")
    if any(not 33 <= ord(char) <= 126 for char in value):
        raise ValueError(
            "Bot token contains whitespace or a control character. The Windows hidden "
            "prompt may capture Ctrl+V rather than paste; use --stdin with a clipboard "
            "pipe or paste using the terminal's context menu."
        )
