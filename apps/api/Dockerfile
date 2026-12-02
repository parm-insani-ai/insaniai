# Mardana API and agent worker (same image, different command).
# NOT YET BUILT OR RUN by the author: no Docker daemon was available. See docs/OPERATIONS.md.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY insani_api ./insani_api

RUN useradd --create-home --uid 10001 insani && mkdir -p /app/uploads && chown insani /app/uploads
USER insani

EXPOSE 8000
# API: apply migrations, then serve. Worker: override with
#   python -m insani_api.workers.runner
CMD ["sh", "-c", "alembic upgrade head && uvicorn insani_api.main:app --host 0.0.0.0 --port 8000"]
