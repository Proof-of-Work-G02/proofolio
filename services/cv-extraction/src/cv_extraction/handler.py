"""The queue handler: ``cv.extract.requested`` -> result in S3 -> ``processing.completed``."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from posixpath import basename

from proofolio_contracts.models import (
    CvExtractRequested,
    ErrorCode,
    FailureStage,
    ProcessingCompleted,
    SourceType,
)
from proofolio_worker import (
    EventPublisher,
    FailureReporter,
    Handler,
    ObjectNotFound,
    ObjectStore,
    PermanentError,
    Result,
    TransientError,
    extraction_result_key,
    new_event_fields,
)

from cv_extraction.extractor import CvExtractor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CvServiceConfig:
    uploads_bucket: str = "portfolio-uploads"
    results_queue_url: str = ""  # SQS_QUEUE_URL_PROCESSING_RESULTS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> CvServiceConfig:
        e = os.environ if env is None else env
        return cls(
            uploads_bucket=e.get("S3_BUCKET_UPLOADS", "portfolio-uploads"),
            results_queue_url=e["SQS_QUEUE_URL_PROCESSING_RESULTS"],
        )


class CvExtractionHandler(Handler[CvExtractRequested]):
    event_models = (CvExtractRequested,)

    def __init__(
        self,
        extractor: CvExtractor,
        store: ObjectStore,
        publisher: EventPublisher,
        config: CvServiceConfig,
    ) -> None:
        self._extractor = extractor
        self._store = store
        self._publisher = publisher
        self._config = config
        self._failures = FailureReporter(
            publisher,
            config.results_queue_url,
            stage=FailureStage.CV_EXTRACTION,
            source_type=SourceType.CV,
        )

    def result_key(self, event: CvExtractRequested) -> str:
        return extraction_result_key(event.jobId, event.taskId, "cv.json", event.attempt)

    def handle(self, event: CvExtractRequested) -> Result:
        try:
            data = self._store.get_bytes(self._config.uploads_bucket, event.cvS3Key)
        except ObjectNotFound:
            raise PermanentError(
                ErrorCode.SOURCE_NOT_FOUND, "The uploaded CV could not be found."
            ) from None
        except Exception as err:  # noqa: BLE001 - network or storage problem: try again later
            raise TransientError(
                f"could not read the CV from storage: {type(err).__name__}"
            ) from None
        result = self._extractor.extract(
            data, job_id=event.jobId, task_id=event.taskId, filename=basename(event.cvS3Key)
        )
        return Result(self.result_key(event), result)

    def on_result(self, event: CvExtractRequested, result_key: str, *, reused: bool) -> None:
        """Runs after the result file exists, also when it was already there (a redelivery after
        a crash): the completed event is sent again and the model is not called."""
        completed = ProcessingCompleted(
            **new_event_fields(),
            event="processing.completed",
            jobId=event.jobId,
            taskId=event.taskId,
            sourceType=SourceType.CV,
            status="COMPLETED",
            resultS3Key=result_key,
            attempt=event.attempt,
        )
        self._publisher.publish(self._config.results_queue_url, completed)

    def on_permanent_failure(
        self, event: CvExtractRequested, error: Exception, *, attempts: int = 1
    ) -> None:
        """Publish ``processing.failed`` first; the worker deletes the request message after.
        If the publish fails this raises and the message is kept (Failure Handling Design §3.5)."""
        self._failures.report(event, error, attempts=attempts)
