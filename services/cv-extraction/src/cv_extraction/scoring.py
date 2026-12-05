"""Field-level F1 between an expected profile and the one the model produced (AI-11).

How it counts, in plain words. Every piece of information in a profile is a "fact":
``fullName = Alex``, one skill, the ``startDate`` of one job, one technology of one project...

* A fact in both profiles is a **true positive** (right).
* A fact only in the output is a **false positive** (invented or wrong).
* A fact only in the expected profile is a **false negative** (missed).

``precision = tp / (tp + fp)``, ``recall = tp / (tp + fn)``, ``F1 = 2pr / (p + r)``.
A wrong value counts twice (one false positive and one missed fact), which is what we want.

Items of a list (jobs, schools, projects...) are first paired with the expected item that looks
most alike (by company / institution / name), so a small wording difference in the job title does
not throw away the whole job. Long free text (``summary``, ``description``) matches when it is at
least ``TEXT_SIMILARITY`` similar, because a correct answer may be worded slightly differently.
Everything else (names, dates, e-mail, skills...) has to match exactly, ignoring case and spaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

TEXT_SIMILARITY = 0.8  # free text counts as equal at or above this
PAIR_SIMILARITY = 0.6  # two list items are "the same item" at or above this

FREE_TEXT = {"summary", "description", "headline"}
SCALAR_LISTS = {"links", "skills", "technologies"}
# list of objects -> the fields that identify one item
ITEM_LISTS: dict[str, tuple[str, ...]] = {
    "workExperience": ("company", "position"),
    "education": ("institution", "degree"),
    "projects": ("name",),
    "certifications": ("name",),
    "languages": ("name",),
    "volunteering": ("organization", "role"),
    "awards": ("name",),
}


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    missing: list[str] = field(default_factory=list)  # field paths only, never values
    wrong: list[str] = field(default_factory=list)

    def add(self, other: Counts) -> None:
        self.tp += other.tp
        self.fp += other.fp
        self.fn += other.fn
        self.missing += other.missing
        self.wrong += other.wrong

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def _similar(a: Any, b: Any) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _same(name: str, a: Any, b: Any) -> bool:
    if name in FREE_TEXT:
        return _similar(a, b) >= TEXT_SIMILARITY
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return _norm(a) == _norm(b)


def _score_scalar(path: str, name: str, exp: Any, act: Any) -> Counts:
    c = Counts()
    if exp is None and act is None:
        return c
    if exp is None:
        c.fp, c.wrong = 1, [path]
    elif act is None:
        c.fn, c.missing = 1, [path]
    elif _same(name, exp, act):
        c.tp = 1
    else:
        c.fp, c.fn, c.wrong = 1, 1, [path]
    return c


def _score_scalar_list(path: str, exp: list[Any], act: list[Any]) -> Counts:
    want = {_norm(x): x for x in exp}
    have = {_norm(x) for x in act}
    c = Counts(tp=len(want.keys() & have), fn=len(want.keys() - have), fp=len(have - want.keys()))
    if c.fn:
        c.missing = [path]
    if c.fp:
        c.wrong = [path]
    return c


def _score_object(path: str, exp: dict[str, Any], act: dict[str, Any]) -> Counts:
    c = Counts()
    for name in sorted(exp.keys() | act.keys()):
        e, a = exp.get(name), act.get(name)
        sub = f"{path}.{name}"
        if name in SCALAR_LISTS:
            c.add(_score_scalar_list(sub, e or [], a or []))
        else:
            c.add(_score_scalar(sub, name, e, a))
    return c


def _identity(item: dict[str, Any], keys: tuple[str, ...]) -> str:
    return " ".join(str(item.get(k, "")) for k in keys)


def _score_items(path: str, keys: tuple[str, ...], exp: list[Any], act: list[Any]) -> Counts:
    pairs = sorted(
        (
            (_similar(_identity(e, keys), _identity(a, keys)), i, j)
            for i, e in enumerate(exp)
            for j, a in enumerate(act)
        ),
        reverse=True,
    )
    used_e: set[int] = set()
    used_a: set[int] = set()
    c = Counts()
    for ratio, i, j in pairs:
        if ratio < PAIR_SIMILARITY or i in used_e or j in used_a:
            continue
        used_e.add(i)
        used_a.add(j)
        c.add(_score_object(f"{path}[{i}]", exp[i], act[j]))
    for i, e in enumerate(exp):
        if i not in used_e:
            n = _score_object(f"{path}[{i}]", e, {})
            c.add(Counts(fn=n.fn + n.tp + n.fp, missing=[f"{path}[{i}] (whole item)"]))
    for j, a in enumerate(act):
        if j not in used_a:
            n = _score_object(f"{path}[?]", {}, a)
            c.add(Counts(fp=n.fp + n.tp + n.fn, wrong=[f"{path}[{j}] (extra item)"]))
    return c


def score_profile(expected: dict[str, Any], actual: dict[str, Any]) -> Counts:
    """Compare two ``profile`` objects (not the whole result: the ids are not scored)."""
    c = Counts()
    for name in sorted(expected.keys() | actual.keys()):
        e, a = expected.get(name), actual.get(name)
        if name in ITEM_LISTS:
            c.add(_score_items(name, ITEM_LISTS[name], e or [], a or []))
        elif name in SCALAR_LISTS:
            c.add(_score_scalar_list(name, e or [], a or []))
        else:
            c.add(_score_scalar(name, name, e, a))
    return c


def micro_f1(cases: list[Counts]) -> float:
    """Overall F1: the counts of all CVs are added up first, then F1 is computed once.

    A long CV with many facts weighs more than a short one, so this is not the plain mean of
    the per-CV F1 values (that is the macro average).
    """
    total = Counts()
    for case in cases:
        total.add(case)
    return total.f1
