"""Privacy-preserving in-process operational metrics for local operator diagnostics.

Tracks aggregate counters and bounded latency samples only. Never records raw
workspace keys, IP addresses, project titles, file paths, or media payloads.
"""

from __future__ import annotations

import statistics
import threading
from collections import deque


class OperationalMetrics:
    def __init__(self, max_samples: int = 512):
        self._lock = threading.Lock()
        self._latencies: deque[float] = deque(maxlen=max_samples)
        self.requests_total = 0
        self.errors_4xx = 0
        self.errors_5xx = 0
        self.rate_limited_total = 0
        self.cleanup_runs = 0
        self.reclaimed_leases_total = 0

    def record_request(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.requests_total += 1
            self._latencies.append(round(float(duration_ms), 2))
            if status_code == 429:
                self.rate_limited_total += 1
            if 400 <= status_code < 500:
                self.errors_4xx += 1
            elif status_code >= 500:
                self.errors_5xx += 1

    def record_cleanup(self, reclaimed_leases: int = 0) -> None:
        with self._lock:
            self.cleanup_runs += 1
            self.reclaimed_leases_total += int(reclaimed_leases)

    def snapshot(self) -> dict:
        with self._lock:
            samples = sorted(self._latencies)
            n = len(samples)
            p50 = round(statistics.median(samples), 2) if n else 0.0
            p95 = round(samples[min(n - 1, int(n * 0.95))], 2) if n else 0.0
            return {
                "requests_total": self.requests_total,
                "errors_4xx": self.errors_4xx,
                "errors_5xx": self.errors_5xx,
                "rate_limited_total": self.rate_limited_total,
                "latency_p50_ms": p50,
                "latency_p95_ms": p95,
                "sample_count": n,
                "cleanup_runs": self.cleanup_runs,
                "reclaimed_leases_total": self.reclaimed_leases_total,
            }
