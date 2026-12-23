FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY setup.py MANIFEST.in README.md ./
COPY src ./src
RUN pip install ".[web,files]"

# Run as a normal user. /data holds .env written by Settings, config.json and uploads.
RUN useradd --create-home --uid 1000 app && mkdir -p /data/uploads && chown -R app /data
USER app
WORKDIR /data
ENV UPLOAD_DIR=/data/uploads

EXPOSE 8000
# /healthz answers without a session or an API call. The check sends the first
# ALLOWED_HOSTS name as Host, so it works when that is set to a public name.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, sys, urllib.request; host = os.getenv('ALLOWED_HOSTS', 'localhost').split(',')[0].strip() or 'localhost'; request = urllib.request.Request('http://127.0.0.1:8000/healthz', headers={'Host': host}); sys.exit(0 if urllib.request.urlopen(request, timeout=4).status == 200 else 1)"]
# 0.0.0.0 is inside the container. Who can reach it from outside is decided by the
# published port: publish it as 127.0.0.1:8000:8000 (see docs/deployment.md).
# One worker: chat histories and settings live in the server process.
CMD ["uvicorn", "deepseek_wrapper.web:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
