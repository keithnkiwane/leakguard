"""Best-effort per-IP rate limiting for the live API (stdlib only).

Fixed window counters kept in the memory of ONE serverless instance. Vercel may run several instances and recycles
them, so the real limit can be higher than configured: this is a guard against runaway loops, not a hard quota.
A Vercel Firewall rate-limit rule (shared across instances) is the stronger option if the plan allows it."""
import hashlib
import hmac
import os
import threading
import time

WINDOW = 60            # seconds
LIMIT_PUBLIC = 60      # requests per window per IP
LIMIT_KEYED = 600      # requests per window per valid API key
KEY_ENV = "LEAKGUARD_LIVE_API_KEY"

_lock = threading.Lock()
_counts: dict = {}


def reset():
    with _lock:
        _counts.clear()


def client_ip(headers: dict) -> str:
    for h in ("x-real-ip", "x-forwarded-for"):
        v = headers.get(h)
        if v:
            return v.split(",")[0].strip()
    return "unknown"


def keyed(headers: dict) -> bool:
    expected = os.environ.get(KEY_ENV, "")
    given = headers.get("x-api-key", "")
    return bool(expected) and bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def check(headers: dict, now=None):
    """Return (allowed, limit, remaining, retry_after_seconds, keyed)."""
    now = time.time() if now is None else now
    is_keyed = keyed(headers)
    limit = LIMIT_KEYED if is_keyed else LIMIT_PUBLIC
    ident = "key:" + hashlib.sha256(headers.get("x-api-key", "").encode()).hexdigest()[:16] if is_keyed else "ip:" + client_ip(headers)
    window_start = int(now // WINDOW) * WINDOW
    with _lock:
        if len(_counts) > 10_000:                     # bound memory: drop counters from old windows
            for k in [k for k, (w, _) in _counts.items() if w != window_start]:
                del _counts[k]
        w, n = _counts.get(ident, (window_start, 0))
        if w != window_start:
            w, n = window_start, 0
        n += 1
        _counts[ident] = (w, n)
    retry = max(1, int(window_start + WINDOW - now))
    return n <= limit, limit, max(0, limit - n), retry, is_keyed
