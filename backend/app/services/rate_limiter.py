"""
Flask-compatible thread-safe rate limiter for AquaFoods authentication endpoints.
Provides configurable sliding-window request throttling, HTTP 429 responses,
and Retry-After headers without external daemon dependencies.

Architecture & Security Notes:
- Rate Limiting Storage: Process-local in-memory sliding window using Python's threading.Lock.
- Worker Scope: Storage is local to the running process and resets on application restart.
  In multi-worker environments (e.g. Gunicorn/uWSGI with multiple worker processes), each
  worker enforces its own independent sliding window. For strict distributed rate limiting
  across horizontal clusters or multiple worker processes, a shared external store
  (e.g., Redis or database-backed token bucket) is recommended in future infrastructure phases.
- Reverse Proxy Security: By default, proxy headers (X-Forwarded-For, X-Real-IP) are NOT trusted
  (TRUST_PROXY_HEADERS=false) to prevent direct clients from bypassing rate limits by spoofing
  arbitrary IP addresses. When deployed behind a trusted reverse proxy (Nginx, ALB, Cloudflare),
  set TRUST_PROXY_HEADERS=true so the verified client IP is extracted.
"""

import functools
import logging
import os
import time
from threading import Lock
from typing import Callable, Dict, List, Optional, Tuple
from flask import jsonify, request

logger = logging.getLogger("aquafoods.services.rate_limiter")

# In-memory storage for sliding-window timestamps: {key: [timestamps]}
_rate_limits_lock = Lock()
_request_records: Dict[str, List[float]] = {}


def is_trusted_proxy_enabled() -> bool:
    """
    Check if reverse proxy headers (e.g. X-Forwarded-For, X-Real-IP) should be trusted.
    Default is False to prevent direct client IP spoofing.
    Enable only when AquaFoods runs behind a verified reverse proxy (e.g., Nginx, ALB).
    """
    return os.getenv("TRUST_PROXY_HEADERS", "false").lower() in {"true", "1", "yes", "on"}


def parse_rate_limit(limit_str: Optional[str], default_count: int = 5, default_period: int = 60) -> Tuple[int, int]:
    """
    Parse rate limit strings such as '5/minute', '10/minute', '100/hour', '3/60s', or '5'.
    Returns (max_requests, window_seconds).
    """
    if not limit_str or not limit_str.strip():
        return default_count, default_period

    cleaned = limit_str.strip().lower()

    if "/" in cleaned:
        count_part, period_part = cleaned.split("/", 1)
        try:
            count = int(count_part.strip())
        except ValueError:
            count = default_count

        period_part = period_part.strip()
        if period_part in {"minute", "m", "min"}:
            period = 60
        elif period_part in {"hour", "h", "hr"}:
            period = 3600
        elif period_part in {"second", "s", "sec"}:
            period = 1
        elif period_part.endswith("s"):
            try:
                period = int(period_part[:-1])
            except ValueError:
                period = default_period
        else:
            try:
                period = int(period_part)
            except ValueError:
                period = default_period
        return max(1, count), max(1, period)

    try:
        count = int(cleaned)
        return max(1, count), default_period
    except ValueError:
        return default_count, default_period


def get_client_ip() -> str:
    """
    Extract authoritative client IP address.
    If TRUST_PROXY_HEADERS is False (default for security), uses request.remote_addr directly,
    preventing direct clients from spoofing client IP via forged X-Forwarded-For headers.
    If TRUST_PROXY_HEADERS is True, trusts X-Real-IP or the first IP in X-Forwarded-For.
    """
    if is_trusted_proxy_enabled():
        real_ip = request.headers.get("X-Real-IP")
        if real_ip and real_ip.strip():
            return real_ip.strip()
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for and forwarded_for.strip():
            return forwarded_for.split(",")[0].strip()

    return request.remote_addr or "127.0.0.1"


def is_rate_limited(key: str, max_requests: int, window_seconds: int) -> Tuple[bool, int]:
    """
    Check if a key has exceeded max_requests within window_seconds.
    Returns (is_limited, retry_after_seconds).
    """
    now = time.time()
    cutoff = now - window_seconds

    with _rate_limits_lock:
        timestamps = _request_records.get(key, [])
        # Prune expired timestamps
        valid_timestamps = [ts for ts in timestamps if ts > cutoff]

        if len(valid_timestamps) >= max_requests:
            # Calculate retry-after based on oldest timestamp in window
            oldest = valid_timestamps[0]
            retry_after = max(1, int(window_seconds - (now - oldest)))
            _request_records[key] = valid_timestamps
            return True, retry_after

        # Record this request
        valid_timestamps.append(now)
        _request_records[key] = valid_timestamps
        return False, 0


def clear_rate_limits() -> None:
    """Clear all rate limit tracking records (for testing)."""
    with _rate_limits_lock:
        _request_records.clear()


def rate_limit(env_var_name: str, default_limit: str = "5/minute"):
    """
    Decorator for Flask route endpoints enforcing sliding-window rate limits.
    Returns HTTP 429 with standard Retry-After header and JSON error payload when exceeded.
    """
    def decorator(fn: Callable):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if os.getenv("AUTH_RATE_LIMIT_ENABLED", "true").lower() in {"false", "0", "no", "off"}:
                return fn(*args, **kwargs)

            limit_str = os.getenv(env_var_name, default_limit)
            max_requests, window_seconds = parse_rate_limit(limit_str)

            client_ip = get_client_ip()
            endpoint_name = fn.__name__
            key = f"{endpoint_name}:{client_ip}"

            limited, retry_after = is_rate_limited(key, max_requests, window_seconds)
            if limited:
                logger.warning(
                    "Rate limit exceeded on %s for client IP %s (max %d per %ds). Retry-After: %d",
                    endpoint_name,
                    client_ip,
                    max_requests,
                    window_seconds,
                    retry_after,
                )
                response = jsonify({
                    "error": "Too many requests. Please try again later.",
                    "retry_after": retry_after,
                })
                response.status_code = 429
                response.headers["Retry-After"] = str(retry_after)
                return response

            return fn(*args, **kwargs)
        return wrapper
    return decorator
