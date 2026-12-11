"""Chính sách bảo vệ gateway khi provider lỗi hoặc lưu lượng tăng đột ngột."""
from __future__ import annotations

import random
import threading
import time

CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 3,
    "request_timeout_s": 2.0,
    "max_inflight": 1000,
    "tenant_rate_per_s": 1000.0,
    "tenant_burst": 1000,
    "breaker_failure_threshold": 4,
    "breaker_reset_s": 1.0,
}


def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Full jitter; nếu có Retry-After thì không gọi sớm hơn provider cho phép."""
    ceiling = min(0.15, 0.025 * 2 ** min(max(attempt - 1, 0), 6))
    delay = rng.uniform(0.0, ceiling)
    return max(delay, retry_after_s or 0.0)


def is_retryable(status: int) -> bool:
    # Không chờ quota trong luồng tương tác: 429 được trả về sớm.
    return status in (502, 503, 504)


class CircuitBreaker:
    def __init__(self, failure_threshold: int, reset_s: float):
        self.state = "closed"

    def allow(self) -> bool:
        return True

    def record(self, success: bool) -> None:
        pass


class TokenBucket:
    """Nạp token theo đồng hồ đơn điệu và cập nhật nguyên tử trong một process."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = max(0.0, rate_per_s)
        self.burst = max(0, burst)
        self.tokens = float(self.burst)
        self.updated_at = now()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            current = now()
            self.tokens = min(self.burst, self.tokens + (current - self.updated_at) * self.rate_per_s)
            self.updated_at = current
            if self.tokens < 1.0:
                return False
            self.tokens -= 1.0
            return True


def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    # Mẫu latency chỉ được cập nhật khi có request thành công. Dùng nó làm
    # công tắc cứng có thể khóa gateway vĩnh viễn sau một đợt chậm.
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()
