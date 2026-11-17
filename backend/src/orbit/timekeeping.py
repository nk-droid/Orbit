"""Orbit's persisted timestamp format: UTC RFC 3339 with three millisecond digits."""
from datetime import datetime, timezone


def utc_timestamp(value: datetime | str) -> str:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A stored timestamp must include an offset.")
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def canonical_reminder(value: dict) -> dict:
    return {**value, **{key: utc_timestamp(value[key]) for key in ("dueAt", "createdAt", "updatedAt") if key in value}}


def migrate_reminder_timestamps(db):
    """Atomic, one-time representation migration; preserve revisions and receipt hashes."""
    db.execute("CREATE TABLE IF NOT EXISTS orbit_migrations (name TEXT PRIMARY KEY)")
    name = "reminder_utc_milliseconds_v1"
    if db.execute("SELECT 1 FROM orbit_migrations WHERE name=?", (name,)).fetchone():
        return
    import json
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute("SELECT 1 FROM orbit_migrations WHERE name=?", (name,)).fetchone():
            for row in db.execute("SELECT uid,id,due_at,created_at,updated_at FROM reminders").fetchall():
                db.execute("UPDATE reminders SET due_at=?,created_at=?,updated_at=? WHERE uid=? AND id=?",
                           (utc_timestamp(row["due_at"]), utc_timestamp(row["created_at"]), utc_timestamp(row["updated_at"]), row["uid"], row["id"]))
            for row in db.execute("SELECT uid,operation_id,response FROM reminder_operations").fetchall():
                result = json.loads(row["response"])
                if isinstance(result.get("reminder"), dict):
                    result["reminder"] = canonical_reminder(result["reminder"])
                    db.execute("UPDATE reminder_operations SET response=? WHERE uid=? AND operation_id=?", (json.dumps(result), row["uid"], row["operation_id"]))
            db.execute("INSERT INTO orbit_migrations VALUES (?)", (name,))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
