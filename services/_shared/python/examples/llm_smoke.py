"""Manual smoke test of the real Claude API (AI-9). Not run in CI: it needs a key and costs cents.

    ANTHROPIC_API_KEY=... python services/_shared/python/examples/llm_smoke.py [path/to/cv.pdf]

Reads a fixture CV by default and prints the extracted name, token usage and estimated cost.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from proofolio_llm import Document, LLMConfig, create_llm_client, find_contracts_dir, load_schema


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = LLMConfig.from_env()
    if config.provider != "anthropic" or not config.api_key:
        sys.exit("Set LLM_PROVIDER=anthropic (default) and ANTHROPIC_API_KEY first.")
    default = find_contracts_dir().parent / "tests/fixtures/cv/cv-01-alex-popescu.pdf"
    pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else default
    result = create_llm_client(config).generate_json(
        "Extract the professional profile from the attached CV. Use only what the CV says.",
        load_schema("extraction/cv-result"),
        documents=[Document(pdf.read_bytes(), name=pdf.name)],
        model_role="extraction",
        system="You extract structured data from CVs. Never invent facts.",
    )
    print("OK, schema-valid. Name:", result.get("profile", {}).get("fullName"))


if __name__ == "__main__":
    main()
