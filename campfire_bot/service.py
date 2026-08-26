from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import discord

from .config import CampfireConfig

JST = ZoneInfo("Asia/Tokyo")
PERIODS = ("morning", "day", "night")


def validate_animated_assets(config: CampfireConfig) -> None:
    missing = [
        config.asset_path(period=period, level=level).with_suffix(".gif")
        for period in PERIODS
        for level in range(1, 11)
        if not config.asset_path(period=period, level=level)
        .with_suffix(".gif")
        .is_file()
    ]
    if missing:
        preview = ", ".join(str(path) for path in missing[:3])
        remainder = f" (+{len(missing) - 3} more)" if len(missing) > 3 else ""
        raise FileNotFoundError(
            f"{len(missing)} animated campfire assets are missing: {preview}{remainder}"
        )


def jst_period(now: datetime) -> str:
    local = now.astimezone(JST)
    if 5 <= local.hour < 11:
        return "morning"
    if 11 <= local.hour < 18:
        return "day"
    return "night"


def decayed_activity_score(
    event_times: list[datetime], *, now: datetime, half_life_seconds: float
) -> float:
    score = 0.0
    for event_time in event_times:
        age_seconds = max((now - event_time).total_seconds(), 0.0)
        score += math.pow(0.5, age_seconds / half_life_seconds)
    return score


def fire_level(score: float) -> int:
    if score < 0.25:
        return 1
    if score < 1.25:
        return 2
    if score < 2.25:
        return 3
    if score < 3.50:
        return 4
    if score < 5.00:
        return 5
    if score < 7.00:
        return 6
    if score < 10.00:
        return 7
    if score < 14.00:
        return 8
    if score < 20.00:
        return 9
    return 10


def build_campfire_embed(
    *,
    period: str,
    level: int,
    hour_count: int = 0,
    today_count: int = 0,
    channel_count: int = 0,
    image_filename: str = "campfire.png",
) -> discord.Embed:
    del period, level, hour_count, today_count, channel_count
    embed = discord.Embed()
    embed.set_image(url=f"attachment://{image_filename}")
    return embed


def private_test_channel_overwrites(
    *, default_role: Any, owner_member: Any, bot_member: Any
) -> Mapping[Any, discord.PermissionOverwrite]:
    return {
        default_role: discord.PermissionOverwrite(view_channel=False),
        owner_member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        ),
        bot_member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            manage_messages=True,
            attach_files=True,
            embed_links=True,
        ),
    }


class CampfireEmbedService(discord.Client):
    def __init__(
        self, config: CampfireConfig, *, ensure_private_channel: bool = False
    ) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.message_content = False
        super().__init__(intents=intents)
        self.config = config
        self.ensure_private_channel = ensure_private_channel
        self._runtime_channel_id = config.channel_id
        self._event_times: list[datetime] = []
        self._event_channel_ids: list[int] = []
        self._panel_message_id: int | None = None
        self._last_render_key: tuple[str, int] | None = None
        self._debounce_generation = 0
        self._debounce_task: asyncio.Task[None] | None = None
        self._decay_task: asyncio.Task[None] | None = None
        self._update_lock = asyncio.Lock()
        self._load_state()

    async def close(self) -> None:
        for task in (self._debounce_task, self._decay_task):
            if task is not None:
                task.cancel()
        await super().close()

    async def on_ready(self) -> None:
        validate_animated_assets(self.config)
        guild = self.get_guild(self.config.guild_id)
        if guild is None:
            guild = await self.fetch_guild(self.config.guild_id)

        if self.ensure_private_channel:
            channel = await self.ensure_private_channel_exists(guild)
            self._runtime_channel_id = channel.id
            self._save_state()
        elif self._runtime_channel_id is None:
            raise RuntimeError(
                "CAMPFIRE_CHANNEL_ID is required unless --ensure-private-channel is used"
            )

        if not self._event_times:
            await self._seed_recent_history(guild)
        await self.update_panel()
        if self._decay_task is None or self._decay_task.done():
            self._decay_task = asyncio.create_task(
                self._decay_refresh_loop(), name="campfire-decay-refresh"
            )

    async def on_message(self, message: discord.Message) -> None:
        if not self._is_countable_message(message):
            return

        now = datetime.now(timezone.utc)
        self._event_times.append(now)
        self._event_channel_ids.append(message.channel.id)
        self._prune_events(now)
        self._save_state()
        self._schedule_debounced_update()

        if self._decay_task is None or self._decay_task.done():
            self._decay_task = asyncio.create_task(
                self._decay_refresh_loop(), name="campfire-decay-refresh"
            )

    def _is_countable_message(self, message: discord.Message) -> bool:
        if message.guild is None or message.guild.id != self.config.guild_id:
            return False
        if message.author.bot:
            return False
        return True

    def _schedule_debounced_update(self) -> None:
        self._debounce_generation += 1
        generation = self._debounce_generation
        if self._debounce_task is not None:
            self._debounce_task.cancel()
        self._debounce_task = asyncio.create_task(
            self._debounced_update(generation), name="campfire-message-debounce"
        )

    async def _debounced_update(self, generation: int) -> None:
        try:
            await asyncio.sleep(self.config.debounce_seconds)
            if generation == self._debounce_generation:
                await self.update_panel()
        except asyncio.CancelledError:
            raise

    async def _decay_refresh_loop(self) -> None:
        try:
            while not self.is_closed():
                await asyncio.sleep(self.config.decay_refresh_seconds)
                if self._debounce_task is not None and not self._debounce_task.done():
                    continue
                now = datetime.now(timezone.utc)
                event_count = len(self._event_times)
                self._prune_events(now)
                if len(self._event_times) != event_count:
                    self._save_state()
                await self.update_panel(now=now)
        except asyncio.CancelledError:
            raise

    async def update_panel(self, *, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        period = jst_period(now)
        score = decayed_activity_score(
            self._event_times,
            now=now,
            half_life_seconds=self.config.decay_half_life_seconds,
        )
        level = fire_level(score)
        render_key = (period, level)
        if render_key == self._last_render_key:
            return False

        asset_path = self.config.asset_path(period=period, level=level).with_suffix(
            ".gif"
        )
        if not asset_path.is_file():
            raise FileNotFoundError(
                f"animated campfire asset not found: {asset_path}; "
                "static PNG fallback is intentionally disabled"
            )

        async with self._update_lock:
            if render_key == self._last_render_key:
                return False
            channel = await self._resolve_channel()
            image_filename = f"campfire{asset_path.suffix.lower()}"
            embed = build_campfire_embed(
                period=period,
                level=level,
                image_filename=image_filename,
            )
            message = await self._fetch_panel_message(channel)
            attachment = discord.File(asset_path, filename=image_filename)
            try:
                if message is None:
                    message = await channel.send(
                        embed=embed,
                        file=attachment,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                else:
                    # Passing only the new File removes the prior attachment and uploads
                    # its replacement while preserving the panel message itself.
                    message = await message.edit(
                        embed=embed,
                        attachments=[attachment],
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
            finally:
                attachment.close()

            self._panel_message_id = message.id
            self._last_render_key = render_key
            self._save_state()
            return True

    async def _resolve_channel(self) -> discord.TextChannel:
        if self._runtime_channel_id is None:
            raise RuntimeError("campfire channel is not configured")
        channel = self.get_channel(self._runtime_channel_id)
        if channel is None:
            channel = await self.fetch_channel(self._runtime_channel_id)
        if not isinstance(channel, discord.TextChannel):
            raise RuntimeError(
                f"campfire channel {self._runtime_channel_id} is not a text channel"
            )
        return channel

    async def _fetch_panel_message(
        self, channel: discord.TextChannel
    ) -> discord.Message | None:
        if self._panel_message_id is None:
            return await self._discover_panel_message(channel)
        try:
            return await channel.fetch_message(self._panel_message_id)
        except discord.NotFound:
            self._panel_message_id = None
            self._last_render_key = None
            return None

    async def _discover_panel_message(
        self, channel: discord.TextChannel
    ) -> discord.Message | None:
        if self.user is None:
            return None
        try:
            async for message in channel.history(limit=50):
                if message.author.id != self.user.id or message.content:
                    continue
                image_urls = [
                    embed.image.url
                    for embed in message.embeds
                    if embed.image and embed.image.url
                ]
                if any("campfire" in url.lower() for url in image_urls):
                    self._panel_message_id = message.id
                    return message
        except (discord.Forbidden, discord.HTTPException):
            return None
        return None

    async def _seed_recent_history(self, guild: discord.Guild) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(
            hours=self.config.seed_history_hours
        )
        events: list[tuple[datetime, int]] = []
        bot_member = guild.me
        for channel in guild.text_channels:
            if bot_member is not None:
                permissions = channel.permissions_for(bot_member)
                if not permissions.view_channel or not permissions.read_message_history:
                    continue
            try:
                async for message in channel.history(
                    limit=None, after=cutoff, oldest_first=True
                ):
                    if not message.author.bot:
                        events.append((message.created_at, channel.id))
            except (discord.Forbidden, discord.HTTPException):
                continue

        events.sort(key=lambda item: item[0])
        self._event_times = [event for event, _ in events]
        self._event_channel_ids = [channel_id for _, channel_id in events]
        self._prune_events(datetime.now(timezone.utc))
        self._save_state()
        return len(events)

    async def ensure_private_channel_exists(
        self, guild: discord.Guild
    ) -> discord.TextChannel:
        if self.config.owner_user_id is None:
            raise RuntimeError(
                "CAMPFIRE_OWNER_USER_ID is required with --ensure-private-channel"
            )
        owner_member = guild.get_member(self.config.owner_user_id)
        if owner_member is None:
            owner_member = await guild.fetch_member(self.config.owner_user_id)
        bot_member = guild.me
        if bot_member is None and self.user is not None:
            bot_member = guild.get_member(self.user.id)
        if bot_member is None and self.user is not None:
            bot_member = await guild.fetch_member(self.user.id)
        if bot_member is None:
            raise RuntimeError("could not resolve the campfire bot member")

        overwrites = private_test_channel_overwrites(
            default_role=guild.default_role,
            owner_member=owner_member,
            bot_member=bot_member,
        )
        existing = discord.utils.get(
            guild.text_channels, name=self.config.private_channel_name
        )
        reason = "campfire embed private test channel"
        if existing is not None:
            await existing.edit(overwrites=overwrites, reason=reason)
            return existing
        return await guild.create_text_channel(
            self.config.private_channel_name,
            overwrites=overwrites,
            reason=reason,
        )

    def _prune_events(self, now: datetime) -> None:
        retention = max(
            timedelta(hours=6),
            timedelta(seconds=self.config.decay_half_life_seconds * math.log2(1000)),
        )
        cutoff = now - retention
        retained = [
            (event, channel_id)
            for event, channel_id in zip(
                self._event_times, self._event_channel_ids, strict=False
            )
            if event >= cutoff
        ]
        self._event_times = [event for event, _ in retained]
        self._event_channel_ids = [channel_id for _, channel_id in retained]

    def _load_state(self) -> None:
        try:
            raw = json.loads(self.config.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return
        self._panel_message_id = _optional_int(raw.get("panelMessageId"))
        stored_channel_id = _optional_int(raw.get("channelId"))
        if self._runtime_channel_id is None:
            self._runtime_channel_id = stored_channel_id
        event_times: list[datetime] = []
        event_channel_ids: list[int] = []
        raw_events = raw.get("events")
        if not isinstance(raw_events, list):
            raw_events = [
                {"at": value, "channelId": 0} for value in raw.get("eventTimes", [])
            ]
        for item in raw_events:
            if not isinstance(item, dict):
                continue
            try:
                parsed = datetime.fromisoformat(
                    str(item.get("at", "")).replace("Z", "+00:00")
                )
                channel_id = int(item.get("channelId", 0))
            except (TypeError, ValueError):
                continue
            if parsed.tzinfo is not None:
                event_times.append(parsed.astimezone(timezone.utc))
                event_channel_ids.append(channel_id)
        self._event_times = event_times
        self._event_channel_ids = event_channel_ids
        self._prune_events(datetime.now(timezone.utc))

    def _save_state(self) -> None:
        self.config.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 2,
            "channelId": self._runtime_channel_id,
            "panelMessageId": self._panel_message_id,
            "events": [
                {
                    "at": event.astimezone(timezone.utc)
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "channelId": channel_id,
                }
                for event, channel_id in zip(
                    self._event_times, self._event_channel_ids, strict=False
                )
            ],
        }
        temporary = self.config.state_path.with_suffix(
            self.config.state_path.suffix + ".tmp"
        )
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(self.config.state_path)

    def run_service(self) -> None:
        self.run(self.config.discord_token, log_handler=None)


def _optional_int(value: Any) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
