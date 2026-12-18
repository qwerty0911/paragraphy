# 1. Base stage with Python and uv
FROM python:3.14-slim AS base

# Install uv binary from official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Enable bytecode compilation & copy mode
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ENV PYTHONUNBUFFERED=1

# Copy workspace configuration and package definitions first for layer caching
COPY pyproject.toml ./
COPY uv.lock* ./
COPY backend/pyproject.toml ./backend/
COPY agent/pyproject.toml ./agent/
COPY shared/pyproject.toml ./shared/

# Install dependencies (without installing workspace project packages yet)
RUN uv sync --no-install-workspace --package backend

# Copy source codes
COPY backend ./backend
COPY agent ./agent
COPY shared ./shared

# Final sync to install workspace projects in editable mode
RUN uv sync --package backend

# Ensure virtualenv binaries are prioritized in PATH
ENV PATH="/app/.venv/bin:$PATH"

# 2. Development stage (with auto-reload)
FROM base AS development
WORKDIR /app/backend
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "/app/backend", "--reload-dir", "/app/agent", "--reload-dir", "/app/shared"]

# 3. Production stage (multi-worker)
FROM base AS production
# 문제 데이터는 이미지에 포함한다(개발 환경처럼 볼륨으로 마운트하지 않음).
COPY essay_problems /app/essay_problems
# DATABASE_URL 은 backend/.env 에서 받는다(Supabase 등). 시작 시 Alembic upgrade head 자동 실행.
ENV PROBLEM_PATH=/app/essay_problems
RUN mkdir -p /app/agent/chroma_data
WORKDIR /app/backend
EXPOSE 8000
# 배포 정보 (CD가 build arg로 넣는다. GET /version 으로 확인). 값이 바뀌어도 이 아래만 다시 만든다.
ARG APP_VERSION=""
ARG GIT_COMMIT=""
ARG BUILD_TIME=""
ENV APP_VERSION=$APP_VERSION GIT_COMMIT=$GIT_COMMIT BUILD_TIME=$BUILD_TIME
# The lifespan scheduler must run in only one process to avoid duplicate weekly emails.
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
