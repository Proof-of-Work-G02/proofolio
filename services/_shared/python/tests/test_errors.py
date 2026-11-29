import pytest

from proofolio_contracts.models import ErrorCode
from proofolio_worker import PermanentError, TransientError, WorkerError


def test_permanent_error_accepts_enum_member_and_string() -> None:
    assert PermanentError(ErrorCode.SOURCE_UNREADABLE).code is ErrorCode.SOURCE_UNREADABLE
    err = PermanentError("SOURCE_EMPTY", "no text")
    assert err.code is ErrorCode.SOURCE_EMPTY
    assert "SOURCE_EMPTY" in str(err)


@pytest.mark.parametrize("bad", ["NOT_A_CODE", "source_empty", "", "RETRY"])
def test_permanent_error_rejects_codes_outside_the_enum(bad: str) -> None:
    with pytest.raises(ValueError, match="ErrorCode"):
        PermanentError(bad)


def test_transient_error_is_a_worker_error() -> None:
    assert issubclass(TransientError, WorkerError)
    assert not issubclass(TransientError, PermanentError)
