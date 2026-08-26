FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    CAMPFIRE_ASSET_DIR=/app/assets/campfire \
    CAMPFIRE_STATE_PATH=/tmp/community-campfire/state.json

WORKDIR /app

COPY pyproject.toml LICENSE README.md ./
COPY campfire_bot ./campfire_bot
COPY scripts/run_container.py ./scripts/run_container.py
COPY assets ./assets

RUN python -m pip install --no-cache-dir .

EXPOSE 8080
CMD ["python", "scripts/run_container.py"]
