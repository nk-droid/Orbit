"""Risk tiers per tool and per `method` (spec §5.3) and the private-to-public guard (§8.2). Tiers only go up at run time."""
import time
from .config import POLICY
from .store import database
ORDER = {"read": 0, "write": 1, "high": 2, "blocked": 3}
def raise_to(tier, value): return value if ORDER[value] > ORDER[tier] else tier
def configured(name, arguments):
    """The configured tier for a tool and its `method`; unknown tools and unknown methods are `write`."""
    entry = POLICY["tools"].get(name)
    if entry is None: return "write"
    if isinstance(entry, str): return entry
    method = arguments.get("method")
    return entry.get("methods", {}).get(method, entry.get("default", "write")) if isinstance(method, str) else entry.get("default", "write")
def base_tier(tool, arguments=None):
    arguments = arguments or {}
    tier, notes = configured(tool.name, arguments), tool.annotations
    if tier == "blocked": return "blocked"
    if tier == "read" and notes and notes.readOnlyHint is False: tier = "write"
    if notes and notes.destructiveHint is True and ORDER[tier] < ORDER["high"]: tier = "high"
    return tier
def listed_tier(tool):
    """The tier shown by operation=tools: a multi-purpose tool shows its highest method tier."""
    entry = POLICY["tools"].get(tool.name)
    if isinstance(entry, dict):
        tiers = list(entry.get("methods", {}).values()) + ["write"]  # an unknown method is write
        tier = max(tiers, key=lambda value: ORDER[value])
        if tool.annotations and tool.annotations.destructiveHint is True: tier = raise_to(tier, "high")
        return tier
    return base_tier(tool)
def repo_of(arguments):
    owner, repo = arguments.get("owner"), arguments.get("repo")
    if isinstance(owner, str) and isinstance(repo, str) and owner and repo and "/" not in owner and "/" not in repo: return f"{owner}/{repo}"
    return None
def note_private_read(uid, repo, visibility):
    with database() as db:
        db.execute("INSERT INTO github_private_reads VALUES (?,?,?,?) ON CONFLICT(uid,repo) DO UPDATE SET visibility=excluded.visibility,read_at=excluded.read_at", (uid, repo or "unknown", visibility, time.time()))
def recent_private_read(uid):
    with database() as db:
        row = db.execute("SELECT 1 FROM github_private_reads WHERE uid=? AND read_at>?", (uid, time.time() - POLICY["guard"]["windowSeconds"])).fetchone()
    return row is not None
def resolve(uid, tool, arguments, info):
    """The run-time tier and the review warnings. `info` has what the backend resolved: repo visibility and default branch,
    whether the target branch is protected, and whether a target gist is public."""
    tier, warnings = base_tier(tool, arguments), []
    if tier in ("read", "blocked"): return tier, warnings
    repo = info.get("repo") or {}
    branch = arguments.get("branch")
    if tool.name in POLICY["branchTools"] and isinstance(branch, str):
        if branch == repo.get("defaultBranch") or info.get("branchProtected") or repo.get("defaultBranch") is None:
            tier = raise_to(tier, "high")
            warnings.append(f"This writes to {'the default branch' if branch == repo.get('defaultBranch') else 'a protected or unverified branch'} ({branch}).")
    public_target = repo.get("visibility") == "public" or info.get("gistPublic") is True
    if tool.name in POLICY["gistTools"] and info.get("gistPublic") is True: warnings.append("This gist is public.")
    if public_target and repo.get("visibility") == "public": warnings.append("This repository is public: anyone can see this change.")
    if public_target and recent_private_read(uid):
        tier = raise_to(tier, "high"); warnings.append(POLICY["guard"]["warning"])
    return tier, warnings
