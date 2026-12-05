"""Manual smoke test of the real Claude API (AI-9). Not run in CI: it needs a key and costs cents.

    python services/_shared/python/examples/llm_smoke.py                # cv-result + website-draft
    python services/_shared/python/examples/llm_smoke.py cv-result     # only one of them

Needs ANTHROPIC_API_KEY in the environment (and LLM_PROVIDER unset or `anthropic`).
Each case is one real call with made-up fixture data (Alex Popescu). The script prints one
line per case, with the token usage and estimated cost from the client's logs, and exits 1
if any case failed.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

from proofolio_llm import Document, LLMConfig, create_llm_client, find_contracts_dir, load_schema
from proofolio_worker.errors import PermanentError, TransientError

ROOT = find_contracts_dir().parent


def cv_case() -> tuple[str, dict[str, Any], list[Document], str, str]:
    pdf = ROOT / "tests/fixtures/cv/cv-01-alex-popescu.pdf"
    return (
        "Extract the professional profile from the attached CV. Use only what the CV says.",
        load_schema("extraction/cv-result"),
        [Document(pdf.read_bytes(), name=pdf.name)],
        "extraction",
        "You extract structured data from CVs. Never invent facts.",
    )


def website_case() -> tuple[str, dict[str, Any], list[Document], str, str]:
    profile = ROOT / "tests/fixtures/profiles/unified-profile.json"
    return (
        "Write the portfolio website draft for this person, using template id 'classic'. "
        "Use only facts from the attached profile.",
        load_schema("website/website-draft"),
        [Document(profile.read_bytes(), "text/plain", profile.name)],
        "generation",
        "You write personal portfolio websites as structured JSON. Never invent facts.",
    )


CASES: dict[str, Callable[[], tuple[str, dict[str, Any], list[Document], str, str]]] = {
    "cv-result": cv_case,
    "website-draft": website_case,
}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="    %(message)s")
    config = LLMConfig.from_env()
    if config.provider != "anthropic" or not config.api_key:
        sys.exit("Set ANTHROPIC_API_KEY (and leave LLM_PROVIDER unset or 'anthropic') first.")
    names = sys.argv[1:] or list(CASES)
    unknown = [n for n in names if n not in CASES]
    if unknown:
        sys.exit(f"Unknown case {unknown}. Choose from: {', '.join(CASES)}")
    llm = create_llm_client(config)
    failed = 0
    for name in names:
        prompt, schema, documents, role, system = CASES[name]()
        print(f"== {name} ({role}, model {config.model_for(role)})")  # type: ignore[arg-type]
        try:
            result = llm.generate_json(
                prompt,
                schema,
                documents,
                role,
                system=system,  # type: ignore[arg-type]
            )
            print(f"PASS {name}: schema-valid, top-level keys: {', '.join(sorted(result))}")
        except PermanentError as err:
            failed += 1
            print(f"FAIL {name}: PermanentError {err}")
        except TransientError as err:
            failed += 1
            print(f"FAIL {name}: TransientError {err}")
    print(f"\n{len(names) - failed}/{len(names)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
