# Orbit GPU Cloud control plane: one image, one port.
# FastAPI serves the REST API under /api and the built Vite app from web/dist.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Runtime dependencies only (pyproject lists the same five pins).
RUN pip install --no-cache-dir \
    "fastapi>=0.115" \
    "uvicorn[standard]>=0.30" \
    "pydantic>=2.7" \
    "pydantic-settings>=2.3" \
    "httpx>=0.27" \
    "PyYAML>=6.0"

COPY backend ./backend
COPY config ./config
COPY web/dist ./web/dist
COPY pyproject.toml ./

RUN useradd --system --create-home orbit \
    && mkdir -p /app/data \
    && chown -R orbit:orbit /app
USER orbit

EXPOSE 8600
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8600"]
