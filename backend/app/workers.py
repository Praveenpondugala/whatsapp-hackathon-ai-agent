"""Background processing of WhatsApp webhooks.

KeyedQueue runs jobs on a bounded thread pool, one key (a participant's phone number) at a time and in
arrival order: a participant's messages are never handled concurrently or out of order, while different
participants are processed in parallel. A slow LLM answer for one person doesn't hold up anyone else.

The webhook only enqueues and returns 200 straight away, as Meta requires a fast acknowledgement (it
re-delivers otherwise). Duplicate deliveries are dropped later by message id (inbound.handle).
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .config import get_settings

log = logging.getLogger(__name__)

SLOW_WAIT_SECONDS = 5.0  # a message waiting this long before processing means the workers can't keep up
SLOW_JOB_SECONDS = 15.0


def _p95(values: list[float]) -> float:
    return round(values[min(len(values) - 1, int(len(values) * 0.95))], 2) if values else 0.0


class KeyedQueue:
    def __init__(self, workers: int, name: str = "inbound"):
        # workers == 0: run jobs inline in the caller (tests), so results are visible immediately.
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name) if workers > 0 else None
        self._pending: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._running = 0
        self._waits: deque = deque(maxlen=500)  # seconds from webhook to start of processing (recent jobs)
        self._durations: deque = deque(maxlen=500)  # seconds spent processing (recent jobs)

    def submit(self, key: str, fn: Callable, *args) -> None:
        if self._pool is None:
            self._run(fn, args)
            return
        with self._lock:
            job = (fn, args, time.monotonic())
            if key in self._pending:  # this key's runner is active: it will pick the job up in order
                self._pending[key].append(job)
                return
            self._pending[key] = deque([job])
        self._pool.submit(self._drain, key)

    def _drain(self, key: str) -> None:
        while True:
            with self._lock:
                q = self._pending[key]
                if not q:
                    del self._pending[key]
                    return
                fn, args, queued_at = q.popleft()
                self._running += 1
            started = time.monotonic()
            wait = started - queued_at
            if wait > SLOW_WAIT_SECONDS:
                log.warning("webhook job waited %.1fs in the queue (backlog: %s)", wait, self.stats())
            try:
                self._run(fn, args)
            finally:
                took = time.monotonic() - started
                if took > SLOW_JOB_SECONDS:
                    log.warning("webhook job %s took %.1fs", getattr(fn, "__name__", fn), took)
                with self._lock:
                    self._running -= 1
                    self._waits.append(wait)
                    self._durations.append(took)

    @staticmethod
    def _run(fn: Callable, args: tuple) -> None:
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - one bad message must not stop the queue
            log.exception("background job %s failed", getattr(fn, "__name__", fn))

    def stats(self) -> dict:
        """Backlog now, and how long recent messages waited / took (shown on /health and the dashboard)."""
        with self._lock:
            now = time.monotonic()
            queued = sum(len(q) for q in self._pending.values())
            oldest = min((q[0][2] for q in self._pending.values() if q), default=now)
            running = self._running
            waits, took = sorted(self._waits), sorted(self._durations)
        return {
            "queued": queued,
            "running": running,
            "oldest_waiting_seconds": round(now - oldest, 1),
            "wait_p95_seconds": _p95(waits),
            "processing_p95_seconds": _p95(took),
        }

    def shutdown(self, timeout: float = 25.0) -> None:
        """Finish queued work, up to `timeout` seconds (on server shutdown, so a deploy doesn't drop
        messages in flight)."""
        if self._pool is None:
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if not self._pending:
                    break
            time.sleep(0.2)
        else:
            log.warning("shutting down with %s webhook jobs unfinished", self.stats())
        self._pool.shutdown(wait=False, cancel_futures=True)


inbound_queue = KeyedQueue(get_settings().inbound_workers)
