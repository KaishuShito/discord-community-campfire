from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import discord
import pytest

from campfire_bot.config import CampfireConfig
from campfire_bot.service import (
    CampfireEmbedService,
    build_campfire_embed,
    decayed_activity_score,
    fire_level,
    jst_period,
    private_test_channel_overwrites,
    validate_animated_assets,
)


def _config(tmp_path: Path, **overrides: Any) -> CampfireConfig:
    values: dict[str, Any] = {
        "discord_token": "test-token",
        "guild_id": 123456789012345678,
        "channel_id": 111111111111111111,
        "asset_dir": tmp_path / "assets",
        "state_path": tmp_path / "state.json",
        "debounce_seconds": 0.01,
        "decay_half_life_seconds": 600,
        "decay_refresh_seconds": 3600,
    }
    values.update(overrides)
    return CampfireConfig(**values)


def test_jst_period_boundaries() -> None:
    assert jst_period(datetime(2026, 8, 24, 20, tzinfo=timezone.utc)) == "morning"
    assert jst_period(datetime(2026, 8, 25, 2, tzinfo=timezone.utc)) == "day"
    assert jst_period(datetime(2026, 8, 25, 9, tzinfo=timezone.utc)) == "night"


def test_exponential_decay_and_fire_levels() -> None:
    now = datetime(2026, 8, 25, tzinfo=timezone.utc)
    events = [now, now - timedelta(minutes=10)]

    score = decayed_activity_score(events, now=now, half_life_seconds=600)

    assert score == pytest.approx(1.5)
    assert fire_level(0.1) == 1
    assert fire_level(1.0) == 2
    assert fire_level(score) == 3
    assert fire_level(3.0) == 4
    assert fire_level(4.0) == 5
    assert fire_level(6.0) == 6
    assert fire_level(8.0) == 7
    assert fire_level(12.0) == 8
    assert fire_level(16.0) == 9
    assert fire_level(20.0) == 10


def test_animated_asset_inventory_requires_all_30_states(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.asset_dir.mkdir(parents=True)
    for period in ("morning", "day", "night"):
        for level in range(1, 11):
            config.asset_path(period=period, level=level).with_suffix(".gif").touch()

    validate_animated_assets(config)
    config.asset_path(period="night", level=10).with_suffix(".gif").unlink()

    with pytest.raises(FileNotFoundError, match="1 animated campfire assets"):
        validate_animated_assets(config)


def test_embed_contains_no_personal_names_or_ranking() -> None:
    payload = build_campfire_embed(
        period="night", level=4, hour_count=3, today_count=54, channel_count=7
    ).to_dict()
    text = json.dumps(payload, ensure_ascii=False)

    assert payload["image"]["url"] == "attachment://campfire.png"
    assert "ランキング" not in text
    assert "ユーザー" not in text
    assert "@" not in text
    assert set(payload) == {"image", "type", "flags"}


def test_private_overwrites_hide_default_and_allow_kai_and_bot() -> None:
    default_role = object()
    kai_member = object()
    bot_member = object()

    overwrites = private_test_channel_overwrites(
        default_role=default_role,
        owner_member=kai_member,
        bot_member=bot_member,
    )

    assert overwrites[default_role].view_channel is False
    assert overwrites[kai_member].view_channel is True
    assert overwrites[kai_member].send_messages is True
    assert overwrites[kai_member].read_message_history is True
    assert overwrites[bot_member].view_channel is True
    assert overwrites[bot_member].send_messages is True
    assert overwrites[bot_member].manage_messages is True
    assert overwrites[bot_member].attach_files is True
    assert overwrites[bot_member].embed_links is True


def test_countable_messages_are_aggregate_only(tmp_path: Path) -> None:
    service = CampfireEmbedService(_config(tmp_path))
    guild = SimpleNamespace(id=service.config.guild_id)
    channel = SimpleNamespace(id=999999999999999999)
    human = SimpleNamespace(bot=False)

    eligible = SimpleNamespace(
        guild=guild,
        channel=channel,
        author=human,
        content="hello",
        attachments=[],
        stickers=[],
    )
    bot_message = SimpleNamespace(
        guild=guild,
        channel=channel,
        author=SimpleNamespace(bot=True),
        content="hello",
        attachments=[],
        stickers=[],
    )

    assert service._is_countable_message(eligible)  # noqa: SLF001
    assert not service._is_countable_message(bot_message)  # noqa: SLF001


def test_message_burst_is_debounced_to_one_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = CampfireEmbedService(_config(tmp_path, debounce_seconds=0.02))
    message = SimpleNamespace(
        guild=SimpleNamespace(id=service.config.guild_id),
        channel=SimpleNamespace(id=service.config.channel_id),
        author=SimpleNamespace(bot=False),
        content="conversation",
        attachments=[],
        stickers=[],
    )
    updates: list[bool] = []

    async def fake_update_panel(*, now: datetime | None = None) -> bool:
        updates.append(True)
        return True

    monkeypatch.setattr(service, "update_panel", fake_update_panel)

    async def exercise() -> None:
        await service.on_message(message)  # type: ignore[arg-type]
        await asyncio.sleep(0.01)
        await service.on_message(message)  # type: ignore[arg-type]
        await asyncio.sleep(0.03)
        for task in (service._debounce_task, service._decay_task):  # noqa: SLF001
            if task is not None:
                task.cancel()

    asyncio.run(exercise())

    assert updates == [True]
    stored = config_text = service.config.state_path.read_text(encoding="utf-8")
    assert "author" not in stored.lower()
    assert "user" not in config_text.lower()


def test_panel_edit_replaces_attachment_on_same_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    asset = config.asset_path(period="morning", level=4).with_suffix(".gif")
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"fake-gif")
    service = CampfireEmbedService(config)
    now = datetime(2026, 8, 24, 21, tzinfo=timezone.utc)  # 06:00 JST
    service._event_times = [now, now, now]  # noqa: SLF001
    service._event_channel_ids = [10, 10, 11]  # noqa: SLF001
    service._panel_message_id = 222222222222222222  # noqa: SLF001
    captured: dict[str, Any] = {}

    class FakeMessage:
        id = 222222222222222222

        async def edit(self, **kwargs: Any) -> "FakeMessage":
            captured.update(kwargs)
            captured["filenames"] = [item.filename for item in kwargs["attachments"]]
            return self

    async def fake_resolve_channel() -> Any:
        return object()

    async def fake_fetch_panel_message(_channel: Any) -> FakeMessage:
        return FakeMessage()

    monkeypatch.setattr(service, "_resolve_channel", fake_resolve_channel)
    monkeypatch.setattr(service, "_fetch_panel_message", fake_fetch_panel_message)

    changed = asyncio.run(service.update_panel(now=now))

    assert changed
    assert captured["filenames"] == ["campfire.gif"]
    assert len(captured["attachments"]) == 1
    assert captured["embed"].image.url == "attachment://campfire.gif"
    assert service._panel_message_id == FakeMessage.id  # noqa: SLF001
    state = json.loads(config.state_path.read_text(encoding="utf-8"))
    assert set(state) == {"version", "channelId", "panelMessageId", "events"}
    assert "user" not in config.state_path.read_text(encoding="utf-8").lower()


def test_panel_update_rejects_static_only_asset(tmp_path: Path) -> None:
    config = _config(tmp_path)
    static_asset = config.asset_path(period="morning", level=1)
    static_asset.parent.mkdir(parents=True)
    static_asset.write_bytes(b"fake-png")
    service = CampfireEmbedService(config)
    now = datetime(2026, 8, 24, 21, tzinfo=timezone.utc)  # 06:00 JST

    with pytest.raises(
        FileNotFoundError, match="static PNG fallback is intentionally disabled"
    ):
        asyncio.run(service.update_panel(now=now))


def test_ensure_private_channel_reuses_name_and_repairs_permissions(
    tmp_path: Path,
) -> None:
    service = CampfireEmbedService(
        _config(
            tmp_path,
            owner_user_id=333333333333333333,
            private_channel_name="campfire-private",
        ),
        ensure_private_channel=True,
    )
    edit_calls: list[dict[str, Any]] = []

    class HashableMember:
        def __init__(self, member_id: int) -> None:
            self.id = member_id

    class ExistingChannel:
        id = 333333333333333333
        name = "campfire-private"

        async def edit(self, **kwargs: Any) -> None:
            edit_calls.append(kwargs)

    kai = HashableMember(service.config.owner_user_id or 0)
    bot = HashableMember(999999999999999999)
    default_role = object()
    channel = ExistingChannel()

    class FakeGuild:
        def get_member(self, member_id: int) -> Any:
            return kai if member_id == kai.id else None

        async def fetch_member(self, _member_id: int) -> Any:
            raise AssertionError("member is already cached")

        async def create_text_channel(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("name collision must be reused")

    guild = FakeGuild()
    guild.text_channels = [channel]
    guild.default_role = default_role
    guild.me = bot
    result = asyncio.run(service.ensure_private_channel_exists(guild))  # type: ignore[arg-type]

    assert result is channel
    assert len(edit_calls) == 1
    overwrites = edit_calls[0]["overwrites"]
    assert overwrites[default_role].view_channel is False
    assert overwrites[kai].read_message_history is True
    assert overwrites[bot].manage_messages is True


def test_ensure_private_channel_creates_when_missing(tmp_path: Path) -> None:
    service = CampfireEmbedService(
        _config(
            tmp_path,
            owner_user_id=333333333333333333,
            private_channel_name="campfire-private",
        ),
        ensure_private_channel=True,
    )
    create_calls: list[tuple[str, dict[str, Any]]] = []

    class HashableMember:
        def __init__(self, member_id: int) -> None:
            self.id = member_id

    kai = HashableMember(service.config.owner_user_id or 0)
    bot = HashableMember(999999999999999999)
    created = SimpleNamespace(id=444444444444444444)

    class FakeGuild:
        text_channels: list[Any] = []
        default_role = object()
        me = bot

        def get_member(self, member_id: int) -> Any:
            return kai if member_id == kai.id else None

        async def fetch_member(self, _member_id: int) -> Any:
            raise AssertionError("member is already cached")

        async def create_text_channel(self, name: str, **kwargs: Any) -> Any:
            create_calls.append((name, kwargs))
            return created

    result = asyncio.run(service.ensure_private_channel_exists(FakeGuild()))  # type: ignore[arg-type]

    assert result is created
    assert create_calls[0][0] == "campfire-private"
    assert create_calls[0][1]["overwrites"][bot].manage_messages is True
