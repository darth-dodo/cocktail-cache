"""Rate limiting configuration for Cocktail Cache API.

This module provides global rate limiting to protect upstream API calls
(especially expensive LLM calls) from exceeding provider limits.

Privacy-first approach: No IP tracking, no user identification.
Limits are global across all users to protect API quotas. When a limit is
hit the request is rejected with HTTP 429 instead of waiting.

Rate Limit Tiers:
- LLM endpoints (/api/flow, /api/chat): 10/minute shared - AI calls are expensive
- COMPUTE endpoints (/api/suggest-bottles): 30/minute - moderate resource usage
- Static data endpoints: No limit - fast local lookups
- Health endpoints: No limit - monitoring must always work
"""

from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from fastapi import HTTPException
from ratelimit import RateLimitException
from ratelimit import limits as ratelimit_limits

# Type variable for generic function decoration
F = TypeVar("F", bound=Callable[..., Any])


class RateLimits:
    """Centralized rate limit configuration.

    Tier-based limits designed for different endpoint types:
    - LLM: Very restrictive (expensive API calls)
    - COMPUTE: Moderate (CPU-intensive operations)
    - STATIC: No limit (fast, local data)
    - HEALTH: No limit (must always be available)
    """

    # LLM-powered endpoints (expensive, slow)
    LLM_CALLS = 10
    LLM_PERIOD = 60  # seconds

    # Compute-intensive endpoints (recommendation algorithms)
    COMPUTE_CALLS = 30
    COMPUTE_PERIOD = 60  # seconds


def _noop() -> None:
    return None


# One module-level limiter per tier, shared by every endpoint in that tier.
llm_limiter = ratelimit_limits(calls=RateLimits.LLM_CALLS, period=RateLimits.LLM_PERIOD)
compute_limiter = ratelimit_limits(
    calls=RateLimits.COMPUTE_CALLS, period=RateLimits.COMPUTE_PERIOD
)
_count_llm_call = llm_limiter(_noop)
_count_compute_call = compute_limiter(_noop)


def _reject_when_limited(count_call: Callable[[], None]) -> Callable[[F], F]:
    """Build a decorator that raises HTTP 429 once the global limit is hit.

    Never sleeps: a blocking wait inside an async endpoint would freeze the
    event loop and every other request with it.
    """

    def decorator(func: F) -> F:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                count_call()
            except RateLimitException as e:
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please try again later.",
                ) from e
            return await func(*args, **kwargs)

        return cast(F, wrapper)

    return decorator


rate_limit_llm = _reject_when_limited(_count_llm_call)
"""Rate limit for LLM endpoints (10 calls/minute total), HTTP 429 when exceeded."""

rate_limit_compute = _reject_when_limited(_count_compute_call)
"""Rate limit for compute endpoints (30 calls/minute total), HTTP 429 when exceeded."""
