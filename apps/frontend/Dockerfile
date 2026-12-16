# Frontend dev server for the local Compose stack. Build from the repository root:
#   docker build -f apps/frontend/Dockerfile -t proofolio-frontend .
#
# It runs `vite` (not a production build) because the "Continue with demo account" button
# only exists in dev builds. Local use only; this image is not deployed anywhere.
#
# The tree mirrors the repository layout: the app reaches into packages/ and contracts/ with
# relative paths (templates, example fixtures, the shared renderer).
FROM node:22-bookworm-slim
WORKDIR /src

COPY packages/contract-types-ts/ packages/contract-types-ts/
COPY packages/site-renderer/package.json packages/site-renderer/package-lock.json packages/site-renderer/
RUN npm ci --prefix packages/site-renderer --no-audit --no-fund
COPY packages/site-renderer/ packages/site-renderer/
RUN npm run build --prefix packages/site-renderer

COPY packages/templates/ packages/templates/
COPY contracts/examples/ contracts/examples/
COPY apps/frontend/package.json apps/frontend/package-lock.json apps/frontend/
RUN npm ci --prefix apps/frontend --no-audit --no-fund
COPY apps/frontend/ apps/frontend/

WORKDIR /src/apps/frontend
ENV VITE_API_BASE_URL=http://localhost:8000
EXPOSE 5173
# Port 5173 is fixed: the Core Backend only accepts browser calls from FRONTEND_URL.
CMD ["npx", "vite", "--host", "0.0.0.0", "--port", "5173", "--strictPort"]
