"""
A small per-IP rate limiter for the public website, so nobody can flood the
service with fake reports or scrape the scam register.

Counts live in Django's cache. In production the cache is file-based, so the
limit holds across all gunicorn workers.
"""
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render


def client_ip(request):
    # Nginx sets X-Real-IP; only trust it when we know we're behind Nginx.
    if settings.CCSP.get("TRUST_PROXY"):
        ip = request.headers.get("X-Real-IP")
        if ip:
            return ip.strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def hit(request, bucket, limit, window_seconds):
    """Record one use. Returns False when the limit is exceeded."""
    key = f"rl:{bucket}:{client_ip(request)}"
    added = cache.add(key, 1, window_seconds)
    if added:
        return True
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, window_seconds)
        return True
    return count <= limit


def rate_limited(bucket, limit, window_seconds=3600, methods=("POST",)):
    """Decorator: limit how often one IP can use a view."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method in methods or (methods == "ALL"):
                if not hit(request, bucket, limit, window_seconds):
                    ctx = {"service": settings.CCSP["SERVICE_NAME"], "ussd_code": settings.CCSP["USSD_CODE"]}
                    return render(request, "public/too_many.html", ctx, status=429)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
