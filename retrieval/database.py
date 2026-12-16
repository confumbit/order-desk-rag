"""Read-only Aiven connection for the local retrieval snapshot."""

import os
from pathlib import Path
from urllib.parse import urlsplit

# Match the installed Windows libpq used for Aiven certificate verification.
if os.name == "nt" and Path(r"C:\Program Files\PostgreSQL\16\bin\libpq.dll").exists():
    os.environ.setdefault("PSYCOPG_IMPL", "python")
    os.environ["PATH"] = r"C:\Program Files\PostgreSQL\16\bin;" + os.environ["PATH"]

import psycopg

ROOT = Path(__file__).resolve().parents[1]


def connect():
    """Connect with verified TLS and make autocommit statements read-only by default."""
    env = dict(line.strip().split("=", 1) for line in
               (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()
               if "=" in line and not line.lstrip().startswith("#"))
    uri = env["DATABASE_URL"].strip().strip("\"'")
    host = urlsplit(uri).hostname
    if not host or not host.endswith(".aivencloud.com"):
        raise ValueError("Expected Aiven host")
    try:
        db = psycopg.connect(uri, sslmode="verify-full", host=host,
                             sslrootcert=str(ROOT / "ca.pem"),
                             connect_timeout=12, autocommit=True)
        try:
            db.execute("SET default_transaction_read_only TO true")
        except Exception:
            db.close()
            raise
        return db
    except psycopg.Error as exc:
        reason = next((s for s in ("certificate verify failed", "does not match",
                       "could not translate", "failed to resolve", "timeout",
                       "password authentication failed", "connection refused",
                       "root certificate", "getaddrinfo", "permission denied")
                       if s in str(exc).lower()), "connection unavailable")
        raise RuntimeError(reason) from None
