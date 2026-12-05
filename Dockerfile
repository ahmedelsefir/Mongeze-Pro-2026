# Lightweight Python image; Telegram polling is managed by FastAPI's lifespan.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Run the application as an unprivileged user while keeping its working
# directory writable for the app's local data files.
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --no-create-home app \
    && chown app:app /app

# Install dependencies separately to preserve the Docker build cache.
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY --chown=app:app . .
USER app

EXPOSE 8000

CMD ["python", "bot.py"]
