FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY apps/backend/pyproject.toml apps/backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY apps/backend/src ./src
COPY apps/backend/migrations ./migrations
COPY apps/backend/alembic.ini ./alembic.ini
RUN uv sync --frozen --no-dev && useradd --create-home --uid 10001 spur && chown -R spur:spur /app
USER spur
EXPOSE 8000 9464
CMD ["uv", "run", "uvicorn", "spur.main:app", "--host", "0.0.0.0", "--port", "8000"]
