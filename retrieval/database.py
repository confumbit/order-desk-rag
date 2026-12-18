"""Separate read-only Aiven logins for retrieval and analytics."""

import os
from pathlib import Path
from urllib.parse import urlsplit

# Match the installed Windows libpq used for Aiven certificate verification.
if os.name == "nt" and Path(r"C:\Program Files\PostgreSQL\16\bin\libpq.dll").exists():
    os.environ.setdefault("PSYCOPG_IMPL", "python")
    os.environ["PATH"] = r"C:\Program Files\PostgreSQL\16\bin;" + os.environ["PATH"]

import psycopg

ROOT = Path(__file__).resolve().parents[1]


def setting(key):
    uri = os.environ.get(key, "").strip()
    if not uri and (ROOT / ".env").is_file():
        env = dict(line.strip().split("=", 1) for line in
                   (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()
                   if "=" in line and not line.lstrip().startswith("#"))
        uri = env.get(key, "").strip().strip("\"'")
    return uri


def _database_url(key):
    uri = setting(key)
    if not uri:
        raise RuntimeError(f"Missing {key}")
    return uri


def connect(purpose="retrieval"):
    """Use the dedicated login for this tool. Never fall back to the import account."""
    if purpose not in ("retrieval", "analytics"):
        raise ValueError("Unknown database purpose")
    role = f"rag_{purpose}"
    uri = _database_url(f"{role.upper()}_DATABASE_URL")
    try:
        parsed = urlsplit(uri)
        host = parsed.hostname
    except ValueError:
        raise ValueError("Invalid database configuration") from None
    if not host or not host.endswith(".aivencloud.com"):
        raise ValueError("Expected Aiven host")
    if parsed.username != role:
        raise ValueError("Unexpected database login")
    try:
        db = psycopg.connect(uri, sslmode="verify-full", host=host,
                             sslrootcert=os.environ.get("PGSSLROOTCERT") or str(ROOT / "ca.pem"),
                             connect_timeout=12, autocommit=True)
        try:
            login, user, mode = db.execute(
                "SELECT session_user, current_user, current_setting('transaction_read_only')"
            ).fetchone()
            if login != role or user != role or mode != "on":
                raise RuntimeError("Expected a restricted read-only session")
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
