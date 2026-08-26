from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TOKEN_ENV = "CAMPFIRE_DISCORD_TOKEN"


@dataclass(frozen=True)
class CampfireConfig:
    discord_token: str
    guild_id: int
    channel_id: int | None = None
    owner_user_id: int | None = None
    private_channel_name: str = "community-campfire"
    debounce_seconds: float = 15.0
    decay_half_life_seconds: float = 900.0
    decay_refresh_seconds: float = 60.0
    seed_history_hours: float = 6.0
    asset_dir: Path = PROJECT_ROOT / "assets" / "campfire"
    asset_pattern: str = "campfire-{period}-fire-{level}.png"
    state_path: Path = PROJECT_ROOT / "data" / "state.json"

    def asset_path(self, *, period: str, level: int) -> Path:
        return self.asset_dir / self.asset_pattern.format(period=period, level=level)


def _snowflake(raw: str | None, field_name: str, *, required: bool) -> int | None:
    value = (raw or "").strip()
    if not value:
        if required:
            raise ValueError(f"{field_name} is required")
        return None
    if not value.isdigit():
        raise ValueError(f"{field_name} must be an integer")
    return int(value)


def _positive_float(raw: str | None, default: float, field_name: str) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a number") from exc
    if value <= 0:
        raise ValueError(f"{field_name} must be positive")
    return value


def load_config_from_env() -> CampfireConfig:
    token = os.getenv(TOKEN_ENV, "").strip()
    if not token:
        raise ValueError(f"Discord token is not configured in {TOKEN_ENV}")

    guild_id = _snowflake(
        os.getenv("CAMPFIRE_GUILD_ID"), "CAMPFIRE_GUILD_ID", required=True
    )
    assert guild_id is not None
    return CampfireConfig(
        discord_token=token,
        guild_id=guild_id,
        channel_id=_snowflake(
            os.getenv("CAMPFIRE_CHANNEL_ID"), "CAMPFIRE_CHANNEL_ID", required=False
        ),
        owner_user_id=_snowflake(
            os.getenv("CAMPFIRE_OWNER_USER_ID"),
            "CAMPFIRE_OWNER_USER_ID",
            required=False,
        ),
        private_channel_name=os.getenv(
            "CAMPFIRE_PRIVATE_CHANNEL_NAME", "community-campfire"
        ).strip()
        or "community-campfire",
        debounce_seconds=_positive_float(
            os.getenv("CAMPFIRE_DEBOUNCE_SECONDS"), 15.0, "CAMPFIRE_DEBOUNCE_SECONDS"
        ),
        decay_half_life_seconds=_positive_float(
            os.getenv("CAMPFIRE_DECAY_HALF_LIFE_SECONDS"),
            900.0,
            "CAMPFIRE_DECAY_HALF_LIFE_SECONDS",
        ),
        decay_refresh_seconds=_positive_float(
            os.getenv("CAMPFIRE_DECAY_REFRESH_SECONDS"),
            60.0,
            "CAMPFIRE_DECAY_REFRESH_SECONDS",
        ),
        seed_history_hours=_positive_float(
            os.getenv("CAMPFIRE_SEED_HISTORY_HOURS"),
            6.0,
            "CAMPFIRE_SEED_HISTORY_HOURS",
        ),
        asset_dir=Path(
            os.getenv("CAMPFIRE_ASSET_DIR", str(PROJECT_ROOT / "assets" / "campfire"))
        ).expanduser(),
        asset_pattern=os.getenv(
            "CAMPFIRE_ASSET_PATTERN", "campfire-{period}-fire-{level}.png"
        ).strip()
        or "campfire-{period}-fire-{level}.png",
        state_path=Path(
            os.getenv("CAMPFIRE_STATE_PATH", str(PROJECT_ROOT / "data" / "state.json"))
        ).expanduser(),
    )


CampfireEmbedConfig = CampfireConfig
