from hashlib import sha256
import os
from pathlib import Path
import sys

import psycopg

from .core import ROOT


MIGRATIONS = (
    "phase-1-schema.sql", "phase-3-migration.sql", "phase-3-catalog.sql", "phase-5-migration.sql",
    "locality-name-search.sql", "demo-symptom-example.sql", "directory-specialties.sql", "symptom-patterns.sql",
    "directory-quality.sql", "assessment-v2.sql", "osm-full-tags.sql", "osm-healthcare-kinds.sql", "osm-locality-spatial.sql",
)
LOCK_ID = 6315843948


def migration_sql(path: Path) -> tuple[str, str]:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    significant = [i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("--")]
    if (not significant or lines[significant[0]].strip().upper() != "BEGIN;"
            or lines[significant[-1]].strip().upper() != "COMMIT;"):
        raise ValueError(f"Migration must have a single transaction wrapper: {path.name}")
    for i in significant[1:-1]:
        if lines[i].strip().upper() in {"BEGIN;", "COMMIT;", "ROLLBACK;"}:
            raise ValueError(f"Unexpected transaction control inside {path.name}")
    return "\n".join(lines[significant[0] + 1:significant[-1]]), sha256(source.encode("utf-8")).hexdigest()


def apply_migrations(dsn: str) -> list[str]:
    applied = []
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=None, application_name="medimatch-migrate") as db:
        db.execute("SET search_path TO public")
        db.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            ledger_exists = db.execute("SELECT to_regclass('public.medimatch_migrations')").fetchone()[0]
            already_initialized = db.execute("SELECT to_regclass('public.users')").fetchone()[0]
            if already_initialized and not ledger_exists:
                raise ValueError("This database has a manually initialized schema. Use its existing migration process.")
            db.execute(
                """CREATE TABLE IF NOT EXISTS medimatch_migrations (
                   version text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())""",
            )
            previous = dict(db.execute("SELECT version,sha256 FROM medimatch_migrations").fetchall())
            if set(previous) - set(MIGRATIONS):
                raise ValueError("The database contains migrations newer than this image.")
            if set(previous) != set(MIGRATIONS[:len(previous)]):
                raise ValueError("The migration ledger is missing an earlier version.")
            for name in MIGRATIONS:
                statement, fingerprint = migration_sql(ROOT / "db" / name)
                if name in previous:
                    if previous[name] != fingerprint:
                        raise ValueError(f"An applied migration changed on disk: {name}")
                    continue
                with db.transaction():
                    db.execute(statement)
                    db.execute("INSERT INTO medimatch_migrations (version,sha256) VALUES (%s,%s)", (name, fingerprint))
                applied.append(name)
            from .patterns import RULES, identifier, source_url
            from .decision_support import LAB_PATTERNS
            with db.transaction():
                for rule in RULES:
                    url = source_url(rule)
                    db.execute(
                        """INSERT INTO conditions(id,code_system,code,catalog_version,display_name,default_specialty_code,source_url,review_status)
                           VALUES (%s,'ICD-10',%s,'patterns-2',%s,%s,%s,'draft') ON CONFLICT (id) DO NOTHING""",
                        (identifier(rule["icd"]), rule["icd"], rule["condition"], rule["specialty"], url))
                for code, name, route, _, url in LAB_PATTERNS.values():
                    db.execute(
                        """INSERT INTO conditions(id,code_system,code,catalog_version,display_name,default_specialty_code,source_url,review_status)
                           VALUES (%s,'ICD-10',%s,'patterns-2',%s,%s,%s,'draft') ON CONFLICT (id) DO NOTHING""",
                        (identifier(code), code, name, route, url))
        finally:
            db.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied


def main() -> int:
    dsn = os.getenv("MM_DATABASE_URL")
    if not dsn:
        print("Set MM_DATABASE_URL before applying migrations.", file=sys.stderr)
        return 1
    try:
        applied = apply_migrations(dsn)
    except (ValueError, OSError) as error:
        print(f"Migration stopped: {error}", file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"Migration stopped ({type(error).__name__}). Check database connectivity, permissions, and schema.", file=sys.stderr)
        return 1
    print("Applied: " + ", ".join(applied) if applied else "Database schema is current.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
