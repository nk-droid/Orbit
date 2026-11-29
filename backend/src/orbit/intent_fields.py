"""The exact paramsJson fields of a curated intent, written the same way in the tool descriptions and in invalid_params errors."""
from orbit.workspace.config import ROOT
KINDS = {"repo": '"owner/name"', "string": "text", "integer": "number", "boolean": "true|false", "array": "[text]", "object": "{name: value}"}
def signature(name, params):
    """file {repo: "owner/name", path: text, ref?: text}; a question mark means optional."""
    fields = (f"{key}{'' if rule.get('required') else '?'}: {'|'.join(rule['enum']) if 'enum' in rule else KINDS[rule['type']]}" for key, rule in params.items())
    return f"{name} {{{', '.join(fields)}}}"
def explain(message, name, spec): return f"{message} Send paramsJson as {signature(name, spec['params'])} and call the tool again now."
def _text(value):
    """Plain text from what models send for a body: a string, a list of lines, or a list of text blocks."""
    if not isinstance(value, list): return value
    lines = [item if isinstance(item, str) else (item.get("text") or item.get("content")) if isinstance(item, dict) else None for item in value]
    return "\n".join(lines) if lines and all(isinstance(line, str) for line in lines) else value
def normalise(params, spec, aliases):
    """Moves a field the model named differently to its real name, when only one meaning is possible. A second name for a field
    that is already filled stays where it is, so it's refused as unsupported instead of chosen between."""
    rules, found = spec["params"], {key: value for key, value in params.items() if key in spec["params"] or key == "connectionId"}
    for key, value in params.items():
        if key in found: continue
        real = aliases.get(key)
        options = [name for name in (real if isinstance(real, tuple) else (real,)) if name in rules]
        if len(options) == 1 and options[0] not in found: found[options[0]] = value
        else: found[key] = value
    for key, rule in rules.items():
        value, kind = found.get(key), rule.get("type")
        if kind == "string":
            if isinstance(value, dict) and len(value) == 1: value = next(iter(value.values()))  # {"page_id": "…"}
            value = _text(value)
        elif kind == "array" and isinstance(value, str): value = [value]
        elif kind == "integer" and isinstance(value, str) and value.strip().isdigit(): value = int(value)
        if key in found: found[key] = value
    return found
