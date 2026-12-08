"""Manual run of the whole analysis for one public user, with the real GitHub API and model.

    GITHUB_TOKEN=... LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... \
        python services/github-analysis/examples/analyze_smoke.py <username>

Prints the result as JSON on stdout. It uses the model (costs a little) and reads public data.
"""

from __future__ import annotations

import json
import sys

from proofolio_llm import create_llm_client

from github_analysis import GitHubAnalyzer, GitHubClient, GitHubConfig


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    username = sys.argv[1]
    data = GitHubClient(GitHubConfig.from_env()).fetch_user(username)
    result = GitHubAnalyzer(create_llm_client()).analyze(
        data, job_id="smoke-job", task_id="smoke-task", username=username
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
