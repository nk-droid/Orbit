"""In-memory MCP servers that serve the schemas in shared/fixtures/mcp-schemas and the samples in mcp-samples."""
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from mcp.server.lowlevel import Server
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
ROOT = Path(__file__).resolve().parents[2] / "shared/fixtures"
def schemas(name): return json.loads((ROOT / f"mcp-schemas/{name}.json").read_text())
def sample(name): return json.loads((ROOT / f"mcp-samples/{name}.json").read_text())
def _name(key): return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()
def snake(schema):
    """Rename only property names (keys of `properties` and entries of `required`), never JSON Schema keywords."""
    if isinstance(schema, list): return [snake(item) for item in schema]
    if not isinstance(schema, dict): return schema
    out = {}
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict): out[key] = {_name(name): snake(sub) for name, sub in value.items()}
        elif key == "required" and isinstance(value, list): out[key] = [_name(name) for name in value]
        else: out[key] = snake(value)
    return out
class Fake:
    """`results` maps a tool name to its structured result, or to a callable(arguments) returning one. `snake_case` serves the schemas with snake_case field names."""
    def __init__(self, fixture, results=None, snake_case=False, drop=(), alter=None):
        self.calls, self.results, self.fixture = [], dict(results or {}), schemas(fixture)
        self.tools = []
        for row in self.fixture["tools"]:
            if row["name"] in drop: continue
            schema = snake(row["inputSchema"]) if snake_case else row["inputSchema"]
            if alter and row["name"] in alter: schema = alter[row["name"]](schema)
            self.tools.append(Tool(name=row["name"], description=f"fake {row['name']}", inputSchema=schema, annotations=ToolAnnotations(readOnlyHint=row["readOnly"])))
        self.server = Server("fake")
        @self.server.list_tools()
        async def list_tools(): return self.tools
        @self.server.call_tool(validate_input=False)
        async def call_tool(name, arguments):
            self.calls.append((name, arguments))
            value = self.results.get(name)
            value = value(arguments) if callable(value) else value
            if isinstance(value, Exception): raise value
            if isinstance(value, CallToolResult): return value
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))], structuredContent=value, isError=False)
    @asynccontextmanager
    async def session(self):
        async with create_connected_server_and_client_session(self.server) as client: yield client
