"""Compare actual Claude extraction with the golden fixtures (requires an API key).

Uses the AI-11 scoring utility, installed separately for development only.
This script makes paid API calls and does not run in automated tests.
"""

from __future__ import annotations

import json
import sys

from cv_extraction import micro_f1, score_profile
from proofolio_contracts.models import ErrorCode
from proofolio_llm import LLMConfig, create_llm_client, find_contracts_dir
from proofolio_worker import PermanentError, TransientError

from linkedin_extraction import LinkedInExtractor


def main() -> None:
    config = LLMConfig.from_env()
    if config.provider != "anthropic" or not config.api_key:
        sys.exit("Set ANTHROPIC_API_KEY and use LLM_PROVIDER=anthropic.")
    fixtures = find_contracts_dir().parent / "tests" / "fixtures"
    manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
    extractor = LinkedInExtractor(create_llm_client(config))
    failed = False
    scores = []
    for case in manifest["linkedin"]:
        try:
            result = extractor.extract(
                (fixtures / case["input"]).read_bytes(), job_id="job-smoke", task_id="task-smoke"
            )
        except PermanentError as err:
            ok = case["outcome"] == "FAILED" and err.code is ErrorCode.SOURCE_UNREADABLE
            print(f"{case['id']}: {'PASS' if ok else 'FAIL'} ({err.code.value})")
            failed |= not ok
            continue
        except TransientError:
            print(f"{case['id']}: FAIL (transient provider failure)")
            failed = True
            continue
        if case["outcome"] != "SUCCESS":
            print(f"{case['id']}: FAIL (unsupported PDF was accepted)")
            failed = True
            continue
        expected = json.loads((fixtures / case["expected"]).read_text(encoding="utf-8"))
        score = score_profile(expected["profile"], result["profile"])
        scores.append(score)
        print(f"{case['id']}: F1={score.f1:.3f}")
        for label, paths in (("missing", score.missing), ("wrong", score.wrong)):
            if paths:
                print(f"  {label}: {', '.join(paths)}")
        # Report all golden differences without inventing fields to force a match.
        failed |= score.f1 != 1.0
    if scores:
        print(f"Overall F1: {micro_f1(scores):.3f}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
