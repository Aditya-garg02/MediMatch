# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg poppler-utils tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements-etl.txt /app/backend/
RUN python -m pip install -r /app/backend/requirements-etl.txt
RUN groupadd --gid 10001 medimatch \
    && useradd --uid 10001 --gid 10001 --no-create-home medimatch \
    && install -d -m 0700 -o medimatch -g medimatch /var/lib/medimatch/reports /var/lib/medimatch/etl

COPY backend/medimatch /app/backend/medimatch
COPY db/ /app/db/
COPY docs/openapi.yaml /app/docs/openapi.yaml

FROM base AS test
COPY backend/requirements-test.txt backend/pytest.ini /app/backend/
RUN python -m pip install -r /app/backend/requirements-test.txt
COPY backend/tests /app/backend/tests
USER medimatch
WORKDIR /app/backend
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
ENV MM_LOCAL_STORAGE=/var/lib/medimatch/reports
USER medimatch
EXPOSE 8000
CMD ["uvicorn", "medimatch.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM runtime AS directory-etl
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends osmium-tool \
    && rm -rf /var/lib/apt/lists/*
USER medimatch

FROM clamav/clamav:1.4 AS clamav-signatures

FROM runtime AS scanner-runtime
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends clamav \
    && rm -rf /var/lib/apt/lists/*
COPY --from=clamav-signatures --chown=10001:10001 /var/lib/clamav/ /var/lib/clamav/
USER medimatch

FROM runtime AS default
