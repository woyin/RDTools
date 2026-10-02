"""Isolated PostgreSQL logical backup and attachment restore drill.

Only creates and removes its own disposable container; accepts no database URL.
No application data, .env or production volumes are accessed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
import time
import uuid
from pathlib import Path


def docker(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["docker", *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True, timeout=120,
    ).stdout


def application_snapshot(name: str, database: str) -> dict:
    tables = docker("exec", name, "psql", "-U", "postgres", "-d", database, "-At", "-c",
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").decode().splitlines()
    rows = {}
    for table in tables:
        if not table.replace("_", "").isalnum():
            raise RuntimeError("Unsafe table name")
        raw = docker("exec", name, "psql", "-U", "postgres", "-d", database, "-At", "-c",
            f'SELECT row_to_json(t)::text FROM "{table}" t ORDER BY row_to_json(t)::text')
        normalized = sorted(json.dumps(json.loads(row), sort_keys=True, separators=(",", ":"))
                            for row in raw.decode().splitlines())
        data = "\n".join(normalized).encode()
        rows[table] = {"count": len(normalized), "sha256": hashlib.sha256(data).hexdigest()}
    schema = docker("exec", name, "psql", "-U", "postgres", "-d", database, "-At", "-c",
        "SELECT c.relname, con.conname, pg_get_constraintdef(con.oid) FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY 1,2")
    # PostgreSQL dump/reparse distributes this exact varchar-array cast over
    # each literal; normalize only that known equivalent representation.
    schema_text = schema.decode()
    schema_text = re.sub(
        r"\(\(ARRAY\[((?:'[^']*'::character varying)(?:, '[^']*'::character varying)*)\]\)::text\[\]\)",
        lambda match: "(ARRAY[" + ", ".join(f"({part})::text" for part in match[1].split(", ")) + "])",
        schema_text,
    )
    schema = schema_text.encode()
    indexes = docker("exec", name, "psql", "-U", "postgres", "-d", database, "-At", "-c",
        "SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1,2")
    revision = docker("exec", name, "psql", "-U", "postgres", "-d", database,
        "-At", "-c", "SELECT version_num FROM alembic_version").decode().strip()
    return {"migration_revision": revision, "tables": rows, "constraints_sha256": hashlib.sha256(schema).hexdigest(),
            "indexes_sha256": hashlib.sha256(indexes).hexdigest(), "constraints": schema.decode().splitlines()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--application-schema", action="store_true")
    args = parser.parse_args()
    name = f"rdtools-restore-drill-{uuid.uuid4().hex[:12]}"
    started = time.monotonic()
    try:
        docker("run", "-d", "--name", name, "--network", "none", "--tmpfs",
               "/var/lib/postgresql/data", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
               "postgres:17-alpine")
        for _ in range(60):
            try:
                docker("exec", name, "pg_isready", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("Disposable PostgreSQL did not become ready")
        sql = b"CREATE DATABASE source; CREATE DATABASE restored;"
        docker("exec", "-i", name, "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", data=sql)
        if args.application_schema:
            backend = Path(__file__).resolve().parent.parent
            options = ["run", "--rm", "--network", f"container:{name}",
                "--entrypoint", "python", "-v", f"{backend}:/candidate:ro", "-w", "/candidate",
                "-e", "PYTHONPATH=/candidate", "-e", "RDTOOLS_DOTENV_DISABLED=1",
                "-e", "RDTOOLS_DATABASE__URL=postgresql+asyncpg://postgres@127.0.0.1/source",
                "-e", "RDTOOLS_APP__ENVIRONMENT=development", "-e", "RDTOOLS_AI__STUB_RESPONSES=false",
                "rdtools-backend:latest"]
            docker(*options, "-m", "alembic", "upgrade", "head")
            docker(*options, "scripts/backup_restore_application_seed.py")
        fixture = b"""CREATE TABLE drill_items (id integer PRIMARY KEY, title text NOT NULL,
            hours numeric NOT NULL, depends_on integer REFERENCES drill_items(id));
            INSERT INTO drill_items VALUES (1, 'synthetic requirement', 2.5, NULL),
            (2, 'synthetic defect', 1.25, 1);"""
        if not args.application_schema:
            docker("exec", "-i", name, "psql", "-U", "postgres", "-d", "source",
                   "-v", "ON_ERROR_STOP=1", data=fixture)
        dump = docker("exec", name, "pg_dump", "-U", "postgres", "-d", "source",
                      "--format=custom", "--no-owner", "--no-acl")
        docker("exec", "-i", name, "pg_restore", "-U", "postgres", "-d", "restored",
               "--exit-on-error", "--no-owner", "--no-acl", data=dump)
        snapshot = None
        if args.application_schema:
            snapshot = application_snapshot(name, "source")
            restored_snapshot = application_snapshot(name, "restored")
            if snapshot != restored_snapshot:
                differences = [key for key in snapshot if snapshot[key] != restored_snapshot[key]]
                if "tables" in differences:
                    differences += [table for table in snapshot["tables"]
                                    if snapshot["tables"][table] != restored_snapshot["tables"].get(table)]
                if "constraints_sha256" in differences:
                    print(json.dumps({"constraint_diff_source": sorted(set(snapshot["constraints"]) - set(restored_snapshot["constraints"])),
                        "constraint_diff_restored": sorted(set(restored_snapshot["constraints"]) - set(snapshot["constraints"]))}), flush=True)
                raise RuntimeError(f"Restored application snapshot differs: {differences}")
            query = "SELECT count(*) FROM attachments a JOIN work_items w ON a.entity_id=w.id WHERE a.storage_path='delivery_artifacts/synthetic.txt' AND a.entity_type='work_item'"
        else:
            query = "SELECT id,title,hours,depends_on FROM drill_items ORDER BY id"
        original = docker("exec", name, "psql", "-U", "postgres", "-d", "source", "-At", "-c", query)
        restored = docker("exec", name, "psql", "-U", "postgres", "-d", "restored", "-At", "-c", query)
        if original != restored:
            raise RuntimeError("Restored synthetic rows differ")
        if args.application_schema:
            if restored.strip() != b"1":
                raise RuntimeError("Restored attachment reference is missing")
        else:
            constraints = docker("exec", name, "psql", "-U", "postgres", "-d", "restored",
                "-At", "-c", "SELECT count(*) FROM pg_constraint WHERE conrelid='drill_items'::regclass AND contype IN ('p','f')")
            if constraints.strip() != b"2":
                raise RuntimeError("Restored primary/foreign key constraints differ")
        with tempfile.TemporaryDirectory(prefix="rdtools-attachments-drill-") as directory:
            root = Path(directory)
            payload = b"synthetic attachment and immutable delivery evidence\n"
            archive = root / "uploads.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                entry = tarfile.TarInfo("delivery_artifacts/synthetic.txt")
                entry.size = len(payload)
                tar.addfile(entry, io.BytesIO(payload))
            with tarfile.open(archive) as tar:
                tar.extractall(root / "restored", filter="data")
            if (root / "restored/delivery_artifacts/synthetic.txt").read_bytes() != payload:
                raise RuntimeError("Restored attachment differs")
            print(json.dumps({"result": "pass", "database_rows": sum(row["count"] for row in snapshot["tables"].values()) if snapshot else 2,
                "database_backup_sha256": hashlib.sha256(dump).hexdigest(),
                "attachment_sha256": hashlib.sha256(payload).hexdigest(),
                "elapsed_seconds": round(time.monotonic() - started, 2),
                "scope": "application migrations and synthetic representative data" if args.application_schema else "synthetic PostgreSQL rows, foreign key and attachment bytes",
                "application_snapshot": snapshot,
                "limitations": "not a target-environment or production-data restore" if args.application_schema else "not an application-schema, target-environment or production-data restore"}, indent=2))
    finally:
        docker("rm", "-f", "-v", name)


if __name__ == "__main__":
    main()
