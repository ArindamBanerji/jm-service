# Extend the same released JM image used on Railway, including its migration entrypoint.
ARG JM_BASE_IMAGE
FROM ${JM_BASE_IMAGE}
WORKDIR /app
COPY sdk/ /tmp/jm-sdk/
RUN pip install --no-cache-dir /tmp/jm-sdk
COPY experiments/cdk/appointment_contract.py experiments/cdk/__init__.py experiments/cdk/serve.py experiments/cdk/live_adapter.py ./experiments/cdk/
RUN grep -q 'uvicorn combined_app:app' docker-entrypoint.sh \
    && sed -i 's/uvicorn combined_app:app/uvicorn experiments.cdk.serve:app/' docker-entrypoint.sh
