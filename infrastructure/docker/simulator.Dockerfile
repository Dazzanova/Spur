FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY apps/simulator/pyproject.toml apps/simulator/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY apps/simulator/src ./src
RUN uv sync --frozen --no-dev && useradd --create-home --uid 10001 simulator && chown -R simulator:simulator /app
USER simulator
EXPOSE 8080 9464
CMD ["uv", "run", "uvicorn", "simulator.main:app", "--host", "0.0.0.0", "--port", "8080"]
