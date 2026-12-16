# Proofolio

AI platform that builds and hosts personal portfolio websites from a CV plus optional GitHub and LinkedIn data.
Published sites live at `username.ourdomain.com`.

Design: see the Confluence pages "System Architecture – Happy Flow" and "Task Planning and Delivery Plan".
Run the whole app locally with `make up` (or `python scripts/dev.py up`), then open http://localhost:5173. Needs only Docker; see `infra/README.md`. Set `GITHUB_TOKEN` in `.env` first if you want the GitHub field to work. `python scripts/dev.py smoke` checks the queues and buckets.

Run the CV worker end to end with `make demo-cv` (or `python scripts/dev.py demo-cv`). It uploads a sample CV, submits a queue message and prints the result from RustFS. The default fake LLM needs no API key.

Work is tracked in Jira (spaces FE, BE, AI, KAN). Read `docs/CONTRIBUTING.md` before your first pull request.

| Folder | Owner |
|---|---|
| `apps/frontend`, `packages/*`, `services/render-worker` | Frontend |
| `services/core-backend`, `services/website-service`, `infra/` | Backend |
| `services/cv-extraction`, `services/linkedin-extraction`, `services/github-analysis`, `services/_shared/python`, `tests/fixtures` | AI |
| `contracts/` | All three teams (every team must approve) |
