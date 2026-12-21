FROM node:22-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM node:22-slim AS brain-build
WORKDIR /app/jm-frontend
COPY jm-frontend/package.json jm-frontend/package-lock.json ./
RUN npm ci
COPY jm-frontend/ ./
RUN npm run build

FROM python:3.11-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 \
       libgobject-2.0-0 libffi-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY hosted/common/ /tmp/dakshineshwari-common/
RUN pip install --no-cache-dir /tmp/dakshineshwari-common
COPY hosted/pyproject.toml hosted/alembic.ini ./hosted/
COPY hosted/jm_hosted/ ./hosted/jm_hosted/
COPY hosted/migrations/ ./hosted/migrations/
RUN pip install --no-cache-dir ./hosted \
    && pip check

# Copy application and migration packages
COPY *.py ./
COPY label_health/ label_health/
COPY safety/ safety/
COPY db/ db/
COPY backend/static/dlj_client.py backend/static/dlj_client.py
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
COPY --from=brain-build /app/jm-frontend/dist ./jm-frontend/dist
COPY docker-entrypoint.sh ./
RUN mkdir -p /data && chmod +x docker-entrypoint.sh

# SQLite data will be stored in a volume
ENV JM_DB_PATH=/data/jm_tenants.db
ENV LS_CONFIG_PATH=/data/ls_config.json

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s \
  CMD python -c "import os, urllib.request; path = '/jm/health' if os.getenv('JM_HOSTED_ENABLED') == 'true' else '/v1/health'; urllib.request.urlopen('http://' + os.getenv('JM_HEALTH_HOST', 'localhost') + ':' + os.getenv('PORT', '8000') + path, timeout=2)" || exit 1

ENTRYPOINT ["./docker-entrypoint.sh"]
