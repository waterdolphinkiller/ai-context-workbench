FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CONTEXTFORGE_DB=/data/workbench.db

WORKDIR /app

COPY pyproject.toml README.md LICENSE llms.txt ./
COPY contextforge ./contextforge
COPY apps ./apps
COPY examples ./examples

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir . \
    && mkdir -p /data \
    && useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app /data

USER appuser

EXPOSE 8765

CMD ["contextforge", "serve", "--host", "0.0.0.0", "--port", "8765"]
