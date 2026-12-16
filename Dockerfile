FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install . && useradd --create-home appuser

COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini ./

USER appuser
HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD python -m sell_bot --healthcheck || exit 1
CMD ["python", "-m", "sell_bot"]
