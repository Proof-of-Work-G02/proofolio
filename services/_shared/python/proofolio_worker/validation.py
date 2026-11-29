"""Message validation: JSON -> schemaVersion -> event schema (generated contract models)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import get_args

from pydantic import BaseModel, ValidationError

from proofolio_worker.errors import PoisonMessageError

SUPPORTED_SCHEMA_VERSIONS = frozenset({1})


def parse_event[E: BaseModel](body: str, models: Iterable[type[E]]) -> E:
    """Turn a raw SQS body into a validated event or raise ``PoisonMessageError``.

    ``models`` are the generated classes from ``proofolio_contracts`` the service accepts.
    The right one is picked by the ``event`` field, so the contract models stay the single
    source of truth (they are generated from ``contracts/schemas``).
    """
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, TypeError) as err:
        raise PoisonMessageError(f"body is not valid JSON: {err}") from None
    if not isinstance(data, dict):
        raise PoisonMessageError("body is not a JSON object")

    version = data.get("schemaVersion")
    if isinstance(version, bool) or version not in SUPPORTED_SCHEMA_VERSIONS:
        raise PoisonMessageError(f"unsupported schemaVersion: {version!r}")

    for name in ("jobId", "eventId"):
        if not isinstance(data.get(name), str) or not data[name]:
            raise PoisonMessageError(f"missing {name}")

    by_name = {_event_name(m): m for m in models}
    model = by_name.get(str(data.get("event")))
    if model is None:
        raise PoisonMessageError(f"event {data.get('event')!r} is not accepted by this worker")
    try:
        return model.model_validate(data)
    except ValidationError as err:
        locs = ", ".join(".".join(str(p) for p in e["loc"]) for e in err.errors())
        raise PoisonMessageError(f"{data['event']} fails its schema ({locs})") from None


def _event_name(model: type[BaseModel]) -> str:
    # Generated models declare `event: Literal['cv.extract.requested']`.
    args = get_args(model.model_fields["event"].annotation)
    if len(args) != 1 or not isinstance(args[0], str):
        raise TypeError(f"{model.__name__} has no single-literal `event` field")
    return args[0]
