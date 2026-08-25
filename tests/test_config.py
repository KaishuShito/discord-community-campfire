from __future__ import annotations

from pathlib import Path

import pytest

from campfire_bot.config import TOKEN_ENV, load_config_from_env


def test_config_requires_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.setenv("CAMPFIRE_GUILD_ID", "123456789012345678")
    with pytest.raises(ValueError, match=TOKEN_ENV):
        load_config_from_env()


def test_config_loads_public_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, "test-token")
    monkeypatch.setenv("CAMPFIRE_GUILD_ID", "123456789012345678")
    monkeypatch.setenv("CAMPFIRE_CHANNEL_ID", "223456789012345678")
    monkeypatch.setenv("CAMPFIRE_OWNER_USER_ID", "323456789012345678")
    monkeypatch.setenv("CAMPFIRE_ASSET_DIR", "/tmp/campfire-assets")

    config = load_config_from_env()

    assert config.discord_token == "test-token"
    assert config.guild_id == 123456789012345678
    assert config.channel_id == 223456789012345678
    assert config.owner_user_id == 323456789012345678
    assert config.asset_dir == Path("/tmp/campfire-assets")


def test_config_requires_guild(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, "test-token")
    monkeypatch.delenv("CAMPFIRE_GUILD_ID", raising=False)
    with pytest.raises(ValueError, match="CAMPFIRE_GUILD_ID"):
        load_config_from_env()
