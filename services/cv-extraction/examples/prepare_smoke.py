"""Manual smoke test of AI-10: prepare a CV fixture, send it to the real Claude API, check it.

    python services/cv-extraction/examples/prepare_smoke.py                 # scanned PDF + a DOCX
    python services/cv-extraction/examples/prepare_smoke.py cv-07 cv-02     # pick by id prefix
    python services/cv-extraction/examples/prepare_smoke.py all             # every readable CV

Not run in CI: it needs ANTHROPIC_API_KEY (LLM_PROVIDER unset or `anthropic`) and costs cents.
Each case runs `prepare_cv`, then one real call with the `cv-result` schema, then compares the
name, e-mail, companies and schools with the fixture's expected profile. Exit code 1 on any FAIL.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from proofolio_llm import LLMConfig, create_llm_client, find_contracts_dir, load_schema
from proofolio_worker.errors import PermanentError, TransientError

from cv_extraction import prepare_cv

FIXTURES = find_contracts_dir().parent / "tests" / "fixtures"
DEFAULT = ("cv-07", "cv-02")  # scanned PDF (no text layer), DOCX
PROMPT = (
    "Extract the professional profile from the attached CV. Use only what the CV says. "
    "Set the envelope fields to: schemaVersion 1, jobId 'job-smoke', taskId 'task-smoke', "
    "sourceType 'CV'."
)
SYSTEM = "You extract structured data from CVs. Never invent facts."


def check(result: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    got, want = result["profile"], expected["profile"]
    problems: list[str] = []
    if got.get("fullName", "").casefold() != want["fullName"].casefold():
        problems.append(f"fullName {got.get('fullName')!r} != {want['fullName']!r}")
    if (got.get("email") or "").casefold() != (want.get("email") or "").casefold():
        problems.append(f"email {got.get('email')!r} != {want.get('email')!r}")
    for key, field in (("workExperience", "company"), ("education", "institution")):
        have = {str(x.get(field, "")).casefold() for x in got.get(key, [])}
        for item in want.get(key, []):
            if str(item[field]).casefold() not in have:
                problems.append(f"{key}: missing {item[field]!r}")
    return problems


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="    %(message)s")
    config = LLMConfig.from_env()
    if config.provider != "anthropic" or not config.api_key:
        sys.exit("Set ANTHROPIC_API_KEY (and leave LLM_PROVIDER unset or 'anthropic') first.")
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    cases = [c for c in manifest["cv"] if c["outcome"] == "SUCCESS"]
    wanted = sys.argv[1:] or list(DEFAULT)
    if wanted != ["all"]:
        cases = [c for c in cases if any(c["id"].startswith(w) for w in wanted)]
    if not cases:
        sys.exit("No fixture matches. Use an id prefix such as cv-07, or 'all'.")
    llm = create_llm_client(config)
    schema = load_schema("extraction/cv-result")
    failed = 0
    for case in cases:
        path = FIXTURES / case["input"]
        print(f"== {case['id']} ({path.suffix}, model {config.model_for('extraction')})")
        try:
            prepared = prepare_cv(path.read_bytes(), path.name)
            print(
                f"   prepared as {prepared.kind}, {prepared.media_type}, {len(prepared.data)} bytes"
            )
            result = llm.generate_json(
                PROMPT, schema, [prepared.to_document(path.name)], "extraction", system=SYSTEM
            )
            expected = json.loads((FIXTURES / case["expected"]).read_text(encoding="utf-8"))
            problems = check(result, expected)
        except (PermanentError, TransientError) as err:
            failed += 1
            print(f"FAIL {case['id']}: {type(err).__name__} {err}")
            continue
        if problems:
            failed += 1
            print(f"FAIL {case['id']}: " + "; ".join(problems))
        else:
            print(f"PASS {case['id']}: name, e-mail, companies and schools match the fixture")
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
