"""Manual run against the real GitHub API for one public user (costs rate-limit quota only).

    GITHUB_TOKEN=... python services/github-analysis/examples/fetch_smoke.py <username>

Prints counts, never file contents and never the token.
"""

from __future__ import annotations

import sys

from github_analysis import GitHubClient, GitHubConfig


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    data = GitHubClient(GitHubConfig.from_env()).fetch_user(sys.argv[1])
    print(f"user {data.profile.login}: {data.profile.public_repos} public repositories")
    print(f"fetched {len(data.repositories)}, left out {data.skipped_repositories}")
    for r in data.repositories:
        print(
            f"- {r.name}: lang={r.primary_language} languages={len(r.languages)} "
            f"topics={len(r.topics)} readme={'yes' if r.readme else 'no'} files={sorted(r.files)}"
        )


if __name__ == "__main__":
    main()
