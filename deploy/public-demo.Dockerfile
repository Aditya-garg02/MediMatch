# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV MEDIMATCH_STANDALONE=1 NEXT_TELEMETRY_DISABLED=1 \
    MEDIMATCH_API_ORIGIN=http://127.0.0.1:8000
RUN npm run build

FROM postgres:17-bookworm AS public-demo
USER root
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-17-postgis-3 python3 python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=web /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN python3 -m venv /opt/mm-venv && /opt/mm-venv/bin/pip install --no-cache-dir -r backend/requirements.txt
ENV PATH=/opt/mm-venv/bin:/usr/lib/postgresql/17/bin:$PATH \
    PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PGDATA=/opt/medimatch-db MM_DATABASE_URL=postgresql:///medimatch?user=postgres&host=/tmp \
    MM_LOCAL_STORAGE=/tmp/medimatch-demo-reports MM_DATABASE_POOL_SIZE=2 \
    MM_PUBLIC_DEMO=true MM_SYNTHETIC_ONLY=true MEDIMATCH_SYNTHETIC_ONLY=true MEDIMATCH_PUBLIC_DEMO=true \
    NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=10000 HOSTNAME=0.0.0.0
COPY backend/medimatch /app/backend/medimatch
COPY db/ /app/db/
COPY docs/openapi.yaml /app/docs/openapi.yaml
COPY deploy/public_demo.py /app/deploy/public_demo.py
COPY --from=web --chown=postgres:postgres /web/.next/standalone /app/web/
COPY --from=web --chown=postgres:postgres /web/.next/static /app/web/.next/static/
COPY --from=web --chown=postgres:postgres /web/public /app/web/public/
RUN install -d -m 0700 -o postgres -g postgres "$PGDATA"
USER postgres

# These files contain only allowlisted public directory tables. Load the snapshot
# during build so every free-host restart begins with the same complete directory.
RUN --mount=type=bind,source=data,target=/seed,ro \
    python -c 'import hashlib,json,pathlib; p=pathlib.Path("/seed/public-directory.dump"); m=json.loads(p.with_suffix(".json").read_text()); assert hashlib.file_digest(p.open("rb"),"sha256").hexdigest()==m["sha256"]' \
    && initdb --pgdata="$PGDATA" --auth-local=trust --auth-host=reject --encoding=UTF8 --no-locale \
    && printf '\nlisten_addresses = %s\nunix_socket_directories = %s\nshared_buffers = 24MB\nwork_mem = 1MB\nmaintenance_work_mem = 32MB\nmax_connections = 12\njit = off\n' "''" "'/tmp'" >> "$PGDATA/postgresql.conf" \
    && pg_ctl -D "$PGDATA" -l /tmp/medimatch-postgres-build.log -w start \
    && createdb -h /tmp medimatch \
    && python -m medimatch.migrate \
    && pg_restore --host=/tmp --dbname=medimatch --data-only --exit-on-error --single-transaction --no-owner --no-acl /seed/public-directory.dump \
    && vacuumdb --host=/tmp --dbname=medimatch --analyze-only \
    && pg_ctl -D "$PGDATA" -m fast -w stop

EXPOSE 10000
ENTRYPOINT ["python", "/app/deploy/public_demo.py"]
