# Public service includes read-only registry verification and wallet signature recovery.
FROM node:24-bookworm-slim AS web
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM node:24-bookworm-slim AS wallet
WORKDIR /wallet
COPY package*.json ./
RUN npm ci --omit=dev --ignore-scripts

FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY --from=wallet /usr/local/bin/node /usr/local/bin/node
COPY --from=wallet /wallet/node_modules /app/node_modules
COPY scripts/chain.mjs scripts/wallet.mjs /app/scripts/
COPY frontend/public/registry-artifact.json /app/frontend/public/registry-artifact.json
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --create-home vault
COPY backend/ /app/backend/
COPY --from=web /build/dist /app/frontend/dist
USER vault
ENV ENVIRONMENT=production PYTHONUNBUFFERED=1
EXPOSE 10000
CMD ["sh","-c","exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-10000} --limit-concurrency 16"]
