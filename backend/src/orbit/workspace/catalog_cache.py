"""Per-connection tool catalog cache (10 minutes). Invalidated on reconnect, relabel, disconnect or a schema mismatch."""
import time
TTL = 600
_catalogs = {}
def get(uid, connection_id, service):
    hit = _catalogs.get((uid, connection_id, service))
    return hit[1] if hit and time.time() - hit[0] < TTL else None
def put(uid, connection_id, service, tools): _catalogs[(uid, connection_id, service)] = (time.time(), tools)
def invalidate(uid, connection_id=None):
    for key in [key for key in _catalogs if key[0] == uid and (connection_id is None or key[1] == connection_id)]: _catalogs.pop(key, None)
