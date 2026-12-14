# Render worker (FE-33). Build from the repository root:
#   docker build -f services/render-worker/Dockerfile -t proofolio-render-worker .
#
# One image, two entry points:
#   AWS Lambda (default CMD): the Lambda runtime calls services/render-worker/dist/lambda.handler.
#   Docker Compose: the entrypoint is overridden with `node services/render-worker/dist/server.mjs`.
#
# The image mirrors the repository layout under /var/task, so the worker finds
# packages/templates and contracts/schemas the same way it does in a checkout.

# The AWS Lambda Node base image. Docker Hub mirror: amazon/aws-lambda-nodejs:22.
ARG LAMBDA_BASE_IMAGE=public.ecr.aws/lambda/nodejs:22

FROM node:22-bookworm-slim AS build
WORKDIR /src

# Renderer first: the worker depends on it through file:../../packages/site-renderer.
COPY packages/contract-types-ts/ packages/contract-types-ts/
COPY packages/site-renderer/package.json packages/site-renderer/package-lock.json packages/site-renderer/
RUN npm ci --prefix packages/site-renderer --no-audit --no-fund
COPY packages/site-renderer/ packages/site-renderer/
RUN npm run build --prefix packages/site-renderer

COPY services/render-worker/package.json services/render-worker/package-lock.json services/render-worker/
RUN npm ci --prefix services/render-worker --no-audit --no-fund
COPY services/render-worker/ services/render-worker/
RUN npm run build --prefix services/render-worker

FROM ${LAMBDA_BASE_IMAGE}
ENV NODE_ENV=production
WORKDIR ${LAMBDA_TASK_ROOT}

COPY contracts/schemas/ contracts/schemas/
COPY packages/templates/ packages/templates/
COPY --from=build /src/services/render-worker/package.json services/render-worker/package.json
COPY --from=build /src/services/render-worker/dist/ services/render-worker/dist/

CMD ["services/render-worker/dist/lambda.handler"]
