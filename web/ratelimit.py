"""A small per-IP rate limit for the public web forms (the API uses DRF throttling)."""

from django.conf import settings
from django.core.cache import cache

LIMITS = {
    "report": (10, 3600),  # 10 reports or confirmations per hour
    "track": (60, 3600),  # 60 tracking look-ups per hour
}


def client_ip(request):
    """The visitor's address. Behind NUM_PROXIES proxies (Caddy in production), each proxy adds the
    address it received from to X-Forwarded-For, so the visitor is that many entries from the end.
    Earlier entries are ignored: a visitor can write anything there."""
    proxies = getattr(settings, "NUM_PROXIES", 0)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if proxies and forwarded:
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if hops:
            return hops[-min(proxies, len(hops))]
    return request.META.get("REMOTE_ADDR", "unknown")


def allow(request, scope):
    """Count this request; return False once the limit for the hour is used up."""
    limit, period = LIMITS[scope]
    key = f"web-rl:{scope}:{client_ip(request)}"
    cache.add(key, 0, period)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, period)
        count = 1
    return count <= limit
