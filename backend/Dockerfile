FROM ghcr.io/astral-sh/uv:0.11.26 AS uv
FROM python:3.12-slim

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
# The lidar group (numpy, laspy, py3dtiles) is used by the worker's import job.
RUN uv sync --locked --no-dev --group lidar --no-install-project

ENV PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
COPY backend/twin_api ./twin_api
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY contracts/examples/project.json /app/contracts/examples/project.json

CMD ["uvicorn", "twin_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
