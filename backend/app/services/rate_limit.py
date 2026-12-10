import time
import threading
from collections import defaultdict, deque
from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter for FastAPI endpoints."""

    def __init__(self, max_requests: int, window_seconds: int, scope_name: str):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.scope_name = scope_name
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str):
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many {self.scope_name} requests. Please wait {retry_after}s and try again.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)

    def reset(self):
        with self._lock:
            self._hits.clear()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


login_limiter = SlidingWindowRateLimiter(15, 60, "login")
register_limiter = SlidingWindowRateLimiter(10, 60, "registration")
forgot_pw_limiter = SlidingWindowRateLimiter(5, 60, "password reset")
quiz_limiter = SlidingWindowRateLimiter(12, 60, "quiz generation")


def rate_limit_login(request: Request):
    login_limiter.check(_client_ip(request))


def rate_limit_register(request: Request):
    register_limiter.check(_client_ip(request))


def rate_limit_forgot_pw(request: Request):
    forgot_pw_limiter.check(_client_ip(request))


def rate_limit_quiz(request: Request):
    quiz_limiter.check(_client_ip(request))
