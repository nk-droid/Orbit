import json
import time
from contextlib import contextmanager
from orbit.reminders import database as base_database
from .config import LIMITS

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_trace (
  uid TEXT NOT NULL, seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, capability TEXT NOT NULL, op TEXT NOT NULL,
  args TEXT NOT NULL, effect TEXT NOT NULL, outcome TEXT NOT NULL, record TEXT, source TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS workflow_trace_owner ON workflow_trace(uid, at);
CREATE TABLE IF NOT EXISTS workflows (
  uid TEXT NOT NULL, id TEXT NOT NULL, slug TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL,
  private TEXT, deleted INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY(uid, id));
CREATE TABLE IF NOT EXISTS workflow_versions (
  uid TEXT NOT NULL, workflow_id TEXT NOT NULL, version INTEGER NOT NULL, definition TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY(uid, workflow_id, version));
CREATE TABLE IF NOT EXISTS workflow_drafts (
  uid TEXT NOT NULL, id TEXT NOT NULL, workflow_id TEXT, revision INTEGER NOT NULL, definition TEXT NOT NULL,
  trace_scope TEXT NOT NULL, suggestions TEXT NOT NULL, private TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY(uid, id));
CREATE TABLE IF NOT EXISTS workflow_runs (
  uid TEXT NOT NULL, id TEXT NOT NULL, workflow_id TEXT NOT NULL, version INTEGER NOT NULL, operation_id TEXT NOT NULL,
  status TEXT NOT NULL, reason TEXT, params TEXT NOT NULL, private TEXT, outputs TEXT NOT NULL, state TEXT NOT NULL,
  timezone TEXT NOT NULL, executed INTEGER NOT NULL DEFAULT 0, waiting_since REAL,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(uid, id), UNIQUE(uid, operation_id));
CREATE TABLE IF NOT EXISTS workflow_steps (
  uid TEXT NOT NULL, run_id TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
  data TEXT NOT NULL, error TEXT, updated_at REAL NOT NULL, PRIMARY KEY(uid, run_id, path));
CREATE TABLE IF NOT EXISTS workflow_ledger (
  uid TEXT NOT NULL, workflow_id TEXT NOT NULL, key TEXT NOT NULL, status TEXT NOT NULL, run_id TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY(uid, workflow_id, key));
CREATE TABLE IF NOT EXISTS workflow_documents (
  uid TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, path TEXT NOT NULL,
  created_at REAL NOT NULL, PRIMARY KEY(uid, id));
"""


@contextmanager
def database():
    with base_database() as db:
        db.executescript(SCHEMA)
        if "saved_via" not in {row[1] for row in db.execute("PRAGMA table_info(workflows)")}:
            db.execute("ALTER TABLE workflows ADD COLUMN saved_via TEXT")  # card, voice or typed (docs/features/confirmations.md)
        db.execute("DELETE FROM workflow_trace WHERE at < ?", (time.time() - LIMITS["traceWindowSeconds"],))
        db.execute("DELETE FROM workflow_drafts WHERE updated_at < ?", (time.time() - LIMITS["draftSeconds"],))
        yield db


def loads(value, default=None):
    return json.loads(value) if value else default
