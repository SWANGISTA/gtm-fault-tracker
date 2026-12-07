"""A small per-IP rate limit for the public web forms (the API uses DRF throttling)."""

from django.core.cache import cache

LIMITS = {
    "report": (10, 3600),  # 10 reports or confirmations per hour
    "track": (60, 3600),  # 60 tracking look-ups per hour
}


def client_ip(request):
    # Behind a proxy in production, configure the proxy to set REMOTE_ADDR correctly.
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
