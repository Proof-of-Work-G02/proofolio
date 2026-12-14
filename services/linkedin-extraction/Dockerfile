FROM python:3.12-slim AS build
WORKDIR /build
RUN python -m venv /opt/worker
COPY services/_shared/docker/constraints.txt ./
COPY services/_shared/python/pyproject.toml ./shared/
COPY services/_shared/python/proofolio_contracts ./shared/proofolio_contracts
COPY services/_shared/python/proofolio_llm ./shared/proofolio_llm
COPY services/_shared/python/proofolio_worker ./shared/proofolio_worker
COPY services/linkedin-extraction/pyproject.toml ./service/
COPY services/linkedin-extraction/src ./service/src
RUN /opt/worker/bin/pip install --no-cache-dir setuptools==80.9.0 wheel==0.45.1 \
    && /opt/worker/bin/pip install --no-cache-dir --no-build-isolation -c constraints.txt ./shared ./service \
    && /opt/worker/bin/pip check

FROM python:3.12-slim
WORKDIR /app
ENV PATH="/opt/worker/bin:$PATH" CONTRACTS_DIR=/app/contracts \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /opt/worker /opt/worker
COPY contracts/schemas ./contracts/schemas
COPY contracts/examples ./contracts/examples
COPY services/_shared/docker/healthcheck.py ./
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s \
    CMD ["python", "healthcheck.py", "SQS_QUEUE_URL_LINKEDIN_EXTRACTION"]
CMD ["python", "-m", "linkedin_extraction"]
