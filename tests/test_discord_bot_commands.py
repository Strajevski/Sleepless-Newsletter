import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from circus_newsletter.settings import DEFAULTS

try:
    from circus_newsletter.discord_bot import SleeplessBot, _issue, _reply
except ImportError:
    SleeplessBot = None


@unittest.skipIf(SleeplessBot is None, "optional discord.py dependency is not installed")
class BotCommandTests(unittest.TestCase):
    def test_commands_are_registered_only_for_configured_guild(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            settings = copy.deepcopy(DEFAULTS)
            settings["email"]["login_address"] = "newsletter@example.com"
            settings["newsletter"]["sender_address"] = "newsletter@example.com"
            settings["discord_bot"].update(enabled=True,
                                           application_id="111111111111111111",
                                           guild_id="222222222222222222")
            (root / "config/settings.json").write_text(json.dumps(settings), encoding="utf-8")
            bot = SleeplessBot(root)
            commands = bot.tree.get_commands(guild=bot.guild)
            self.assertEqual([command.name for command in commands], ["sleepless"])
            self.assertEqual(bot.tree.get_commands(), [])
            names = {command.name for command in commands[0].commands}
            self.assertEqual(names, {"status", "schedule", "submissions", "issue"})
            submissions = next(c for c in commands[0].commands if c.name == "submissions")
            self.assertEqual({c.name for c in submissions.commands}, {"list", "show"})


@unittest.skipIf(SleeplessBot is None, "optional discord.py dependency is not installed")
class BotAttachmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_submission_uses_interaction_file_limit(self):
        send = AsyncMock()
        interaction = SimpleNamespace(filesize_limit=3000,
                                      followup=SimpleNamespace(send=send))
        await _reply(interaction, "x" * 2000, filename="submission.txt")
        send.assert_awaited_once()
        self.assertEqual(send.await_args.kwargs["file"].filename, "submission.txt")

    async def test_issue_uses_interaction_file_limit(self):
        send = AsyncMock()
        interaction = SimpleNamespace(filesize_limit=3000,
                                      response=SimpleNamespace(defer=AsyncMock()),
                                      followup=SimpleNamespace(send=send))
        with tempfile.TemporaryDirectory() as temporary, \
             patch("circus_newsletter.discord_bot.bot_read.load_schedule", return_value={}), \
             patch("circus_newsletter.discord_bot.bot_read.issue_week", return_value="2026-W47"), \
             patch("circus_newsletter.discord_bot.bot_read.issue_state",
                   return_value=("working preview", Path(temporary) / "issue-preview.html")), \
             patch("circus_newsletter.discord_bot.bot_read.issue_attachment",
                   return_value=("issue-preview.html", b"x" * 2000)):
            await _issue(interaction, Path(temporary), "2026-W47")
        send.assert_awaited_once()
        self.assertEqual(send.await_args.kwargs["file"].filename, "issue-preview.html")


@unittest.skipIf(SleeplessBot is None, "optional discord.py dependency is not installed")
class BotNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_uses_shared_event_journal_and_yields_to_webhook(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config").mkdir()
            settings = copy.deepcopy(DEFAULTS)
            settings["email"]["login_address"] = "newsletter@example.com"
            settings["newsletter"]["sender_address"] = "newsletter@example.com"
            settings["discord_bot"].update(enabled=True,
                                           application_id="111111111111111111",
                                           guild_id="222222222222222222",
                                           notification_channel_id="333333333333333333")
            (root / "config/settings.json").write_text(json.dumps(settings), encoding="utf-8")
            (root / "state").mkdir()
            (root / "state/editor-alerts.json").write_text('{"2026-W47": "Editor unavailable"}')
            (root / "state/discord-delivered.json").write_text('{}')
            bot = SleeplessBot(root)
            channel = AsyncMock()
            channel.send.return_value.id = 123
            channel.guild.id = 222222222222222222
            with patch.object(bot, "get_channel", return_value=channel):
                await bot._dispatch_notifications(333333333333333333)
                await bot._dispatch_notifications(333333333333333333)
                self.assertEqual(channel.send.await_count, 1)
                delivered = json.loads((root / "state/discord-delivered.json").read_text())
                self.assertEqual(delivered["editor-unavailable:2026-W47"]["transport"], "bot")
                (root / "config/secrets").mkdir()
                (root / "config/secrets/discord-webhook.dpapi").write_bytes(b"placeholder")
                (root / "state/editor-alerts.json").write_text(
                    '{"2026-W47": "Editor unavailable", "2026-W48": "Another issue"}')
                await bot._dispatch_notifications(333333333333333333)
                self.assertEqual(channel.send.await_count, 1)


if __name__ == "__main__":
    unittest.main()
