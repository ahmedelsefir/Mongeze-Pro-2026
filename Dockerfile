# Slim Python image; Telegram polling is managed by FastAPI's lifespan.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt

COPY . .

EXPOSE 7860

CMD ["sh", "-c", "uvicorn bot:app --host 0.0.0.0 --port ${PORT:-7860}"]
