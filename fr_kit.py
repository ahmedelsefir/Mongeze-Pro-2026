"""Optional, failure-isolated FleetRegistry reporting."""

from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import threading
import urllib.request
from collections.abc import Callable
from typing import Any, TypeVar
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)
_RESULT = TypeVar("_RESULT")
_REGISTRY_ID = "FR-R8EF3FRB"


class FleetRegistry:
    """Minimal optional FleetRegistry client, configured only from the environment."""

    def __init__(self, key: str = "", url: str = "") -> None:
        self._key = key.strip()
        self._url = url.strip().rstrip("/")

    @classmethod
    def from_env(cls) -> FleetRegistry:
        return cls(
            key=os.getenv("FLEETREGISTRY_KEY", ""),
            url=os.getenv("FLEETREGISTRY_URL", ""),
        )

    @property
    def enabled(self) -> bool:
        if not self._key or not self._url:
            return False
        try:
            parsed = urlsplit(self._url)
            return (
                parsed.scheme == "https"
                and bool(parsed.hostname)
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
            )
        except ValueError:
            return False

    def _post(self, path: str, payload: dict[str, str]) -> None:
        if not self.enabled:
            return
        try:
            body = json.dumps(payload).encode("utf-8")
            request = urllib.request.Request(
                f"{self._url}/{path}",
                data=body,
                headers={
                    "Authorization": f"Bearer {self._key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2):
                pass
        except Exception:
            logger.debug("FleetRegistry reporting failed (%s)", path)

    def check_in(self, service: str = "Mongez") -> None:
        """Send a best-effort service check-in; telemetry failures never affect startup."""
        self._dispatch("check-ins", {"registry_id": _REGISTRY_ID, "service": service})

    def log_action(self, action: str, summary: str) -> None:
        """Report a successful action without including user-provided payloads."""
        self._dispatch("reports", {"registry_id": _REGISTRY_ID, "action": action, "summary": summary})

    def _dispatch(self, path: str, payload: dict[str, str]) -> None:
        if not self.enabled:
            return
        try:
            thread = threading.Thread(
                target=self._post,
                args=(path, payload),
                daemon=True,
            )
            thread.start()
        except Exception:
            logger.debug("FleetRegistry dispatch failed (%s)", path)

    def reports(
        self,
        action: str,
        *,
        summary: str,
        when: Callable[[Any], bool] | None = None,
    ) -> Callable[[Callable[..., _RESULT]], Callable[..., _RESULT]]:
        """Report after a successful call, optionally gated on its returned value."""
        def decorate(function: Callable[..., _RESULT]) -> Callable[..., _RESULT]:
            if inspect.iscoroutinefunction(function):
                @functools.wraps(function)
                async def async_wrapped(*args: Any, **kwargs: Any) -> Any:
                    result = await function(*args, **kwargs)
                    try:
                        if when is None or when(result):
                            self.log_action(action, summary)
                    except Exception:
                        logger.debug("FleetRegistry report wrapper failed (%s)", action)
                    return result

                return async_wrapped  # type: ignore[return-value]

            @functools.wraps(function)
            def wrapped(*args: Any, **kwargs: Any) -> _RESULT:
                result = function(*args, **kwargs)
                try:
                    if when is None or when(result):
                        self.log_action(action, summary)
                except Exception:
                    logger.debug("FleetRegistry report wrapper failed (%s)", action)
                return result

            return wrapped

        return decorate


fr = FleetRegistry.from_env()
