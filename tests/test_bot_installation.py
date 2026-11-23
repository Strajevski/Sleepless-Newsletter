import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from circus_newsletter.bot_installation import validate_bot_token
from scripts.configure_discord_bot import main as configure_bot


class BotTokenEntryTests(unittest.TestCase):
    def test_hidden_prompt_control_character_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "control character"):
            validate_bot_token("\x16")

    def test_clipboard_pipe_trims_newline_and_stores_token(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch("sys.argv", ["configure_discord_bot.py", "--root", temporary, "--stdin"]), \
                 patch("sys.stdin", io.StringIO("example.token.value\r\n")), \
                 patch("scripts.configure_discord_bot.store_secret") as store:
                self.assertEqual(configure_bot(), 0)
                store.assert_called_once_with(Path(temporary).resolve(),
                                              "discord-bot-token.dpapi", "example.token.value")
