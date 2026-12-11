"""Kiểm tra tính nguyên tử và phục hồi của chính sách bằng thư viện chuẩn."""
import random
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from submission import policy


class PolicyTests(unittest.TestCase):
    def test_bucket_concurrent_burst_and_refill(self):
        with patch.object(policy, "now", return_value=10.0) as clock:
            bucket = policy.TokenBucket(2, 7)
            with ThreadPoolExecutor(max_workers=24) as pool:
                self.assertEqual(sum(pool.map(lambda _: bucket.allow(), range(100))), 7)
            clock.return_value = 11.5
            self.assertEqual(sum(bucket.allow() for _ in range(8)), 3)
            clock.return_value = 100.0
            self.assertEqual(sum(bucket.allow() for _ in range(20)), 7)

    def test_breaker_single_probe_and_recovery(self):
        with patch.object(policy, "now", return_value=0.0) as clock:
            breaker = policy.CircuitBreaker(2, 1)
            breaker.record(False)
            self.assertTrue(breaker.allow())
            breaker.record(False)
            self.assertFalse(breaker.allow())
            clock.return_value = 1.0
            self.assertTrue(breaker.allow())
            with ThreadPoolExecutor(max_workers=16) as pool:
                self.assertFalse(any(pool.map(lambda _: breaker.allow(), range(64))))
                # Các completion cũ không được đóng mạch đang thăm dò.
                list(pool.map(lambda _: breaker.record(True), range(16)))
            self.assertEqual(breaker.state, "half-open")
            breaker.record(False)
            self.assertFalse(breaker.allow())
            clock.return_value = 2.0
            self.assertTrue(breaker.allow())
            breaker.record(True)
            self.assertTrue(breaker.allow())
            self.assertEqual(breaker.state, "closed")

    def test_jitter_and_retry_after(self):
        rng = random.Random(25)
        delays = [policy.backoff_delay(3, None, rng) for _ in range(100)]
        self.assertGreater(len(set(delays)), 90)
        self.assertTrue(all(0 <= d <= 0.1 for d in delays))
        self.assertGreaterEqual(policy.backoff_delay(1, 2.0, rng), 2.0)
        self.assertLessEqual(policy.backoff_delay(10000, None, rng), 0.15)
        self.assertFalse(policy.is_retryable(429))
        self.assertFalse(policy.is_retryable(401))
        self.assertTrue(policy.is_retryable(503))

    def test_shedding_recovers_when_inflight_falls(self):
        self.assertTrue(policy.should_shed(policy.CONFIG["max_inflight"], None))
        self.assertFalse(policy.should_shed(0, 2000.0))


if __name__ == "__main__":
    unittest.main()
