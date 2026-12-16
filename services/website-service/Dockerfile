FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CONTRACTS_DIR=/app/contracts \
    TEMPLATE_REGISTRY_PATH=/app/packages/templates/registry.json \
    WEBSITE_SERVICE_PORT=8000

COPY services/_shared/python/pyproject.toml ./shared/pyproject.toml
COPY services/_shared/python/proofolio_contracts/ ./shared/proofolio_contracts/
COPY services/_shared/python/proofolio_db/ ./shared/proofolio_db/
COPY services/_shared/python/proofolio_http_auth/ ./shared/proofolio_http_auth/
COPY services/_shared/python/proofolio_llm/ ./shared/proofolio_llm/
COPY services/_shared/python/proofolio_outbox/ ./shared/proofolio_outbox/
COPY services/_shared/python/proofolio_templates/ ./shared/proofolio_templates/
COPY services/_shared/python/proofolio_worker/ ./shared/proofolio_worker/
COPY contracts/schemas/ ./contracts/schemas/
COPY packages/templates/ ./packages/templates/
COPY services/website-service/pyproject.toml ./website/pyproject.toml
COPY services/website-service/src/ ./website/src/
COPY services/website-service/website_generator/ ./website/website_generator/
COPY services/website-service/alembic.ini ./alembic/alembic.ini
COPY services/website-service/migrations/ ./alembic/migrations/
RUN pip install --no-cache-dir ./shared ./website
RUN python -c "from proofolio_templates import load_registry; load_registry()"

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "website_service"]
