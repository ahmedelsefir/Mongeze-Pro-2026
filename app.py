"""Compatibility entry point for the single FastAPI and Telegram polling service."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "bot:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=False,
    )
