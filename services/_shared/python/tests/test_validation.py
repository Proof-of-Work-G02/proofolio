import json

import pytest

from proofolio_contracts.models import CvExtractRequested
from proofolio_worker import PoisonMessageError, parse_event
from tests.fakes import cv_body, cv_event

MODELS = (CvExtractRequested,)


def test_valid_event_is_parsed() -> None:
    event = parse_event(cv_body(), MODELS)
    assert event.taskId == "task-789"


@pytest.mark.parametrize(
    "body",
    [
        "{not json",
        "",
        "[]",
        '"text"',
        cv_body(schemaVersion=2),
        cv_body(schemaVersion="1"),
        cv_body(schemaVersion=None),
        json.dumps({k: v for k, v in cv_event().items() if k != "jobId"}),
        json.dumps({k: v for k, v in cv_event().items() if k != "eventId"}),
        json.dumps({k: v for k, v in cv_event().items() if k != "taskId"}),
        cv_body(jobId=""),
        cv_body(event="github.analyze.requested"),
        cv_body(unknownField="x"),
        cv_body(cvS3Key="/leading/slash.pdf"),
    ],
)
def test_poison_messages_raise(body: str) -> None:
    with pytest.raises(PoisonMessageError):
        parse_event(body, MODELS)
