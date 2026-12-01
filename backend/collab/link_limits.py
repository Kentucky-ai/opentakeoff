"""Per-address rate limit for the signed-out, one-click email links (mention and job-alert unsubscribe pages)."""
import threading
import time

WINDOW, LIMIT = 60, 60            # requests per client address per minute
_lock = threading.Lock()
_hits: dict[str, list[float]] = {}


def limited(ip: str) -> bool:
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get(ip, []) if now - t < WINDOW]
        recent.append(now)
        _hits[ip] = recent
        if len(_hits) > 20_000:
            for k in [k for k, v in _hits.items() if now - v[-1] >= WINDOW]:
                _hits.pop(k, None)
        return len(recent) > LIMIT
