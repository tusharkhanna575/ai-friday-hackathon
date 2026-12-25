"""API key check and chat rate limit."""

import hmac
import threading
import time
from collections import deque

from fastapi import HTTPException, Request


def client_id(request: Request) -> str:
    # The header only identifies a client once require_api_key has checked it.
    if request.app.state.settings.api_keys:
        return f"key:{request.headers.get('x-api-key')}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def require_api_key(request: Request) -> None:
    """No-op when no keys are configured, which settings only allow outside production."""
    keys = request.app.state.settings.api_keys
    given = request.headers.get("x-api-key", "").encode()
    # A list, not a generator: compare every key, so timing doesn't reveal which one matched.
    # pylint: disable-next=use-a-generator
    if keys and not any([hmac.compare_digest(given, key.encode()) for key in keys]):
        raise HTTPException(status_code=401, detail="Missing or invalid API key")


class RateLimiter:
    """Sliding one-minute window, held in memory, so the limit applies per process."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        if not self.per_minute:
            return True
        now = time.monotonic()
        with self._lock:
            for key in [k for k, hits in self._hits.items() if hits[-1] <= now - 60]:
                del self._hits[key]
            hits = self._hits.setdefault(client, deque())
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True


def limit_chat(request: Request) -> None:
    if not request.app.state.chat_limiter.allow(client_id(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Try again in a minute.",
                            headers={"Retry-After": "60"})
