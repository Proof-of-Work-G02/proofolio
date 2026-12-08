# proofolio_worker

Queue worker framework for the AI services (AI-7). A service writes only the business part
(`Handler`); the framework does the queue handling.

```python
from proofolio_contracts.models import CvExtractRequested
from proofolio_worker import (
    Handler,
    PermanentError,
    Result,
    Worker,
    WorkerConfig,
    configure_logging,
)


class CvHandler(Handler[CvExtractRequested]):
    event_models = (CvExtractRequested,)  # generated contract models this queue accepts

    def result_key(self, event):  # deterministic: if it exists in S3, work is skipped
        return f"{event.jobId}/{event.taskId}/cv.json"

    def handle(self, event):  # do the work once
        ...  # raise TransientError / PermanentError(ErrorCode.X)
        return Result(self.result_key(event), result.model_dump(mode="json"))


configure_logging("cv-extraction")
Worker(
    WorkerConfig.from_env(os.environ["SQS_QUEUE_URL_CV_EXTRACTION"], "cv-extraction"), CvHandler()
).run()
```

Install: `pip install -e "services/_shared/python[worker]"` (add `dev` for the test tools).

## What the framework does

| Concern | Behaviour |
|---|---|
| Polling | Long poll, 20 s wait, batch of up to 5 (`WorkerConfig`). |
| Validation | JSON, then `schemaVersion` (only `1`), `jobId`/`eventId` present, then the generated contract model for the `event` name. Anything else is **poison**: logged, **not acknowledged**, no failure event. It reaches the DLQ after `maxReceiveCount` receives (Failure Handling Design §2, §4.4). |
| Idempotency | Before working, `handler.result_key(event)` is looked up in the results bucket. If it exists the work is skipped, `on_result(reused=True)` is called and the message is deleted. A redelivered `eventId` already finished by this process is deleted without any work. |
| Heartbeat | While a batch is processed, a thread extends the visibility timeout of every message still in flight (every `visibility_timeout / 3`). |
| `TransientError` | Message left alone; SQS redelivers it and eventually dead-letters it. Unexpected exceptions are treated the same way. |
| `PermanentError(code)` | `code` must be a value of the `ErrorCode` enum (else `ValueError`). `on_permanent_failure` is called, then the message is deleted. A service publishes `processing.completed` in `on_result` and `processing.failed` in `on_permanent_failure` with `FailureReporter` (AI-15): the event carries every required field, `attempts` is the SQS receive count, `retryable` comes from one table by code, and only a fixed or own user-safe message is used (never provider or model text). If the publish fails the hook raises and the message is kept, so SQS redelivers it. |
| SIGTERM / SIGINT | Stop polling, finish the current message, release unstarted messages of the batch, return from `run()`. Takes up to one long poll (20 s) to notice when idle. |
| Logging | One JSON object per line with `service`, and `jobId`, `taskId`, `eventId` while a message is handled. |
| S3 | `S3Client`: `get_json`, `put_json`, `put_object(content_type)`, `exists`. Path-style addressing; `AWS_ENDPOINT_URL_S3`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` select the RustFS endpoint locally. |

Result bucket default: `S3_BUCKET_EXTRACTION_RESULTS`. A crash between writing the result and
deleting the message is safe: the next delivery finds the result and only calls
`on_result(reused=True)`, so the completion event can be re-sent.

## Try it locally

```sh
python scripts/dev.py up
pip install -e "services/_shared/python[worker,dev]"
python services/_shared/python/examples/sample_worker.py send --bad   # poison message -> DLQ after 3 receives
python services/_shared/python/examples/sample_worker.py send
python services/_shared/python/examples/sample_worker.py run
python scripts/dev.py worker-test          # ruff, mypy, unit tests
python scripts/dev.py worker-integration   # needs the stack
```

The extraction-results bucket must exist (`up` creates it).
