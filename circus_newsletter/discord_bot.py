"""Optional Sleepless Nights Gateway bot. Import only in the bot environment."""

from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timezone
from pathlib import Path

import discord
from discord import app_commands

from circus_newsletter import bot_read
from circus_newsletter.discord import (INVALID_FILE, STATE_FILE, _delivery_lock,
                                      _events, _save, _state)
from circus_newsletter.secret_store import DISCORD_BOT_SECRET_NAME, read_secret
from circus_newsletter.settings import data_directory, load_settings


async def _reply(interaction: discord.Interaction, content: str, *, filename: str = "result.txt") -> None:
    if len(content) <= 1900:
        await interaction.followup.send(content, allowed_mentions=discord.AllowedMentions.none())
    else:
        raw = content.encode("utf-8")
        if len(raw) > interaction.filesize_limit:
            await interaction.followup.send("The result exceeds this channel's file limit.")
        else:
            await interaction.followup.send(file=discord.File(io.BytesIO(raw), filename=filename),
                                            allowed_mentions=discord.AllowedMentions.none())


async def _read(interaction: discord.Interaction, function, *args, filename: str = "result.txt") -> None:
    await interaction.response.defer(thinking=True)
    try:
        result = await asyncio.to_thread(function, *args)
        await _reply(interaction, result, filename=filename)
    except Exception:
        logging.exception("Read-only Discord command failed")
        await interaction.followup.send("The archive or configuration could not be read. Check the bot log.")


async def _issue(interaction: discord.Interaction, root: Path, week: str | None) -> None:
    await interaction.response.defer(thinking=True)
    try:
        schedule = await asyncio.to_thread(bot_read.load_schedule, root)
        selected = bot_read.issue_week(week, schedule, datetime.now(timezone.utc))
        label, path = await asyncio.to_thread(bot_read.issue_state, root, selected)
        if path is None:
            await _reply(interaction, f"{selected}: {label}. No generated issue file is available.")
            return
        filename, raw = await asyncio.to_thread(bot_read.issue_attachment, root, selected, path)
        if len(raw) > interaction.filesize_limit:
            fallback = path.with_name("issue.txt")
            if fallback.is_file():
                filename, raw = await asyncio.to_thread(bot_read.issue_attachment, root, selected, fallback)
            if len(raw) > interaction.filesize_limit:
                await _reply(interaction, f"{selected}: {label}. The file exceeds this channel's upload limit.")
                return
        await interaction.followup.send(f"{selected}: {label}.",
                                        file=discord.File(io.BytesIO(raw), filename=filename),
                                        allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        logging.exception("Issue retrieval failed")
        await interaction.followup.send("The issue could not be read. Check the bot log.")


class SleeplessBot(discord.Client):
    def __init__(self, root: Path):
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents)
        self.root = root
        self.config = load_settings(root)["discord_bot"]
        self.guild = discord.Object(id=int(self.config["guild_id"]))
        self.tree = app_commands.CommandTree(self)
        self._register_commands()

    def _register_commands(self) -> None:
        group = app_commands.Group(name="sleepless", description="Read the newsletter archive and schedule")
        submissions = app_commands.Group(name="submissions", description="Read archived submissions", parent=group)

        @group.command(name="status", description="Show newsletter status")
        async def status(interaction: discord.Interaction):
            await _read(interaction, bot_read.status_summary, self.root, datetime.now(timezone.utc))

        @group.command(name="schedule", description="Show upcoming newsletter events")
        async def schedule(interaction: discord.Interaction):
            await _read(interaction, bot_read.schedule_summary, self.root, datetime.now(timezone.utc))

        @submissions.command(name="list", description="List submissions for a newsletter week")
        @app_commands.describe(week="Issue week, for example 2026-W47 or 2026-47")
        async def list_submissions(interaction: discord.Interaction, week: str):
            await interaction.response.defer(thinking=True)
            try:
                schedule = await asyncio.to_thread(bot_read.load_schedule, self.root)
                selected = bot_read.issue_week(week, schedule, datetime.now(timezone.utc))
                result = await asyncio.to_thread(bot_read.submission_list, self.root, selected)
                await _reply(interaction, result, filename=f"{selected}-submissions.txt")
            except Exception:
                logging.exception("Submission listing failed")
                await interaction.followup.send("Submissions could not be read. Check the bot log.")

        @submissions.command(name="show", description="Show submission text for a week and contributor")
        @app_commands.describe(week="Issue week", contributor="Member ID or exact display name; omit for all")
        async def show_submissions(interaction: discord.Interaction, week: str,
                                   contributor: str | None = None):
            await interaction.response.defer(thinking=True)
            try:
                schedule = await asyncio.to_thread(bot_read.load_schedule, self.root)
                selected = bot_read.issue_week(week, schedule, datetime.now(timezone.utc))
                result = await asyncio.to_thread(bot_read.submission_contents, self.root, selected, contributor)
                await _reply(interaction, result, filename=f"{selected}-submission-text.txt")
            except Exception:
                logging.exception("Submission retrieval failed")
                await interaction.followup.send("Submission text could not be read. Check the bot log.")

        @group.command(name="issue", description="Get a generated issue or working preview")
        @app_commands.describe(week="Issue week; defaults to the current newsletter week")
        async def issue(interaction: discord.Interaction, week: str | None = None):
            await _issue(interaction, self.root, week)

        self.tree.add_command(group, guild=self.guild)

    async def setup_hook(self) -> None:
        await self.tree.sync(guild=self.guild)
        self.notification_loop = asyncio.create_task(self._notification_loop())

    async def on_ready(self) -> None:
        logging.info("Sleepless Nights connected as application %s", self.config["application_id"])

    async def _notification_loop(self) -> None:
        await self.wait_until_ready()
        channel_id = self.config["notification_channel_id"]
        if not channel_id:
            return
        while not self.is_closed():
            try:
                await self._dispatch_notifications(int(channel_id))
            except Exception:
                logging.exception("Bot notification dispatch failed; pending events will be retried")
            await asyncio.sleep(60)

    async def _dispatch_notifications(self, channel_id: int) -> None:
        settings = load_settings(self.root)
        webhook = self.root / "config/secrets/discord-webhook.dpapi"
        invalid = data_directory(self.root) / INVALID_FILE
        if settings["notifications"]["discord_enabled"] and webhook.is_file() and not invalid.exists():
            return  # Existing webhook owns automatic events when both are active.
        channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
        if getattr(getattr(channel, "guild", None), "id", None) != int(self.config["guild_id"]):
            raise ValueError("Notification channel is outside the configured server")
        with _delivery_lock(self.root) as acquired:
            if not acquired:
                return
            state_path = data_directory(self.root) / STATE_FILE
            events = _events(self.root)
            if not state_path.exists():
                _save(self.root, STATE_FILE, {key: {"status": "before-connection"} for key, _ in events})
                return
            delivered = _state(self.root)
            for key, content in events:
                if key in delivered:
                    continue
                message = await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
                delivered[key] = {"message_id": str(message.id),
                                  "at": datetime.now(timezone.utc).isoformat(), "transport": "bot"}
                _save(self.root, STATE_FILE, delivered)


def main(root: Path) -> None:
    root = root.resolve()
    config = load_settings(root)["discord_bot"]
    if not config["enabled"]:
        raise RuntimeError("Set discord_bot.enabled to true before starting the bot")
    token = read_secret(root, DISCORD_BOT_SECRET_NAME)
    from circus_newsletter.bot_installation import validate_bot_token
    validate_bot_token(token)
    bot = SleeplessBot(root)
    bot.run(token, log_handler=None)
