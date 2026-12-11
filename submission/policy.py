"""Thread-safe admission and resilience hooks for the local gateway."""
from __future__ import annotations
import random
import threading
import time

CONFIG = {
    "primary_model": "main-large", "fallback_model": "fallback-small",
    "max_attempts": 2, "request_timeout_s": 2.0,
    "max_inflight": 10, "tenant_rate_per_s": 9.0, "tenant_burst": 14,
    "breaker_failure_threshold": 3, "breaker_reset_s": 2.0,
}

def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    jitter = rng.uniform(0.0, min(0.2, 0.05 * 2 ** (attempt - 1)))
    return max(0.0, retry_after_s or 0.0) + jitter

def is_retryable(status: int) -> bool:
    return status in (429, 500, 502, 503, 504)

class CircuitBreaker:
    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self.failures = 0
        self.opened_at = 0.0
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            if self.state == "open" and time.monotonic() - self.opened_at >= self.reset_s:
                self.state = "half-open"
                return True
            return self.state == "closed"

    def record(self, success: bool) -> None:
        with self.lock:
            if self.state == "open":
                return
            if self.state == "half-open":
                if success:
                    self.state, self.failures = "closed", 0
                else:
                    self.state, self.opened_at = "open", time.monotonic()
            elif success:
                self.failures = 0
            else:
                self.failures += 1
                if self.failures >= self.failure_threshold:
                    self.state, self.opened_at = "open", time.monotonic()

class TokenBucket:
    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s, self.burst = rate_per_s, burst
        self.tokens, self.updated = float(burst), time.monotonic()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (now - self.updated) * self.rate_per_s)
            self.updated = now
            if self.tokens < 1:
                return False
            self.tokens -= 1
            return True

def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    return inflight >= CONFIG["max_inflight"]

def now() -> float:
    return time.monotonic()

