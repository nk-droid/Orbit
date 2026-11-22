#!/usr/bin/env python3
"""Writes shared/fixtures/mcp-schemas/github.json from github/github-mcp-server's published README tool list.

IMPORTANT: this is not a live `tools/list` recording (`recorded: false`). The remote server needs a GitHub App user token,
which this machine doesn't have. Task 1 of .kiro/specs/github-integration records the real list and replaces this file.
Usage: python3 scripts/build-github-fixtures.py [path-to-README.md]   (default: downloads the README from main)
"""
import hashlib, json, re, sys, urllib.request
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
URL = "https://raw.githubusercontent.com/github/github-mcp-server/main/README.md"
TYPES = {"string": {"type": "string"}, "number": {"type": "number"}, "boolean": {"type": "boolean"}, "object": {"type": "object"},
         "string[]": {"type": "array", "items": {"type": "string"}}, "number[]": {"type": "array", "items": {"type": "number"}}, "object[]": {"type": "array", "items": {"type": "object"}}}
def schema_type(text):
    kinds = [kind.strip() for kind in text.split("|")]
    nullable = "null" in kinds
    kinds = [kind for kind in kinds if kind != "null"]
    base = dict(TYPES.get(kinds[0], {})) if kinds else {}
    if nullable and "type" in base: base["type"] = [base["type"], "null"]
    return base
def parse(text):
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("## Tools"))
    end = next(i for i, line in enumerate(lines) if line.startswith("## Read-Only Mode"))
    tools, section, current, param = [], None, None, None
    for line in lines[start:end]:
        match = re.search(r"</picture> (.+)</summary>", line) or re.match(r"<summary>(.+)</summary>", line)
        if match: section = match.group(1).strip(); continue
        match = re.match(r"- \*\*([a-z0-9_]+)\*\* - (.*)", line)
        if match:
            current = {"name": match.group(1), "title": match.group(2).strip(), "toolset": section, "params": {}, "methods": []}
            tools.append(current); param = None; continue
        if current is None: continue
        match = re.match(r"  - `([A-Za-z0-9_]+)`: (.*)", line)
        if match:
            param = {"name": match.group(1), "text": match.group(2)}; current["params"][param["name"]] = param; continue
        if param is not None and line.startswith("    "): param["text"] += "\n" + line.strip()
    for tool in tools:
        properties, required = {}, []
        for name, item in tool["params"].items():
            found = re.search(r"\(([a-z\[\] |]+), (required|optional)\)\s*$", item["text"].strip())
            if not found: continue
            properties[name] = schema_type(found.group(1))
            if found.group(2) == "required": required.append(name)
            if name == "method":
                options = re.findall(r"^\s*(?:\d+\.\s*|- )'?([a-z_]+)'?\s+-", item["text"], re.M) or re.findall(r"'([a-z_]+)'", item["text"])
                tool["methods"] = sorted(set(options))
        tool["inputSchema"] = {"type": "object", "properties": properties, "required": required}
        tool["schemaHash"] = hashlib.sha256(json.dumps(tool["inputSchema"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        tool.pop("params")
    return tools
KNOWN_METHODS = {  # the README doesn't list these options; taken from the server's documented methods
    "actions_list": ["list_workflows", "list_workflow_runs", "list_workflow_jobs", "list_workflow_run_artifacts"],
    "actions_get": ["get_workflow", "get_workflow_run", "get_workflow_job", "download_workflow_run_artifact", "get_workflow_run_usage", "get_workflow_run_logs_url"],
    "actions_run_trigger": ["run_workflow", "rerun_workflow_run", "rerun_failed_jobs", "cancel_workflow_run", "delete_workflow_run_logs"],
    "pull_request_review_write": ["create", "submit_pending", "delete_pending", "resolve_thread", "unresolve_thread"],
    "repository_ruleset_read": ["get", "list", "get_rules_for_branch", "list_rule_suites", "get_rule_suite"],
}
def main():
    text = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else urllib.request.urlopen(URL, timeout=30).read().decode()
    tools, seen = [], set()
    for tool in parse(text):  # some tools appear in two toolsets; keep the first
        if tool["name"] in seen: continue
        seen.add(tool["name"]); tool["methods"] = KNOWN_METHODS.get(tool["name"], tool["methods"]); tools.append(tool)
    out = {"recorded": False, "source": f"github/github-mcp-server README tool list, parsed {date.today().isoformat()}; not a live tools/list recording",
           "endpoint": "https://api.githubcopilot.com/mcp/", "tools": tools}
    path = ROOT / "shared/fixtures/mcp-schemas/github.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {path.relative_to(ROOT)} with {len(tools)} tools in {len({tool['toolset'] for tool in tools})} toolsets")
if __name__ == "__main__":
    main()
