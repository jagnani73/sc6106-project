"""A small rate limiter kept in process memory. Each worker process counts separately, so the real limit
is the configured one times the number of workers."""

import ipaddress
import threading
import time


def client_key(address: str | None) -> str:
    """The rate-limit key of a client address. An IPv6 client usually holds a whole /64 and could rotate
    addresses inside it, so IPv6 is counted per /64. IPv4 is counted per address."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return f"ip:{address}"
    if ip.version == 6:
        return f"ip:{ipaddress.ip_network((ip, 64), strict=False)}"
    return f"ip:{ip}"


class RateLimiter:
    """Fixed windows per key: a window starts at the key's first hit and lasts `window` seconds."""

    def __init__(self, window: float):
        self.window = window
        self._hits: dict[str, tuple[float, int]] = {}  # key -> (window start, hits in the window)
        self._lock = threading.Lock()
        self._swept = time.monotonic()

    def hit(self, limits: dict[str, int]) -> float:
        """Counts one hit for every key if each key is below its limit. Returns 0 when the hit is allowed.
        Otherwise counts nothing and returns the seconds until the blocking window ends."""
        now = time.monotonic()
        with self._lock:
            if now - self._swept >= self.window:  # forget ended windows, so memory stays bounded
                self._hits = {k: v for k, v in self._hits.items() if now - v[0] < self.window}
                self._swept = now
            windows, wait = {}, 0.0
            for key, limit in limits.items():
                start, count = self._hits.get(key, (now, 0))
                if now - start >= self.window:
                    start, count = now, 0
                if count >= limit:
                    wait = max(wait, self.window - (now - start))
                windows[key] = (start, count)
            if wait:
                return wait
            for key, (start, count) in windows.items():
                self._hits[key] = (start, count + 1)
            return 0.0
