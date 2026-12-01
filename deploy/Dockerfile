# CRSW web deposit service. Built from the repo root:
#   docker build -f deploy/Dockerfile -t crsw-deposit-web .
# No credentials are baked in; they arrive via environment at run time.
FROM python:3.12-slim

# The release this image was built from (the git tag), shown in the page
# header and /health. Compose passes it from the shell's CRSW_VERSION;
# the runbook's upgrade line sets it with `git describe --tags`.
ARG CRSW_VERSION=unknown
ENV CRSW_VERSION=$CRSW_VERSION \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# rasterio (promoter/extents.py) carries its own GDAL but expects the
# system's XML parser, which the slim image leaves out.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 app
WORKDIR /app

# Install deps first so source edits do not invalidate the layer.
COPY pyproject.toml ./
COPY crsw_deposit ./crsw_deposit
COPY crsw_web ./crsw_web
COPY promoter ./promoter
RUN pip install --no-cache-dir ".[web]"

USER app
EXPOSE 8000
# No temp dirs, no volumes: request bodies stream through to Ceph.
# --no-access-log: uvicorn's access line would carry the browser's address
# (from X-Forwarded-For) and the query string, so a search's words. The
# nginx sidecar writes the one access line, without either (nginx.conf).
CMD ["uvicorn", "--factory", "crsw_web.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", \
     "--forwarded-allow-ips", "*", "--workers", "2", \
     "--limit-concurrency", "64", "--timeout-keep-alive", "5", \
     "--no-access-log"]
