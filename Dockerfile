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
# One worker: chat histories and settings live in the server process.
CMD ["uvicorn", "deepseek_wrapper.web:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
