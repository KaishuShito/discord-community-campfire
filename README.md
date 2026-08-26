# Discord Community Campfire

![Morning, day, and night campfires at quiet and lively activity levels](docs/campfire-states.png)

<p align="center"><sub>Morning / Day / Night · quiet activity above, lively activity below</sub></p>

Discordサーバーの会話量を、静かに燃える共有の焚き火として表示するBotです。
数字、ランキング、メンションは出しません。会話が増えると火が育ち、静かに
なると15分の半減期でゆっくり小さくなります。

Community Campfire turns recent Discord conversation activity into a calm,
shared campfire. It shows no scores, rankings, names, or message content.

## Features

- 10 fire levels driven by exponentially decaying activity
- Morning, day, and night artwork (Asia/Tokyo by default)
- One stable Discord message edited in place
- Image-only embed with no dashboard UI
- 15-second burst debounce and 60-second decay refresh
- Optional private-channel creation for an owner and the bot
- 30 pre-rendered PNG states and 30 seamless 8-second / 96-frame GIF states
- Reproducible Blender renderer using bundled Kenney CC0 models

## Privacy

The runtime state stores only:

- UTC message timestamps
- Discord channel IDs
- The panel channel and message IDs

It does **not** enable the Message Content intent and does not store message
text, author IDs, display names, attachments, reactions, or rankings.

## Quick start

Requirements: Python 3.11+ and a Discord bot token.

```bash
git clone https://github.com/KaishuShito/discord-community-campfire.git
cd discord-community-campfire
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e .
cp .env.example .env
```

Fill in these values in `.env`:

```dotenv
CAMPFIRE_DISCORD_TOKEN=your_bot_token
CAMPFIRE_GUILD_ID=your_server_id
CAMPFIRE_CHANNEL_ID=the_channel_for_the_panel
```

Run the bot:

```bash
python scripts/run_bot.py
```

The bot needs **View Channel**, **Send Messages**, **Embed Links**, **Attach
Files**, and **Read Message History** in the panel channel. It can only count
activity in channels it can view.

### Create a private panel channel

Set `CAMPFIRE_OWNER_USER_ID` and optionally
`CAMPFIRE_PRIVATE_CHANNEL_NAME`, leave `CAMPFIRE_CHANNEL_ID` empty, then run:

```bash
python scripts/run_bot.py --ensure-private-channel
```

This mode also requires **Manage Channels**. Discord server administrators can
always view private channels regardless of channel overwrites.

## How fire levels work

![The campfire cycling through quiet and lively states across the day](docs/campfire-states.gif)

Each human message adds `1.0` to the activity score. Every event fades with an
exponential half-life:

```text
weight = 0.5 ^ (age_seconds / half_life_seconds)
```

The combined score maps to ten visual levels. One fresh message produces only
level 2; larger flames require sustained conversation. Bot messages are
ignored. A burst is debounced so the panel is uploaded at most once after the
configured quiet interval. The same Discord message is retained across
updates, and the time-of-day state is rechecked even when there are no events.

Configuration:

| Variable | Default | Purpose |
| --- | --- | --- |
| `CAMPFIRE_DEBOUNCE_SECONDS` | `15` | Wait after a message burst |
| `CAMPFIRE_DECAY_HALF_LIFE_SECONDS` | `900` | Activity half-life |
| `CAMPFIRE_DECAY_REFRESH_SECONDS` | `60` | Recheck passive decay |
| `CAMPFIRE_SEED_HISTORY_HOURS` | `6` | Cold-start history window |
| `CAMPFIRE_ASSET_DIR` | `assets/campfire` | Rendered asset directory |
| `CAMPFIRE_STATE_PATH` | `data/state.json` | Anonymous runtime state |

## Render the artwork

Running the bot does not require Blender. To regenerate or customize the
artwork, install Blender 5.2+ and ffmpeg.

Render all 30 static states:

```bash
python scripts/render_campfire.py --all
```

Render an 8-second, 96-frame looping GIF for one state:

```bash
python scripts/render_campfire.py \
  --period night \
  --fire-level 8 \
  --gif assets/campfire/campfire-night-fire-8.gif
```

The bot requires a matching GIF for every period and level and validates all
30 files at startup. This prevents an incomplete deployment from silently
falling back to a static image. Night scenes include softly twinkling stars;
all animated motion uses a shared periodic timeline for a seamless loop. The
scene uses selected Kenney Nature Kit models; see
[THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md).

## Cloudflare Container

The included Worker keeps one Cloudflare Container running for the Discord
Gateway connection. A five-minute Cron trigger checks health; fire decay is
still recalculated inside the bot every 60 seconds. The `900` second value is
the activity half-life, not an update interval.

Authenticate Wrangler with the intended Cloudflare account, store the bot
token as a secret, and deploy:

```bash
npm install
cp wrangler.example.jsonc wrangler.jsonc
npx wrangler secret put CAMPFIRE_DISCORD_TOKEN
npx wrangler deploy
```

Set your guild and panel channel IDs in the local `wrangler.jsonc` before
deploying. That file is ignored so deployment-specific IDs stay out of forks.

The container rebuilds its anonymous activity window from readable Discord
channel history after a cold start. Its local state disk is therefore treated
as a cache rather than permanent storage.

## Development

```bash
pip install -e '.[dev]'
pytest -q
mypy campfire_bot
python scripts/render_campfire.py --dry-run --all
```

## License

Code is released under the [MIT License](LICENSE). Bundled Kenney models are
CC0 1.0; see [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md).
