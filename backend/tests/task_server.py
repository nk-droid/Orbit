"""Test-only launcher: the real Orbit app on a local port, with `Bearer test-<uid>` standing in for Firebase tokens.

Used by frontends/web/scripts/check-tasks-live.mjs to run the web task store against the real backend.
Never import this from product code: it replaces account verification.
"""
import os
import sys
import tempfile
from fastapi import HTTPException, Request
import uvicorn
from orbit.accounts import Account, current_account

def main(port: int):
    directory = tempfile.mkdtemp(prefix="orbit-task-live-")
    os.environ["ORBIT_DB_PATH"] = os.path.join(directory, "orbit.sqlite3")
    os.environ["ORBIT_BROWSER_DIR"] = os.path.join(directory, "browser")
    os.environ["ORBIT_DOCUMENTS_DIR"] = os.path.join(directory, "documents")
    os.environ["ORBIT_WORKFLOW_TICK_SECONDS"] = "0"
    from orbit.main import app
    def identity(request: Request):
        token = request.headers.get("authorization", "")
        if not token.startswith("Bearer test-"):
            raise HTTPException(401, "Sign in to Orbit again.")
        return Account(uid=token.removeprefix("Bearer test-"), email="live@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

if __name__ == "__main__":
    main(int(sys.argv[1]))
