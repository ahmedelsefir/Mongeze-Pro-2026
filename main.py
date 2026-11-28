"""Compatibility entry point: run the FastAPI + Telegram Mongez service."""

import os

import uvicorn


if __name__ == "__main__":
    uvicorn.run(
        "bot:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=False,
    )
