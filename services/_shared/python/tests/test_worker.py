import json
import logging
import os
import signal
import threading
import time
from typing import Any

import pytest

from proofolio_contracts.models import CvExtractRequested, ErrorCode
from proofolio_worker import (
    PermanentError,
    Result,
    TransientError,
    Worker,
    WorkerConfig,
    configure_logging,
)
from proofolio_worker.heartbeat import Heartbeat
from tests.fakes import EchoHandler, FakeSQS, FakeStore, cv_body

CONFIG = WorkerConfig(queue_url="http://q/cv", service_name="test", wait_time_seconds=0)


def make(
    bodies: list[str], handler: EchoHandler | None = None
) -> tuple[Worker, FakeSQS, FakeStore, EchoHandler]:
    sqs, store, h = FakeSQS(bodies), FakeStore(), handler or EchoHandler()
    return Worker(CONFIG, h, sqs=sqs, store=store), sqs, store, h


def test_processes_message_once_and_stores_result() -> None:
    worker, sqs, store, h = make([cv_body()])
    assert worker.poll_once() == 1
    assert h.calls == 1
    assert store.get_json("extraction-results", "job-456/task-789/cv.json") == {
        "taskId": "task-789"
    }
    assert len(sqs.deleted) == 1
    assert h.completed == [("job-456/task-789/cv.json", False)]
    assert sqs.last_receive["MaxNumberOfMessages"] == 5
    assert sqs.last_receive["WaitTimeSeconds"] == 0


def test_poll_uses_long_poll_defaults() -> None:
    assert WorkerConfig(queue_url="q", service_name="s").wait_time_seconds == 20
    assert WorkerConfig(queue_url="q", service_name="s").max_messages == 5


@pytest.mark.parametrize(
    "body", ["{broken", cv_body(schemaVersion=2), cv_body(jobId=""), cv_body(event="nope")]
)
def test_poison_message_is_left_unacknowledged(body: str) -> None:
    worker, sqs, store, h = make([body])
    worker.poll_once()
    assert sqs.deleted == []
    assert h.calls == 0 and h.failed == [] and store.objects == {}


def test_duplicate_message_does_not_redo_work_when_result_exists() -> None:
    worker, sqs, _, h = make([cv_body(), cv_body()])  # same task, different eventIds
    worker.poll_once()
    assert h.calls == 1
    assert len(sqs.deleted) == 2
    assert h.completed[1] == ("job-456/task-789/cv.json", True)


def test_redelivery_of_same_event_is_skipped() -> None:
    body = cv_body()
    worker, sqs, _, h = make([body, body])
    worker.poll_once()
    assert h.calls == 1
    assert len(sqs.deleted) == 2


def test_result_already_in_s3_from_earlier_run_skips_work() -> None:
    worker, sqs, store, h = make([cv_body()])
    store.put_json("extraction-results", "job-456/task-789/cv.json", {"old": True})
    worker.poll_once()
    assert h.calls == 0
    assert store.objects[("extraction-results", "job-456/task-789/cv.json")] == {"old": True}
    assert len(sqs.deleted) == 1


def test_retry_runs_once_and_keeps_the_older_result_separate() -> None:
    worker, sqs, store, handler = make([cv_body(attempt=2), cv_body(attempt=2), cv_body()])
    first_key = "job-456/task-789/cv.json"
    retry_key = "job-456/task-789/attempt-2/cv.json"
    store.put_json("extraction-results", first_key, {"old": True})

    assert worker.poll_once() == 3
    assert handler.calls == 1
    assert handler.completed == [(retry_key, False), (retry_key, True), (first_key, True)]
    assert store.objects[("extraction-results", first_key)] == {"old": True}
    assert len(sqs.deleted) == 3


class Failing(EchoHandler):
    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self.exc = exc

    def handle(self, event: CvExtractRequested) -> Result:
        raise self.exc


def test_transient_error_leaves_message_for_redelivery() -> None:
    worker, sqs, store, h = make([cv_body()], Failing(TransientError("s3 timeout")))
    worker.poll_once()
    assert sqs.deleted == [] and store.objects == {} and h.failed == []


def test_unexpected_error_is_treated_as_transient() -> None:
    worker, sqs, _, _ = make([cv_body()], Failing(RuntimeError("boom")))
    worker.poll_once()
    assert sqs.deleted == []


def test_permanent_error_calls_hook_and_deletes() -> None:
    err = PermanentError(ErrorCode.SOURCE_UNREADABLE, "encrypted pdf")
    worker, sqs, store, h = make([cv_body()], Failing(err))
    worker.poll_once()
    assert h.failed == [err]
    assert len(sqs.deleted) == 1 and store.objects == {}


def test_failing_permanent_hook_keeps_message() -> None:
    class BadHook(Failing):
        def on_permanent_failure(
            self, event: CvExtractRequested, error: Exception, *, attempts: int = 1
        ) -> None:
            raise RuntimeError("publish failed")

    worker, sqs, _, _ = make([cv_body()], BadHook(PermanentError("SOURCE_EMPTY")))
    worker.poll_once()
    assert sqs.deleted == []


def test_stop_requested_during_processing_finishes_current_message_first() -> None:
    class StopMidway(EchoHandler):
        def handle(self, event: CvExtractRequested) -> Result:
            worker.request_stop()  # same effect as SIGTERM arriving now
            return super().handle(event)

    h = StopMidway()
    worker, sqs, store, _ = make([cv_body(taskId="t1"), cv_body(taskId="t2")], h)
    worker.poll_once()
    assert ("extraction-results", "job-456/t1/cv.json") in store.objects  # finished
    assert len(sqs.deleted) == 1
    assert h.calls == 1  # second one never started...
    assert len(sqs.visibility_calls) == 1 and sqs.visibility_calls[0][1] == 0  # ...and was released


def test_real_sigterm_finishes_message_then_run_returns() -> None:
    if threading.current_thread() is not threading.main_thread():
        pytest.skip("signals need the main thread")

    class Slow(EchoHandler):
        def handle(self, event: CvExtractRequested) -> Result:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.05)  # still "working" after the signal
            return super().handle(event)

    previous = signal.getsignal(signal.SIGTERM)
    try:
        worker, sqs, store, h = make([cv_body()], Slow())
        worker.run()  # returns because of SIGTERM
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert h.calls == 1 and len(sqs.deleted) == 1
    assert ("extraction-results", "job-456/task-789/cv.json") in store.objects


def test_heartbeat_extends_visibility_of_in_flight_messages() -> None:
    sqs = FakeSQS()
    with Heartbeat(sqs, "q", timeout=300, interval=0.01) as beat:
        beat.add("a")
        beat.add("b")
        deadline = time.time() + 2
        while len(sqs.visibility_calls) < 2 and time.time() < deadline:
            time.sleep(0.01)
        beat.remove("a")
        n = len(sqs.visibility_calls)
    assert {("a", 300), ("b", 300)} <= set(sqs.visibility_calls)
    assert n >= 2


def test_heartbeat_survives_sqs_errors() -> None:
    class Broken(FakeSQS):
        def change_message_visibility(self, **kwargs: Any) -> None:
            raise RuntimeError("down")

    beat = Heartbeat(Broken(), "q", 300, 1)
    beat.add("a")
    beat.beat()  # must not raise


def test_heartbeat_interval_defaults_to_a_third_of_timeout() -> None:
    assert (
        WorkerConfig(
            queue_url="q", service_name="s", visibility_timeout_seconds=300
        ).heartbeat_seconds
        == 100
    )


def test_logs_are_json_with_ids(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("cv-extraction", "INFO")
    worker, *_ = make([cv_body()])
    worker.poll_once()
    lines = [
        json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")
    ]
    done = next(line for line in lines if line["message"] == "task completed")
    assert done["jobId"] == "job-456" and done["taskId"] == "task-789"
    assert done["eventId"] and done["service"] == "cv-extraction"
    logging.getLogger().handlers.clear()
