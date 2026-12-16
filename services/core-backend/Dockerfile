FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CONTRACTS_SCHEMA_DIR=/app/contracts/schemas \
    TEMPLATE_REGISTRY_PATH=/app/packages/templates/registry.json

COPY services/_shared/python/pyproject.toml ./shared/pyproject.toml
COPY services/_shared/python/proofolio_contracts/ ./shared/proofolio_contracts/
COPY services/_shared/python/proofolio_db/ ./shared/proofolio_db/
COPY services/_shared/python/proofolio_http_auth/ ./shared/proofolio_http_auth/
COPY services/_shared/python/proofolio_outbox/ ./shared/proofolio_outbox/
COPY services/_shared/python/proofolio_templates/ ./shared/proofolio_templates/
COPY contracts/schemas/ ./contracts/schemas/
COPY packages/templates/ ./packages/templates/
COPY services/core-backend/pyproject.toml ./core/pyproject.toml
COPY services/core-backend/src/ ./core/src/
COPY services/core-backend/alembic.ini ./alembic/alembic.ini
COPY services/core-backend/migrations/ ./alembic/migrations/
RUN pip install --no-cache-dir ./shared ./core
# Fail the build on a bad registry and record the bundled template versions.
RUN python -m core_backend.templates > template-versions.txt && cat template-versions.txt

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "core_backend"]
