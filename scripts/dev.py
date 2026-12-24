#!/usr/bin/env python3
"""Local development helper (KAN-8). Works the same on Windows, macOS and Linux.

    python scripts/dev.py up       start the whole app: infrastructure, migrations, Core Backend, Website
                                   Service, CV and LinkedIn workers (plus the GitHub worker when GITHUB_TOKEN is set),
                                   render worker, site hosting and the frontend
    python scripts/dev.py up-infra start only Postgres, ElasticMQ, S3 (RustFS); create buckets; run migrations
                                   (run the services yourself from the host)
    python scripts/dev.py up --skip-migrations  infrastructure only, no migrations (used by CI)
    python scripts/dev.py smoke    prove every queue, DLQ and bucket works
    python scripts/dev.py demo-cv  run the containerized CV worker on a sample PDF and print its result
    python scripts/dev.py down     stop the stack (data is kept)
    python scripts/dev.py reset    stop, delete all data, start again
    python scripts/dev.py migrate  run database migrations (Core first, then Website Service)
    python scripts/dev.py migrate-down  roll back both histories to base (Website first; drops data)
    python scripts/dev.py ps|logs  show containers / follow logs

  Contracts (KAN-7), no Docker needed, Node 20+:
    python scripts/dev.py contracts-setup     install the tooling (npm ci + Python venv), once
    python scripts/dev.py contracts-validate  every schema compiles, valid examples pass, invalid ones fail
    python scripts/dev.py contracts-types     regenerate TypeScript and Python types (commit the result)
    python scripts/dev.py contracts-check     validate + generated types up to date + types smoke test
    python scripts/dev.py contracts-breaking  breaking-change check against origin/main

  CI (KAN-9):
    python scripts/dev.py test                contracts and Core Backend checks
    python scripts/dev.py migration-test      PostgreSQL migration and integrity tests
    python scripts/dev.py backend-test        Backend service lint, type checks and tests
    python scripts/dev.py frontend-test       frontend lint, tests, app and Storybook builds
    python scripts/dev.py render-worker-test  render worker lint, type check, tests (golden, HMAC, parity) and build (FE-33)
                                              (add `smoke` after `up` for the compose-smoke check)
    python scripts/dev.py worker-test         proofolio_worker and proofolio_llm lint, type checks and unit tests (AI-7, AI-9)
    python scripts/dev.py cv-extraction-test  CV extraction service lint, type checks and unit tests (AI-10)
    python scripts/dev.py linkedin-extraction-test  LinkedIn extraction service lint, type checks and unit tests (AI-12)
    python scripts/dev.py github-analysis-test  GitHub analysis service lint, type checks and unit tests (AI-13)
    python scripts/dev.py worker-integration  proofolio_worker against the running stack (after `up`)
    python scripts/dev.py fixtures-validate   AI test fixtures: schemas, manifest, inputs, no real personal data (AI-8)
    python scripts/dev.py eval                 AI-17 quality and safety report (fake by default)
    python scripts/dev.py eval --provider anthropic  opt-in real-model evaluation (paid)

Uses .env when it exists, otherwise .env.example. Commands run with PYTHONUTF8=1; set it yourself when
you start pytest directly on Windows. DB commands need the Python 3.12 backend environment.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# The tools this script starts read UTF-8 files; Windows would otherwise use its code page.
os.environ.setdefault("PYTHONUTF8", "1")

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "infra" / "compose" / "docker-compose.yml"
INFRA_SERVICES = ["postgres", "elasticmq", "s3"]
# `up` starts these. The profiles are named explicitly because Compose does not enable the
# profile of a dependency (hosting-init, hosting-origin) by itself.
APP_PROFILES = ["--profile", "ai", "--profile", "hosting"]
APP_SERVICES = [
    *INFRA_SERVICES,
    "cv-extraction",
    "linkedin-extraction",
    "render-worker",
    "hosting",
    "core-backend",
    "website-service",
    "frontend",
]
# The GitHub worker refuses to start without GITHUB_TOKEN, so `up` adds it only when one is set.
GITHUB_WORKER = "github-analysis"
# Services of `up` that read from the queues.
QUEUE_CONSUMERS = ["cv-extraction", "linkedin-extraction", GITHUB_WORKER, "core-backend", "website-service"]
CONTRACT_TOOLING = ROOT / "contracts" / "tooling"

# Migration histories, in the order they must run: websites has foreign keys to Core tables.
MIGRATION_DIRS = [
    ROOT / "services" / "core-backend",
    ROOT / "services" / "website-service",
]


def env_file() -> Path:
    local = ROOT / ".env"
    return local if local.exists() else ROOT / ".env.example"


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def compose(*args: str, check: bool = True) -> int:
    path = env_file()
    cmd = ["docker", "compose", "--env-file", str(path), "-f", str(COMPOSE_FILE), *args]
    env = {**os.environ, "PROOFOLIO_ENV_FILE": str(path)}
    print("+ " + " ".join(cmd[2:]), flush=True)
    code = subprocess.call(cmd, env=env)
    if check and code != 0:
        sys.exit(code)
    return code


def require_docker() -> None:
    if shutil.which("docker") is None:
        sys.exit(
            "Docker is not installed or not on PATH. Install Docker Desktop first."
        )
    if (
        subprocess.call(
            ["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        != 0
    ):
        sys.exit(
            "Docker is installed but not running. Start Docker Desktop and try again."
        )


def cmd_up() -> None:
    """The whole app in Compose. Migrations run as one-shot services (migrate-core, migrate-website)."""
    print(f"Using {env_file().name}")
    values = {**read_env(env_file()), **os.environ}
    if values.get("LLM_PROVIDER", "fake") == "anthropic" and not values.get("ANTHROPIC_API_KEY"):
        sys.exit("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY. Set it, or use LLM_PROVIDER=fake.")
    github_enabled = bool(values.get("GITHUB_TOKEN"))
    services = [*APP_SERVICES, GITHUB_WORKER] if github_enabled else APP_SERVICES
    compose(*APP_PROFILES, "up", "-d", "--build", "--wait", *services)
    http_port = values.get("HOSTING_HTTP_PORT", "80")
    site_suffix = "" if http_port == "80" else f":{http_port}"
    print(
        "\nThe app is up.\n"
        "  App            http://localhost:5173   (press \"Continue with demo account\")\n"
        "  Core Backend   http://localhost:8000/health\n"
        "  Website Svc    http://localhost:8001/health\n"
        f"  Published site http://<slug>.localtest.me{site_suffix}\n"
        f"  LLM provider   {values.get('LLM_PROVIDER', 'fake')}"
        + ("  (every CV gives the same canned profile)" if values.get("LLM_PROVIDER", "fake") == "fake" else "")
        + (
            ""
            if github_enabled
            else "\n  GitHub         not started: set GITHUB_TOKEN in .env to use the GitHub field."
            "\n                 Without it, leave that field empty or the job waits for the GitHub worker."
        )
        + "\nStop: make down   Reset all data: make reset   Infrastructure only: make up-infra"
    )


def cmd_up_infra(*, migrate_database: bool = True) -> None:
    print(f"Using {env_file().name}")
    compose("up", "-d", "--build", "--wait", *INFRA_SERVICES)
    compose("run", "--rm", "--build", "init")
    if migrate_database:
        migrate("upgrade", "head")
    env = read_env(env_file())
    print(
        "\nStack is up.\n"
        f"  Postgres       localhost:{env.get('POSTGRES_PORT', '5432')}  (db {env.get('POSTGRES_DB', 'proofolio')})\n"
        f"  SQS            http://localhost:{env.get('SQS_PORT', '9324')}\n"
        f"  S3 (RustFS)    http://localhost:{env.get('S3_PORT', '9000')}   console: http://localhost:{env.get('S3_CONSOLE_PORT', '9001')}/rustfs/console/index.html\n"
        "Next: python scripts/dev.py smoke"
    )


def migrate(direction: str, target: str) -> None:
    env = {**read_env(env_file()), **os.environ}
    services = MIGRATION_DIRS if direction == "upgrade" else reversed(MIGRATION_DIRS)
    for service in services:
        print(f"{service.name}: {direction} {target}", flush=True)
        code = subprocess.call(
            [sys.executable, "-m", "alembic", direction, target], cwd=service, env=env
        )
        if code != 0:
            sys.exit(code)


def cmd_migration_test() -> None:
    if not os.environ.get("TEST_DATABASE_URL"):
        sys.exit(
            "Set TEST_DATABASE_URL to a PostgreSQL maintenance URL with CREATEDB privileges."
        )
    run([sys.executable, "-m", "pytest", "migration_tests"], cwd=MIGRATION_DIRS[0])


def cmd_smoke() -> None:
    # The app's queue consumers would take the smoke test's messages before it can read
    # them back, so they are stopped while it runs.
    running = running_services()
    paused = [name for name in QUEUE_CONSUMERS if name in running]
    if paused:
        compose("stop", *paused)
    try:
        code = compose("run", "--rm", "--build", "smoke", check=False)
    finally:
        if paused:
            compose("start", *paused)
    sys.exit(code)


def running_services() -> set[str]:
    path = env_file()
    cmd = ["docker", "compose", "--env-file", str(path), "-f", str(COMPOSE_FILE),
           "--profile", "*", "ps", "--services", "--status", "running"]
    env = {**os.environ, "PROOFOLIO_ENV_FILE": str(path)}
    return set(subprocess.check_output(cmd, env=env, text=True).split())


def cmd_demo_cv() -> None:
    compose("up", "-d", "--build", "--wait", "cv-extraction")
    sample = ROOT / "tests" / "fixtures" / "cv" / "cv-01-alex-popescu.pdf"
    script = ROOT / "scripts" / "demo_cv.py"
    compose(
        "run", "--rm", "--no-deps", "-T",
        "-v", f"{sample}:/demo/cv.pdf:ro",
        "-v", f"{script}:/demo/demo_cv.py:ro",
        "cv-extraction", "python", "/demo/demo_cv.py",
    )


def cmd_down() -> None:
    compose("--profile", "*", "down", "--remove-orphans")


def cmd_reset() -> None:
    compose("--profile", "*", "down", "--volumes", "--remove-orphans")
    cmd_up()


def run(cmd: list[str], cwd: Path = CONTRACT_TOOLING) -> None:
    print("+ " + " ".join(cmd), flush=True)
    code = subprocess.call(
        cmd, cwd=cwd, shell=sys.platform == "win32" and cmd[0] == "npm"
    )
    if code != 0:
        sys.exit(code)


def node(script: str, *args: str) -> None:
    if not (CONTRACT_TOOLING / "node_modules").exists():
        sys.exit(
            "Contract tooling is not installed. Run: python scripts/dev.py contracts-setup"
        )
    run(["node", script, *args])


def cmd_contracts_setup() -> None:
    run(["npm", "ci", "--no-audit", "--no-fund"])
    venv = CONTRACT_TOOLING / ".venv"
    if not venv.exists():
        run([sys.executable, "-m", "venv", str(venv)])
    py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run([str(py), "-m", "pip", "install", "-q", "-r", "requirements.txt"])


def cmd_contracts_check() -> None:
    node("validate.mjs")
    node("generate-types.mjs", "--check")
    node("test-types.mjs")


def cmd_test() -> None:
    cmd_contracts_check()
    node("breaking-check.mjs")
    cmd_backend_test()
    cmd_worker_test()


def cmd_backend_test() -> None:
    for service in MIGRATION_DIRS:
        run([sys.executable, "-m", "ruff", "check", "."], cwd=service)
        run([sys.executable, "-m", "mypy"], cwd=service)
    shared = ROOT / "services" / "_shared" / "python"
    run([sys.executable, "-m", "ruff", "check", "proofolio_db"], cwd=shared)
    run([sys.executable, "-m", "mypy", "proofolio_db"], cwd=shared)
    run([sys.executable, "-m", "pytest"], cwd=MIGRATION_DIRS[0])
    run([sys.executable, "-m", "pytest"], cwd=MIGRATION_DIRS[1])


def cmd_worker_test() -> None:
    shared = ROOT / "services" / "_shared" / "python"
    run([sys.executable, "-m", "ruff", "check", "."], cwd=shared)
    run([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=shared)
    run([sys.executable, "-m", "mypy"], cwd=shared)
    run([sys.executable, "-m", "pytest"], cwd=shared)


def cmd_cv_extraction_test() -> None:
    service = ROOT / "services" / "cv-extraction"
    run([sys.executable, "-m", "ruff", "check", "."], cwd=service)
    run([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=service)
    run([sys.executable, "-m", "mypy"], cwd=service)
    run([sys.executable, "-m", "pytest"], cwd=service)


def cmd_linkedin_extraction_test() -> None:
    service = ROOT / "services" / "linkedin-extraction"
    run([sys.executable, "-m", "ruff", "check", "."], cwd=service)
    run([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=service)
    run([sys.executable, "-m", "mypy"], cwd=service)
    run([sys.executable, "-m", "pytest"], cwd=service)


def cmd_github_analysis_test() -> None:
    service = ROOT / "services" / "github-analysis"
    run([sys.executable, "-m", "ruff", "check", "."], cwd=service)
    run([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=service)
    run([sys.executable, "-m", "mypy"], cwd=service)
    run([sys.executable, "-m", "pytest"], cwd=service)


def cmd_worker_integration() -> None:
    shared = ROOT / "services" / "_shared" / "python"
    run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "integration",
            "tests/test_integration.py",
        ],
        cwd=shared,
    )


def cmd_fixtures_validate() -> None:
    run([sys.executable, str(ROOT / "tests" / "fixtures" / "validate_fixtures.py")])


def cmd_eval() -> None:
    run([sys.executable, "-m", "scripts.evaluation", *sys.argv[2:]], cwd=ROOT)


def cmd_frontend_test() -> None:
    app = ROOT / "apps" / "frontend"
    if not (app / "node_modules").exists():
        sys.exit(
            "Frontend dependencies are not installed. Run: npm ci (in apps/frontend)"
        )
    # The preview page (FE-30) imports the renderer's dist/.
    renderer = ROOT / "packages" / "site-renderer"
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=renderer)
    run(["npm", "run", "build"], cwd=renderer)
    for script in ("lint", "test", "test:storybook", "build", "build-storybook"):
        run(["npm", "run", script], cwd=app)


def cmd_render_worker_test() -> None:
    renderer = ROOT / "packages" / "site-renderer"
    worker = ROOT / "services" / "render-worker"
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=renderer)
    run(["npm", "run", "build"], cwd=renderer)
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=worker)
    for script in ("lint", "typecheck", "test", "build"):
        run(["npm", "run", script], cwd=worker)


COMMANDS = {
    "up": cmd_up,
    "up-infra": cmd_up_infra,
    "down": cmd_down,
    "smoke": cmd_smoke,
    "demo-cv": cmd_demo_cv,
    "reset": cmd_reset,
    "migrate": lambda: migrate("upgrade", "head"),
    "migrate-down": lambda: migrate("downgrade", "base"),
    "migration-test": cmd_migration_test,
    "ps": lambda: compose("ps", "-a"),
    "logs": lambda: compose("logs", "-f", "--tail", "100"),
    "contracts-setup": cmd_contracts_setup,
    "contracts-validate": lambda: node("validate.mjs"),
    "contracts-types": lambda: node("generate-types.mjs"),
    "contracts-check": cmd_contracts_check,
    "contracts-breaking": lambda: node("breaking-check.mjs", *sys.argv[2:]),
    "test": cmd_test,
    "backend-test": cmd_backend_test,
    "worker-test": cmd_worker_test,
    "cv-extraction-test": cmd_cv_extraction_test,
    "linkedin-extraction-test": cmd_linkedin_extraction_test,
    "github-analysis-test": cmd_github_analysis_test,
    "worker-integration": cmd_worker_integration,
    "fixtures-validate": cmd_fixtures_validate,
    "eval": cmd_eval,
    "frontend-test": cmd_frontend_test,
    "render-worker-test": cmd_render_worker_test,
}
DOCKER_COMMANDS = {"up", "up-infra", "down", "smoke", "reset", "ps", "logs", "demo-cv"}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    if sys.argv[1] in DOCKER_COMMANDS:
        require_docker()
    if sys.argv[1:] == ["up", "--skip-migrations"]:
        cmd_up_infra(migrate_database=False)
        return
    COMMANDS[sys.argv[1]]()


if __name__ == "__main__":
    main()
