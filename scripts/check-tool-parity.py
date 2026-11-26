#!/usr/bin/env python3
"""Compare the Live tool declarations of the web, Android and macOS clients.

The parameter schemas are hand-written three times (frontends/web/src/lib/firebase.ts, VoiceViewModel.kt and the Swift
tool files). This check parses all three, resolves every name and enum to its real values (a literal in the source, a
constant in the client, or a field in shared/config), and fails on any difference in:

  - which tools each client declares (except reviewed platform gaps in PLATFORM_ONLY);
  - parameter names, types, nesting, nullability and required versus optional;
  - enum values;
  - the client-side model-field allowlists that must match the declaration (BROWSE_FIELDS, WORKFLOW_FIELDS).

Expressions it can't resolve are failures, with the exact entry to add here, so nothing is silently skipped.

  python3 scripts/check-tool-parity.py           # check
  python3 scripts/check-tool-parity.py --dump    # print every parsed declaration as JSON
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "shared/config"
WEB_FILE = "frontends/web/src/lib/firebase.ts"
KOTLIN_FILE = "frontends/android/app/src/main/kotlin/com/orbit/app/VoiceViewModel.kt"
KOTLIN_ROOT = "frontends/android/app/src/main/kotlin/com/orbit/app"
SWIFT_ROOT = "frontends/macos/Orbit"
WEB_ROOT = "frontends/web/src/lib"


def config(name):
    return json.loads((CONFIG / name).read_text())


def path(value, *keys):
    for key in keys:
        value = value[key]
    return value


# ---------------------------------------------------------------------------------------------------------------------
# Name and enum expressions that read shared/config at run time. Each maps to the config value it reads.
def keys(file, *at): return lambda: list(path(config(file), *at).keys())
def values(file, *at): return lambda: list(path(config(file), *at))
def field(file, *at): return lambda: path(config(file), *at)
def step_ids(): return [step["id"] for step in config("setup-tool.json")["steps"]]

NAMES = {
    # (client, expression) → tool name
    ("web", "reminderTool.name"): field("reminder-tool.json", "name"), ("web", "cardTool.name"): field("card-tool.json", "name"),
    ("web", "cardTool.manageCards.name"): field("card-tool.json", "manageCards", "name"), ("web", "workspaceTool.name"): field("workspace-tool.json", "name"),
    ("web", "setupTool.name"): field("setup-tool.json", "name"), ("web", "screenTool.name"): field("screen-awareness.json", "name"),
    ("web", "browserTool.name"): field("browser-tool.json", "name"), ("web", "browseTool.name"): field("browser-automation.json", "name"),
    ("web", "workflowTool.name"): field("workflows.json", "name"), ("web", "taskTool.name"): field("task-tool.json", "name"),
    ("web", "mapsTool.name"): field("maps.json", "name"), ("web", "deviceTool.name"): field("device-tool.json", "name"),
    ("web", "memoryTool.name"): field("memory-tool.json", "name"),
    ("web", "notionTool.name"): field("notion-tool.json", "name"),
    ("web", "githubTool.name"): field("github-tool.json", "name"),
    ("web", "settingsTool.name"): field("settings.json", "name"),
    ("android", 'tool.getString("name")'): field("reminder-tool.json", "name"), ("android", '"configure_orbit"'): lambda: "configure_orbit",
    ("android", 'screen.getString("name")'): field("screen-awareness.json", "name"), ("android", "ChromeActions.NAME"): field("browser-tool.json", "name"),
    ("android", 'presentation.getString("name")'): field("card-tool.json", "name"), ("android", "CardTool.name"): field("card-tool.json", "manageCards", "name"),
    ("android", 'browse.getString("name")'): field("browser-automation.json", "name"), ("android", "WorkflowModel.name"): field("workflows.json", "name"),
    ("android", "GoogleModel.mapsName"): field("maps.json", "name"), ("android", "DeviceCommandModel.name"): field("device-tool.json", "name"),
    ("android", "MemoryModel.name"): field("memory-tool.json", "name"), ("android", "TaskModel.name"): field("task-tool.json", "name"),
    ("android", 'google.getString("name")'): field("workspace-tool.json", "name"), ("android", "NotionModel.name"): field("notion-tool.json", "name"), ("android", "GitHubModel.name"): field("github-tool.json", "name"),
    ("android", "SettingsModel.name"): field("settings.json", "name"),
    # Swift declarations use `name`/`model.name` inside a type; the file identifies the tool.
    ("macos", "Tasks/TaskStore.swift"): field("task-tool.json", "name"), ("macos", "Memory/MemoryStore.swift"): field("memory-tool.json", "name"),
    ("macos", "Google/MapsStore.swift"): field("maps.json", "name"), ("macos", "Cards/TaskCardStore.swift#0"): field("card-tool.json", "name"),
    ("macos", "Cards/TaskCardStore.swift#1"): field("card-tool.json", "manageCards", "name"), ("macos", "Workspace/WorkspaceStore.swift"): field("workspace-tool.json", "name"),
    ("macos", "Workflows/WorkflowStore.swift"): field("workflows.json", "name"), ("macos", "Browser/BrowserSessionStore.swift"): field("browser-automation.json", "name"),
    ("macos", "Browser/ChromeActions.swift"): field("browser-tool.json", "name"), ("macos", "Screen/ScreenAwareness.swift"): field("screen-awareness.json", "name"),
    ("macos", "Account/SetupTool.swift"): field("setup-tool.json", "name"), ("macos", "Reminders/ReminderTool.swift"): field("reminder-tool.json", "name"),
    ("macos", "Devices/DeviceCommandStore.swift"): field("device-tool.json", "name"),
    ("macos", "Notion/NotionStore.swift"): field("notion-tool.json", "name"),
    ("macos", "GitHub/GitHubStore.swift"): field("github-tool.json", "name"),
    ("macos", "Voice/OrbitSettingsDeclaration.swift"): field("settings.json", "name"),
}
ENUMS = {
    # (client, expression) → enum values read from shared/config
    ("macos", "operations@Voice/OrbitSettingsDeclaration.swift"): values("settings.json", "operations"),
    ("macos", "panels@Voice/OrbitSettingsDeclaration.swift"): values("settings.json", "panels"),
    ("android", "SettingsModel.panels"): values("settings.json", "panels"),
    ("android", "SettingsModel.operations"): values("settings.json", "operations"),
    ("web", "settingsTool.panels"): values("settings.json", "panels"),
    ("web", "settingsTool.operations"): values("settings.json", "operations"),
    ("web", "Object.keys(browseTool.operations)"): keys("browser-automation.json", "operations"), ("web", "browseTool.scrollDirections"): values("browser-automation.json", "scrollDirections"),
    ("web", "taskTool.operations"): values("task-tool.json", "operations"), ("web", "taskTool.stepKinds"): values("task-tool.json", "stepKinds"),
    ("web", "mapsTool.operations"): values("maps.json", "operations"), ("web", "mapsTool.modes"): values("maps.json", "modes"), ("web", "mapsTool.weatherKinds"): values("maps.json", "weatherKinds"),
    ("web", "deviceTool.operations"): values("device-tool.json", "operations"), ("web", "Object.keys(deviceTool.actions)"): keys("device-tool.json", "actions"),
    ("web", "notionTool.operations"): values("notion-tool.json", "operations"), ("web", "Object.keys(notionIntents.intents)"): keys("notion-intents.json", "intents"),
    ("web", "githubTool.operations"): values("github-tool.json", "operations"), ("web", "Object.keys(githubIntents.intents)"): keys("github-intents.json", "intents"),
    ("web", "memoryTool.operations"): values("memory-tool.json", "operations"), ("web", "memoryTool.kinds"): values("memory-tool.json", "kinds"),
    ("web", "cardTool.manageCards.actions"): values("card-tool.json", "manageCards", "actions"), ("web", "Object.keys(intentConfig.intents)"): keys("workspace-intents.json", "intents"),
    ("web", "setupTool.steps.map(step => step.id)"): step_ids, ("web", "setupTool.services"): values("setup-tool.json", "services"),
    ("web", "browserTool.actions"): values("browser-tool.json", "actions"), ("web", "browserTool.modes"): values("browser-tool.json", "modes"),
    ("android", "BrowserSessionModel.operations.toList()"): keys("browser-automation.json", "operations"), ("android", "BrowserSessionModel.scrollDirections"): values("browser-automation.json", "scrollDirections"),
    ("android", "TaskModel.operations"): values("task-tool.json", "operations"), ("android", "TaskModel.stepKinds"): values("task-tool.json", "stepKinds"),
    ("android", "GoogleModel.mapsOperations"): values("maps.json", "operations"), ("android", "GoogleModel.mapsModes"): values("maps.json", "modes"), ("android", "GoogleModel.weatherKinds"): values("maps.json", "weatherKinds"),
    ("android", "DeviceCommandModel.operations"): values("device-tool.json", "operations"), ("android", "DeviceCommandModel.actions"): keys("device-tool.json", "actions"),
    ("android", "MemoryModel.operations"): values("memory-tool.json", "operations"), ("android", "MemoryModel.kinds"): values("memory-tool.json", "kinds"),
    ("android", "NotionModel.operations"): values("notion-tool.json", "operations"), ("android", "NotionModel.intentNames"): keys("notion-intents.json", "intents"),
    ("android", "GitHubModel.operations"): values("github-tool.json", "operations"), ("android", "GitHubModel.intentNames"): keys("github-intents.json", "intents"),
    ("android", "CardTool.actions"): values("card-tool.json", "manageCards", "actions"), ("android", "GoogleModel.intentNames"): keys("workspace-intents.json", "intents"),
    ("macos", "model.operations@Browser/BrowserSessionStore.swift"): keys("browser-automation.json", "operations"), ("macos", "model.scrollDirections"): values("browser-automation.json", "scrollDirections"),
    ("macos", "model.mapsOperations"): values("maps.json", "operations"), ("macos", "model.mapsModes"): values("maps.json", "modes"), ("macos", "model.weatherKinds"): values("maps.json", "weatherKinds"),
    ("macos", "model.operations@Devices/DeviceCommandStore.swift"): values("device-tool.json", "operations"),
    ("macos", "model.operations@Notion/NotionStore.swift"): values("notion-tool.json", "operations"), ("macos", "model.intentNames@Notion/NotionStore.swift"): keys("notion-intents.json", "intents"),
    ("macos", "model.operations@GitHub/GitHubStore.swift"): values("github-tool.json", "operations"), ("macos", "model.intentNames@GitHub/GitHubStore.swift"): keys("github-intents.json", "intents"),
    ("macos", "model.operations@Memory/MemoryStore.swift"): values("memory-tool.json", "operations"), ("macos", "model.kinds"): values("memory-tool.json", "kinds"),
    ("macos", "manageCards.actions"): values("card-tool.json", "manageCards", "actions"), ("macos", "intentNames"): keys("workspace-intents.json", "intents"),
    ("macos", "steps.map(\\.id)"): step_ids, ("macos", "services"): values("setup-tool.json", "services"),
}
# Swift DeviceCommandModel.actions keeps only the actions this Mac build knows; that's checked as an enum like the others.
SWIFT_COMPUTED = {"model.actions@Devices/DeviceCommandStore.swift": "Devices/DeviceCommandModel.swift:actions"}
# Reviewed platform gaps: tools a client intentionally doesn't declare.
PLATFORM_ONLY = {}
# Client-side model-field allowlists that must equal a tool's declared parameters.
FIELD_LISTS = {
    "browse_web": [("web", f"{WEB_ROOT}/browser-session.ts", "MODEL_FIELDS"), ("android", f"{KOTLIN_ROOT}/BrowserSessionModel.kt", "modelFields"), ("macos", f"{SWIFT_ROOT}/Features/Browser/BrowserSessionModel.swift", "modelFields")],
    "workflows": [("web", f"{WEB_ROOT}/workflows.ts", "MODEL_FIELDS"), ("android", f"{KOTLIN_ROOT}/WorkflowModel.kt", "modelFields"), ("macos", f"{SWIFT_ROOT}/Features/Workflows/WorkflowModel.swift", "modelFields")],
}


# ---------------------------------------------------------------------------------------------------------------------
# A small expression reader shared by the three languages.
OPEN, CLOSE = "([{", ")]}"


def matching(text, start):
    """Index just past the bracket that closes text[start]."""
    depth, quote, index = 0, None, start
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\": index += 1
            elif char == quote: quote = None
        elif char in "'\"`": quote = char
        elif char in OPEN: depth += 1
        elif char in CLOSE:
            depth -= 1
            if depth == 0: return index + 1
        index += 1
    raise ValueError(f"unbalanced brackets from: {text[start:start + 80]}")


def split_top(text, separator=","):
    parts, depth, quote, current, index = [], 0, None, [], 0
    while index < len(text):
        char = text[index]
        if quote:
            current.append(char)
            if char == "\\": current.append(text[index + 1]); index += 1
            elif char == quote: quote = None
        elif char in "'\"`": quote = char; current.append(char)
        elif char in OPEN: depth += 1; current.append(char)
        elif char in CLOSE: depth -= 1; current.append(char)
        elif char == separator and depth == 0: parts.append("".join(current)); current = []
        else: current.append(char)
        index += 1
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def call(text):
    """'name(args)' → (name, args) for an expression that is one call, else (None, None)."""
    match = re.match(r"^([\w.]*)\s*\(", text)
    if not match or matching(text, match.end() - 1) != len(text):
        return None, None
    return match.group(1), text[match.end():-1]


def strings(text):
    """A literal list of strings in any of the three languages, or None."""
    text = text.strip()
    inner = None
    if text.startswith("[") and text.endswith("]"): inner = text[1:-1]
    elif text.startswith("listOf(") and text.endswith(")"): inner = text[7:-1]
    if inner is None: return None
    items = split_top(inner)
    if not all(re.fullmatch(r"'[^']*'|\"[^\"]*\"", item) for item in items): return None
    return [item[1:-1] for item in items]


def named_args(text):
    """Swift `label: value` / Kotlin `label = value` / TS `key: value` → dict; positional entries keep their index."""
    result = {}
    for index, part in enumerate(split_top(text)):
        match = re.match(r"^([A-Za-z_]\w*)\s*[:=](?!=)\s*(.*)$", part, re.S)
        if match and not part.startswith(("\"", "'")): result[match.group(1)] = match.group(2).strip()
        else: result[index] = part
    return result


class Unresolved(Exception):
    pass


class Reader:
    def __init__(self, client, resolve_enum, constants=None):
        self.client, self.resolve_enum, self.constants = client, resolve_enum, constants or {}

    def enum(self, expression):
        literal = strings(expression)
        if literal is not None: return sorted(literal)
        return sorted(self.resolve_enum(expression))

    def schema(self, expression):
        expression = expression.strip().rstrip(",")
        if expression in self.constants: return self.schema(self.constants[expression])
        name, args = call(expression)
        if name is None: raise Unresolved(f"schema expression `{expression[:80]}`")
        kind = name.split(".")[-1]
        options = named_args(args) if args.strip() else {}
        # Only this call's own options count; a nested item's `nullable` belongs to the item.
        own = named_args(args.strip()[1:-1]) if self.client == "web" and args.strip().startswith("{") else options
        nullable = str(own.get("nullable", "")).strip() == "true"
        base = {"nullable": True} if nullable else {}
        if kind in ("string",): return {"type": "string", **base}
        if kind in ("number", "double", "float"): return {"type": "number", **base}
        if kind in ("integer",): return {"type": "integer", **base}
        if kind in ("boolean",): return {"type": "boolean", **base}
        if kind == "array":
            item = options.get("items") if "items" in options else options.get(0)
            if self.client == "web" and item is None: item = re.search(r"items\s*:\s*(.*)\}\s*$", args, re.S).group(1)
            if self.client == "web" and item and item.startswith("{"): item = named_args(item.strip()[1:-1])["items"]
            return {"type": "array", "items": self.schema(item), **base}
        if kind in ("enumString", "enumeration"):
            if self.client == "web": source = named_args(args.strip()[1:-1])["enum"]
            elif self.client == "android": source = options.get(0) or options.get("values")
            else: source = options["values"]
            return {"type": "enum", "values": self.enum(source), **base}
        if kind in ("object", "obj"):
            if self.client == "web": options = named_args(args.strip()[1:-1])
            return self.object(options.get("properties"), options.get("optionalProperties"))
        raise Unresolved(f"schema type `{name}`")

    def object(self, properties, optional):
        entries = self.properties(properties)
        optional_names = self.names(optional, list(entries)) if optional else []
        unknown = set(optional_names) - set(entries)
        if unknown: raise Unresolved(f"optional names {sorted(unknown)} aren't properties")
        return {"type": "object", "properties": entries, "required": sorted(set(entries) - set(optional_names))}

    def properties(self, text):
        text = text.strip()
        if self.client == "android":
            name, args = call(text)
            if name != "mapOf": raise Unresolved(f"properties `{text[:60]}`")
            pairs = [re.match(r'^"([^"]+)"\s+to\s+(.*)$', part, re.S) for part in split_top(args)]
        else:
            pairs = [re.match(r"""^["']?(\w+)["']?\s*:\s*(.*)$""", part, re.S) for part in split_top(text[1:-1])]
        if not all(pairs): raise Unresolved(f"properties `{text[:60]}`")
        return {pair.group(1): self.schema(pair.group(2)) for pair in pairs}

    def names(self, expression, declared):
        literal = strings(expression)
        if literal is not None: return literal
        # All parameters but the first (the operation), written as X.modelFields.drop(1) / Array(X.modelFields.dropFirst()).
        match = re.fullmatch(r"(?:Array\()?([\w.]+)\.(?:drop\(1\)|dropFirst\(\))\)?", expression.strip())
        if match and match.group(1) in self.constants and strings(self.constants[match.group(1)]):
            return strings(self.constants[match.group(1)])[1:]
        raise Unresolved(f"optional-parameter expression `{expression}`")


# ---------------------------------------------------------------------------------------------------------------------
def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


def source_constants(root, suffixes):
    """Literal list constants in a client's source: `Owner.name` → literal. Used for enums like ChromeRequest.actions."""
    found = {}
    for file in (ROOT / root).rglob("*"):
        if file.suffix not in suffixes or "/.build/" in str(file): continue
        text = file.read_text(encoding="utf-8")
        owners = re.findall(r"(?:object|struct|enum|class)\s+(\w+)", text)
        for match in re.finditer(r"(?:val|let|const)\s+(\w+)(?:\s*:\s*[\w<>\[\]]+)?\s*=\s*(listOf\(|\[)", text):
            literal_start = match.end() - 1
            literal = text[match.start(2):matching(text, literal_start)]
            if strings(literal) is None: continue
            for owner in owners: found.setdefault(f"{owner}.{match.group(1)}", literal)
            found.setdefault(match.group(1), literal)
    return found


def web_declarations():
    text = read(WEB_FILE)
    constants = {match.group(1): text[match.end():matching(text, text.index("(", match.end()))] for match in re.finditer(r"const\s+(\w+Schema)\s*=\s*", text)}
    constants = {name: "Schema.object" + value[len("Schema.object"):] if value.startswith("Schema.object") else value for name, value in constants.items()}
    def resolve(expression):
        if ("web", expression) in ENUMS: return ENUMS[("web", expression)]()
        raise Unresolved(f'enum `{expression}` → add ("web", "{expression}") to ENUMS')
    reader = Reader("web", resolve, constants)
    declarations = {}
    for match in re.finditer(r"\{\s*name:\s*([\w.]+),\s*description:\s*[^,]+,\s*parameters:\s*(Schema\.object\()", text):
        start = match.start(2); end = matching(text, start + len("Schema.object"))
        name_expression = match.group(1)
        if ("web", name_expression) not in NAMES: raise Unresolved(f'web tool name `{name_expression}` → add it to NAMES')
        declarations[NAMES[("web", name_expression)]()] = reader.schema(text[start:end])
    return declarations


def kotlin_declarations():
    text = read(KOTLIN_FILE)
    constants = source_constants(KOTLIN_ROOT, (".kt",))
    def resolve(expression):
        if ("android", expression) in ENUMS: return ENUMS[("android", expression)]()
        if expression in constants: return strings(constants[expression])
        raise Unresolved(f'enum `{expression}` → add ("android", "{expression}") to ENUMS')
    reader = Reader("android", resolve, constants)
    declarations = {}
    for match in re.finditer(r"FunctionDeclaration\(", text):
        args = named_args(text[match.end():matching(text, match.end() - 1) - 1])
        name_expression = args[0]
        if ("android", name_expression) not in NAMES: raise Unresolved(f'Android tool name `{name_expression}` → add it to NAMES')
        declarations[NAMES[("android", name_expression)]()] = reader.object(args["parameters"], args.get("optionalParameters"))
    return declarations


def swift_declarations():
    constants = source_constants(SWIFT_ROOT, (".swift",))
    declarations = {}
    for file in sorted((ROOT / SWIFT_ROOT / "Features").rglob("*.swift")):
        text = file.read_text(encoding="utf-8")
        feature = str(file.relative_to(ROOT / SWIFT_ROOT / "Features"))
        matches = list(re.finditer(r"FunctionDeclaration\(name:", text))
        for index, match in enumerate(matches):
            key = f"{feature}#{index}" if len(matches) > 1 else feature
            if ("macos", key) not in NAMES: raise Unresolved(f'Swift declaration in {feature} → add ("macos", "{key}") to NAMES')
            def resolve(expression, feature=feature):
                for candidate in (f"{expression}@{feature}", expression):
                    if ("macos", candidate) in ENUMS: return ENUMS[("macos", candidate)]()
                    if candidate in SWIFT_COMPUTED:
                        target, name = SWIFT_COMPUTED[candidate].split(":")
                        literal = re.search(rf"var {name}: \[String\] \{{ (\[[^\]]*\])", read(f"{SWIFT_ROOT}/Features/{target}"))
                        if literal: return strings(literal.group(1))
                if expression in constants: return strings(constants[expression])
                raise Unresolved(f'enum `{expression}` in {feature} → add ("macos", "{expression}@{feature}") to ENUMS')
            reader = Reader("macos", resolve, constants)
            args = named_args(text[match.end() - len("name:"):matching(text, match.end() - len("name:") - 1) - 1])
            declarations[NAMES[("macos", key)]()] = reader.object(args["parameters"], args.get("optionalParameters"))
    return declarations


def field_list(client, file, name):
    text = read(file)
    match = re.search(rf"(?:const|val|let)\s+{name}\b[^=]*=\s*(listOf\(|\[)", text)
    if not match: raise Unresolved(f"{file}: no `{name}` list")
    literal = text[match.start(1):matching(text, match.end() - 1)]
    return strings(literal)


def differences(path, left, right, names):
    """Human-readable differences between two normalised schemas."""
    found = []
    if left.get("type") != right.get("type"):
        return [f"{path}: type {names[0]}={left.get('type')} {names[1]}={right.get('type')}"]
    if left.get("nullable", False) != right.get("nullable", False):
        found.append(f"{path}: nullable {names[0]}={left.get('nullable', False)} {names[1]}={right.get('nullable', False)}")
    if left["type"] == "enum" and left["values"] != right["values"]:
        found.append(f"{path}: enum only in {names[0]}={sorted(set(left['values']) - set(right['values']))} only in {names[1]}={sorted(set(right['values']) - set(left['values']))}")
    if left["type"] == "array":
        found += differences(f"{path}[]", left["items"], right["items"], names)
    if left["type"] == "object":
        for key in sorted(set(left["properties"]) | set(right["properties"])):
            if key not in right["properties"]: found.append(f"{path}.{key}: only in {names[0]}")
            elif key not in left["properties"]: found.append(f"{path}.{key}: only in {names[1]}")
            else: found += differences(f"{path}.{key}", left["properties"][key], right["properties"][key], names)
        for key in sorted(set(left["required"]) ^ set(right["required"])):
            if key in left["properties"] and key in right["properties"]:
                found.append(f"{path}.{key}: required in {names[0] if key in left['required'] else names[1]} but optional in {names[1] if key in left['required'] else names[0]}")
    return found


# parallel-tools: which tools' calls may run concurrently (shared/config/parallel.json). A `parallel` tool may only read or
# prepare a review: every operation it has must be one of these, whose changes all go through a user approval.
PARALLEL_CONFIG = {"notion": "notion-tool.json", "github": "github-tool.json", "google_workspace": "workspace-tool.json", "google_maps": "maps.json"}
REVIEWED_OPERATIONS = {
    "status", "connections", "tools", "task",  # reads
    "intent", "call",  # reads run at once; anything else becomes a review the user approves on a card (or by yes/no for Notion)
    "places", "route", "along_route", "weather",  # Maps answers: reads only
    "open",  # Maps: opens a placeUrl from a result on this device, no account change
}
WORKSPACE_OPERATIONS = ["status", "connections", "tools", "call", "task", "intent"]  # google_workspace declares them in its schema only
def parallel_findings(tools):
    found, parallel = [], config("parallel.json")
    for tool in tools:
        if tool not in parallel["tools"]: found.append(f"{tool}: missing from shared/config/parallel.json `tools` (mark it parallel or ordered)")
    for tool, kind in parallel["tools"].items():
        if kind not in ("parallel", "ordered"): found.append(f"{tool}: parallel.json class must be parallel or ordered, not {kind}")
        if kind != "parallel": continue
        if tool not in PARALLEL_CONFIG: found.append(f"{tool}: marked parallel but check-tool-parity.py doesn't know its config; add it to PARALLEL_CONFIG after checking every operation needs approval to change anything"); continue
        definition = config(PARALLEL_CONFIG[tool])
        operations = definition.get("operations") or (WORKSPACE_OPERATIONS if tool == "google_workspace" else [])
        unsafe = sorted(set(operations) - REVIEWED_OPERATIONS)
        if unsafe: found.append(f"{tool}: marked parallel but operations {unsafe} may change something without a review; mark it ordered")
        if parallel["instruction"] not in definition.get("instruction", ""): found.append(f"{tool}: instruction lacks the shared multi-item rule from parallel.json `instruction`")
    return found
def ios_findings():
    """The iOS app (frontends/ios/project.yml) compiles the shared Swift sources, so it has the same declarations as macOS,
    as long as the whole folder is included and nothing under it is excluded (spec: parallel-tools, Requirement 8)."""
    spec = ROOT / "frontends/ios/project.yml"
    if not spec.exists(): return []
    text = spec.read_text()
    if "- path: ../macos/Orbit\n" not in text: return ["ios: frontends/ios/project.yml must include ../macos/Orbit (the shared Swift sources with the tool declarations)"]
    block = text.split("- path: ../macos/Orbit\n", 1)[1].split("- path:", 1)[0]
    return ["ios: project.yml excludes files from ../macos/Orbit; iOS would miss shared code or tool declarations"] if "excludes" in block else []
def main():
    try:
        clients = {"web": web_declarations(), "android": kotlin_declarations(), "macos": swift_declarations()}
        fields = {tool: {client: field_list(client, file, name) for client, file, name in lists} for tool, lists in FIELD_LISTS.items()}
    except Unresolved as problem:
        print(f"ORBIT_TOOL_PARITY_CHECK failed: could not resolve {problem}. Update scripts/check-tool-parity.py so the check covers it.")
        return 1
    if "--dump" in sys.argv:
        print(json.dumps(clients, indent=1, sort_keys=True)); return 0
    findings = []
    tools = sorted(set().union(*clients.values()))
    for tool in tools:
        present = [client for client in clients if tool in clients[client]]
        expected = [client for client in clients if client not in PLATFORM_ONLY.get(tool, {}).get("missing", [])]
        for client in expected:
            if client not in present: findings.append(f"{tool}: not declared on {client} (declared on {', '.join(present)})")
        reference = present[0]
        for other in present[1:]:
            findings += differences(tool, clients[reference][tool], clients[other][tool], (reference, other))
    for tool, lists in fields.items():
        declared = {client: set(clients[client][tool]["properties"]) for client in clients if tool in clients[client]}
        for client, names in lists.items():
            if client in declared and set(names) != declared[client]:
                findings.append(f"{tool}: {client} model-field allowlist differs from its declaration: extra {sorted(set(names) - declared[client])}, missing {sorted(declared[client] - set(names))}")
    findings += parallel_findings(tools)
    findings += ios_findings()
    if findings:
        print("ORBIT_TOOL_PARITY_CHECK failed: the clients declare different tool contracts.\n  " + "\n  ".join(findings))
        return 1
    count = sum(len(item["properties"]) for item in clients["web"].values())
    print(f"ORBIT_TOOL_PARITY_CHECK success: {len(tools)} tools match across web, Android and macOS ({count} top-level parameters: names, types, nesting, nullability, required/optional and enum values resolved from shared/config), the browse_web and workflows field allowlists match their declarations, and every tool is classified in parallel.json with review-only operations for parallel tools.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
