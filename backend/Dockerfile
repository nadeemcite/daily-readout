# Readout API (FastAPI). Serves JSON + media only; the nightly edition job (Phonon audio, git commits)
# runs on the host from backend/.venv, so this image needs neither ptts nor ffmpeg.
FROM python:3.14-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY readout ./readout
RUN uv sync --frozen --no-dev

FROM python:3.14-slim-bookworm
RUN groupadd -g 1001 app && useradd -u 1001 -g 1001 -M -d /app app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY readout ./readout
COPY config.yaml topics.yaml ./
COPY content ./content
COPY templates ./templates
COPY static ./static
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1001:1001
EXPOSE 8441
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8441'), timeout=4)"
CMD ["sh", "-c", "exec uvicorn readout.app:app --host 127.0.0.1 --port ${PORT:-8441} --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-server-header"]
