#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from campfire_bot import CampfireEmbedService, load_config_from_env


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Discord Community Campfire")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument(
        "--ensure-private-channel",
        action="store_true",
        help="Create or repair a channel visible only to the configured owner and bot",
    )
    args = parser.parse_args()

    load_dotenv(args.env_file, override=False)
    config = load_config_from_env()
    CampfireEmbedService(
        config, ensure_private_channel=args.ensure_private_channel
    ).run_service()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
