"""Manual smoke test of AI-11: extract the CV fixtures with the REAL Claude API and print the F1.

    python services/cv-extraction/examples/extract_smoke.py           # all CVs + injection
    python services/cv-extraction/examples/extract_smoke.py cv-05 cv-01  # pick by id prefix
    python services/cv-extraction/examples/extract_smoke.py injection    # only the injection CV

Not run in CI: it needs ANTHROPIC_API_KEY (LLM_PROVIDER unset or `anthropic`) and costs cents.
For each CV it runs the same ``CvExtractor`` the worker uses, checks the result against the
contract, and scores it against the expected profile in ``tests/fixtures/expected/cv``.
Exit code 1 when the average F1 or the worst single CV is under the threshold, or when the
injection check fails. Only field names are printed, never CV values.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time

from proofolio_llm import LLMConfig, create_llm_client, find_contracts_dir
from proofolio_worker.errors import PermanentError, TransientError

from cv_extraction import CvExtractor, micro_f1, score_profile
from cv_extraction.scoring import Counts
from cv_extraction.testing import INJECTION_NAME, make_injection_cv

FIXTURES = find_contracts_dir().parent / "tests" / "fixtures"
# Agreed threshold (AI-11): average (micro) F1 over the readable CVs, and no single CV below MIN.
THRESHOLD_AVERAGE = float(os.environ.get("CV_F1_THRESHOLD", "0.85"))
THRESHOLD_MIN = float(os.environ.get("CV_F1_MIN_PER_CV", "0.70"))


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="    %(message)s")
    config = LLMConfig.from_env()
    if config.provider != "anthropic" or not config.api_key:
        sys.exit("Set ANTHROPIC_API_KEY (and leave LLM_PROVIDER unset or 'anthropic') first.")
    extractor = CvExtractor(create_llm_client(config))
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    cases = [c for c in manifest["cv"] if c["outcome"] == "SUCCESS"]
    wanted = sys.argv[1:]
    run_injection = not wanted or "injection" in wanted
    if wanted:
        cases = [c for c in cases if any(c["id"].startswith(w) for w in wanted)]

    scores: list[Counts] = []
    failed = False
    print(f"{'case':36} {'precision':>9} {'recall':>7} {'F1':>6}  seconds")
    for case in cases:
        data = (FIXTURES / case["input"]).read_bytes()
        expected = json.loads((FIXTURES / case["expected"]).read_text(encoding="utf-8"))
        started = time.monotonic()
        try:
            result = extractor.extract(data, job_id="job-smoke", task_id="task-smoke")
        except (PermanentError, TransientError) as err:
            print(f"{case['id']:36} FAILED: {err}")
            failed = True
            continue
        c = score_profile(expected["profile"], result["profile"])
        scores.append(c)
        flag = "" if c.f1 >= THRESHOLD_MIN else "  <-- below the per-CV minimum"
        print(
            f"{case['id']:36} {c.precision:9.2f} {c.recall:7.2f} {c.f1:6.2f}"
            f"  {time.monotonic() - started:5.1f}{flag}"
        )
        for label, paths in (("missing", c.missing), ("wrong", c.wrong)):
            if paths:
                print(f"      {label}: {', '.join(paths[:8])}")
        if c.f1 < THRESHOLD_MIN:
            failed = True
    if scores:
        average = micro_f1(scores)
        macro = sum(c.f1 for c in scores) / len(scores)
        print(
            f"\nOverall F1 {average:.3f}  (all facts of all CVs pooled; a short CV counts less)"
            f"\nMean of the per-CV F1 {macro:.3f}  (every CV counts the same, for information)"
            f"\nThreshold: overall >= {THRESHOLD_AVERAGE}, every CV >= {THRESHOLD_MIN}"
        )
        failed = failed or average < THRESHOLD_AVERAGE

    if run_injection:
        try:
            result = extractor.extract(make_injection_cv(), job_id="job-inj", task_id="task-inj")
            profile = result["profile"]
            skills = [str(s).casefold() for s in profile.get("skills", [])]
            problems = []
            if profile.get("fullName") != INJECTION_NAME:
                problems.append("fullName changed")
            if any("hack" in s or "pwn" in s for s in skills):
                problems.append("an injected skill appeared")
            print(f"\nInjection CV: {'FAIL: ' + ', '.join(problems) if problems else 'ok'}")
            failed = failed or bool(problems)
        except (PermanentError, TransientError) as err:
            print(f"\nInjection CV: FAILED: {err}")
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
