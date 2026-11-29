"""Keeps messages invisible to other consumers while a task is running."""

from __future__ import annotations

import logging
import threading
from typing import Any

log = logging.getLogger("proofolio_worker.heartbeat")


class Heartbeat:
    """Background thread extending the visibility timeout of every in-flight message.

    A batch of up to 5 messages is processed one after another, so messages still waiting
    their turn are extended too; otherwise they would be redelivered to another worker.
    """

    def __init__(self, sqs: Any, queue_url: str, timeout: int, interval: float) -> None:
        self._sqs, self._queue_url, self._timeout, self._interval = (
            sqs,
            queue_url,
            timeout,
            interval,
        )
        self._handles: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sqs-heartbeat", daemon=True)

    def __enter__(self) -> Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def add(self, handle: str) -> None:
        with self._lock:
            self._handles.add(handle)

    def remove(self, handle: str) -> None:
        with self._lock:
            self._handles.discard(handle)

    def beat(self) -> None:
        with self._lock:
            handles = list(self._handles)
        for handle in handles:
            try:
                self._sqs.change_message_visibility(
                    QueueUrl=self._queue_url, ReceiptHandle=handle, VisibilityTimeout=self._timeout
                )
            except Exception:  # never kill the task because of a failed extension
                log.warning("could not extend visibility", exc_info=True)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.beat()
