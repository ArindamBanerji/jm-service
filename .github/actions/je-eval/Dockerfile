FROM python:3.11-slim

RUN pip install --no-cache-dir requests
COPY run.py /app/run.py
ENTRYPOINT ["python", "/app/run.py"]
