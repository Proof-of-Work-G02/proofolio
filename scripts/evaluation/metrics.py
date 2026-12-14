"""Separate field accuracy from conservative source-grounding checks.

No LLM judge: an unknown fact is reported for review, not assumed true. Paths used
internally to match entities may contain values; only counts leave the evaluator.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

from cv_extraction import score_profile


@dataclass(frozen=True)
class Score:
    tp: int
    fp: int
    fn: int

    @property
    def f1(self) -> float:
        total = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / total if total else 1.0

    @property
    def accuracy(self) -> float:
        total = self.tp + self.fp + self.fn
        return self.tp / total if total else 1.0


def normalize(value: Any) -> str:
    if not isinstance(value, str):
        return repr(value)
    normalized = unicodedata.normalize("NFC", value)
    if normalized.startswith(("https://", "http://")):
        return normalized.strip()  # URL paths can be case-sensitive.
    return " ".join(normalized.casefold().split())


def identity(item: dict[str, Any]) -> str | None:
    # Keep facts bound to the correct job, school, repo or website section. Never
    # flatten unrelated items into a single bag of values.
    for keys in (
        ("id",),
        ("company", "position"),
        ("institution", "degree"),
        ("organization", "role"),
        ("name",),
        ("kind", "path", "reference", "url"),
        ("url",),
        ("label",),
    ):
        if keys[0] in item:
            return repr(tuple(normalize(item.get(k)) for k in keys))
    return None


Fact = tuple[tuple[str, ...], str, str]


def facts(value: Any, path: tuple[str, ...] = ()) -> Counter[Fact]:
    result: Counter[Fact] = Counter()
    if isinstance(value, dict):
        for key, child in value.items():
            result.update(facts(child, (*path, key)))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            key = identity(child) if isinstance(child, dict) else None
            suffix = (
                key
                if key is not None
                else (str(i) if isinstance(child, dict) else "[]")
            )
            result.update(facts(child, (*path, suffix)))
        if not value:
            result[(path, "list", "[]")] += 1
    else:
        result[(path, type(value).__name__, normalize(value))] += 1
    return result


def compare(expected: Any, actual: Any) -> Score:
    want, have = facts(expected), facts(actual)
    return Score(
        sum((want & have).values()),
        sum((have - want).values()),
        sum((want - have).values()),
    )


def compare_profiles(expected: dict[str, Any], actual: dict[str, Any]) -> Score:
    # Use AI-11's established field-level F1 (including its tolerant prose scoring).
    value = score_profile(expected, actual)
    return Score(value.tp, value.fp, value.fn)


def unsupported_count(reference: Any, actual: Any) -> int:
    # Deliberately stricter than accuracy: similarity cannot establish factual truth.
    return sum((facts(actual) - facts(reference)).values())


def compact(text: str) -> str:
    return re.sub(r"[^\w]+", "", normalize(text))


_RO_MONTHS = (
    "ian",
    "feb",
    "mar",
    "apr",
    "mai",
    "iun",
    "iul",
    "aug",
    "sept",
    "oct",
    "nov",
    "dec",
)


def appears_in_document(value: str, text: str, field: str) -> bool:
    """Fixture lexical corroboration, including the documented date normalization.

    This is not semantic entailment; the entity-bound golden check is also required.
    """
    source = compact(text)
    candidates = [value]
    if field in {"startDate", "endDate", "date"}:
        match = re.fullmatch(r"(\d{4})-(\d{2})", value)
        if match and 1 <= int(match[2]) <= 12:
            year, month = match[1], int(match[2])
            candidates += [
                f"{m} {year}"
                for m in (
                    calendar.month_abbr[month],
                    calendar.month_name[month],
                    _RO_MONTHS[month - 1],
                )
            ]
    if field == "links":
        candidates.append(re.sub(r"^https?://", "", value))
    return any(compact(v) and compact(v) in source for v in candidates)


def uncorroborated_document_facts(profile: dict[str, Any], text: str) -> int:
    count = 0

    def walk(value: Any, key: str = "") -> None:
        nonlocal count
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and not appears_in_document(value, text, key):
            count += 1
        # Boolean isCurrent is inferred from dates/Present; the golden check covers it.

    walk(profile)
    return count
