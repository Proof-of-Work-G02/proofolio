"""SQS long-poll loop with heartbeat, validation, idempotency and graceful shutdown."""

from __future__ import annotations

import logging
import signal
import threading
from collections import OrderedDict
from typing import Any

import boto3

from proofolio_worker.config import WorkerConfig
from proofolio_worker.errors import PermanentError, PoisonMessageError, TransientError
from proofolio_worker.handler import Handler
from proofolio_worker.heartbeat import Heartbeat
from proofolio_worker.logging import log_context
from proofolio_worker.s3 import ObjectStore, S3Client
from proofolio_worker.validation import parse_event

log = logging.getLogger("proofolio_worker")

_SEEN_EVENT_IDS = 1000


class Worker:
    def __init__(
        self,
        config: WorkerConfig,
        handler: Handler[Any],
        *,
        sqs: Any = None,
        store: ObjectStore | None = None,
    ) -> None:
        self.config = config
        self.handler = handler
        self.sqs: Any = sqs or boto3.client(
            "sqs", endpoint_url=config.sqs_endpoint_url, region_name=config.region
        )
        self.store: ObjectStore = store or S3Client(config.s3)
        self._stop = threading.Event()
        self._seen: OrderedDict[str, None] = OrderedDict()  # eventIds finished by this process

    # -- lifecycle -----------------------------------------------------------------------

    def request_stop(self) -> None:
        """Stop polling. The message being processed is finished first."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def run(self) -> None:
        """Poll until SIGTERM/SIGINT (or ``request_stop``), then return."""
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGINT):
                signal.signal(sig, lambda *_: self.request_stop())
        log.info("worker started", extra={"event": "worker.started"})
        while not self._stop.is_set():
            self.poll_once()
        log.info("worker stopped", extra={"event": "worker.stopped"})

    # -- one receive + batch -------------------------------------------------------------

    def poll_once(self) -> int:
        """One long poll and the processing of everything it returned. Returns batch size."""
        cfg = self.config
        resp = self.sqs.receive_message(
            QueueUrl=cfg.queue_url,
            MaxNumberOfMessages=cfg.max_messages,
            WaitTimeSeconds=cfg.wait_time_seconds,
            VisibilityTimeout=cfg.visibility_timeout_seconds,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages = resp.get("Messages", [])
        if not messages:
            return 0
        with Heartbeat(
            self.sqs, cfg.queue_url, cfg.visibility_timeout_seconds, cfg.heartbeat_seconds
        ) as beat:
            for m in messages:
                beat.add(m["ReceiptHandle"])
            for m in messages:
                if self._stop.is_set():
                    self._release(m)  # not started: give it back right away
                else:
                    self.process_message(m)
                beat.remove(m["ReceiptHandle"])
        return len(messages)

    def _release(self, message: dict[str, Any]) -> None:
        try:
            self.sqs.change_message_visibility(
                QueueUrl=self.config.queue_url,
                ReceiptHandle=message["ReceiptHandle"],
                VisibilityTimeout=0,
            )
        except Exception:
            log.warning("could not release message", exc_info=True)

    def _ack(self, message: dict[str, Any]) -> None:
        self.sqs.delete_message(
            QueueUrl=self.config.queue_url, ReceiptHandle=message["ReceiptHandle"]
        )

    # -- one message ---------------------------------------------------------------------

    def process_message(self, message: dict[str, Any]) -> str:
        """Handle one message. Returns the outcome: completed, reused, duplicate, failed,
        poison or retry. Only the first four delete the message."""
        message_id = message.get("MessageId", "")
        try:
            event = parse_event(message.get("Body", ""), self.handler.event_models)
        except PoisonMessageError as err:
            # Not acknowledged: it reaches the DLQ after maxReceiveCount. No failure event,
            # because the ids cannot be trusted (Failure Handling Design §2, §4.4).
            log.error(
                "poison message left unacknowledged: %s",
                err,
                extra={"messageId": message_id, "outcome": "poison"},
            )
            return "poison"

        with log_context(
            jobId=getattr(event, "jobId", None),
            taskId=getattr(event, "taskId", None),
            eventId=str(getattr(event, "eventId", "")),
        ):
            return self._process_event(message, event, _receive_count(message))

    def _process_event(self, message: dict[str, Any], event: Any, receives: int = 1) -> str:
        event_id = str(event.eventId)
        if event_id in self._seen:
            log.info("duplicate eventId, already processed", extra={"outcome": "duplicate"})
            self._ack(message)
            return "duplicate"

        bucket = self.config.results_bucket
        try:
            key = self.handler.result_key(event)
            if self.store.exists(bucket, key):
                self.handler.on_result(event, key, reused=True)
                outcome = "reused"
                log.info("result already exists, skipping work", extra={"outcome": outcome})
            else:
                result = self.handler.handle(event)
                self.store.put_json(bucket, result.result_key, result.data)
                self.handler.on_result(event, result.result_key, reused=False)
                outcome = "completed"
                log.info("task completed", extra={"outcome": outcome})
        except PermanentError as err:
            # Only the code is logged: the message may be built from provider or model output.
            log.error(
                "permanent failure: %s",
                err.code.value,
                extra={"errorCode": err.code.value, "outcome": "failed"},
            )
            try:
                self.handler.on_permanent_failure(event, err, attempts=receives)
            except Exception:
                # Could not report it: keep the message so it is retried or dead-lettered.
                log.exception("failure hook raised; message kept", extra={"outcome": "retry"})
                return "retry"
            self._ack(message)
            return self._done(event_id, "failed")
        except TransientError as err:
            log.warning(
                "transient failure, will be redelivered: %s", err, extra={"outcome": "retry"}
            )
            return "retry"
        except Exception:
            log.exception("unexpected error, will be redelivered", extra={"outcome": "retry"})
            return "retry"

        self._ack(message)
        return self._done(event_id, outcome)

    def _done(self, event_id: str, outcome: str) -> str:
        self._seen[event_id] = None
        while len(self._seen) > _SEEN_EVENT_IDS:
            self._seen.popitem(last=False)
        return outcome


def _receive_count(message: dict[str, Any]) -> int:
    """How many times SQS has delivered this message (1 when the attribute is missing)."""
    try:
        return max(1, int(message.get("Attributes", {}).get("ApproximateReceiveCount", 1)))
    except (TypeError, ValueError):
        return 1
