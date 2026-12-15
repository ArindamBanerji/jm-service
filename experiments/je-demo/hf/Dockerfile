FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY experiments/je-demo/hf/frontend/package*.json ./
RUN npm ci
COPY experiments/je-demo/hf/frontend/ ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY experiments/je-demo/hf/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY sdk /tmp/jm-sdk
RUN pip install --no-cache-dir /tmp/jm-sdk
COPY synthetic_clinical_200.json exp_rgi_compounding_results.json ./
COPY experiments/je-demo/ ./experiments/je-demo/
COPY --from=frontend /build/frontend/dist/ /app/experiments/je-demo/hf/frontend/dist/
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app:app --app-dir /app/experiments/je-demo/hf --host 0.0.0.0 --port ${PORT:-7860}"]
