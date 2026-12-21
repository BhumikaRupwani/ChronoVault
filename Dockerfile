# Public demonstration only: local EVM nodes and wallet tools are not included.
FROM node:24-bookworm-slim AS web
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --create-home vault
COPY backend/ /app/backend/
COPY --from=web /build/dist /app/frontend/dist
USER vault
ENV ENVIRONMENT=production PYTHONUNBUFFERED=1
EXPOSE 10000
CMD ["sh","-c","exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-10000} --limit-concurrency 16"]
