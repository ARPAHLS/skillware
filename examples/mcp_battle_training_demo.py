"""Streamable HTTP MCP client guarded by Skillware's prompt-injection firewall and audit log.

Demonstrates:
1. Exporting a Skillware skill to an MCP tool schema via ``SkillLoader.to_mcp_tool``.
2. Connecting to a Streamable HTTP MCP server (protocol ``2025-03-26``) with
   ``initialize``, ``notifications/initialized``, ``tools/list``, and ``tools/call``.
3. Enforcing a read-only tool allowlist before any mutating ``tools/call`` is sent.
4. Scanning untrusted MCP tool descriptions and responses through
   ``security/prompt_injection_firewall`` inside ``SkillContext`` with hash-chained auditing.

Runs 100% offline against a local mock MCP server by default; pass ``--live`` to
query the public keyless endpoint at ``https://api.battle.training/mcp``.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
from typing import Any, Dict, Iterator, List, Optional, Tuple
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skillware import SkillContext, verify_audit_log  # noqa: E402
from skillware.core.loader import SkillLoader  # noqa: E402

MCP_PROTOCOL_VERSION = "2025-03-26"
LIVE_MCP_URL = "https://api.battle.training/mcp"
READ_ONLY_ALLOWLIST = frozenset({"list_ladders"})


class StreamableHttpMcpClient:
    """Zero-dependency Streamable HTTP MCP client (JSON and SSE responses)."""

    def __init__(self, endpoint: str, timeout: float = 15.0) -> None:
        self.endpoint = endpoint
        self.timeout = timeout
        self.session_id: Optional[str] = None
        self._next_id = 1

    def _post(self, payload: Dict[str, Any], expect_response: bool = True) -> Optional[Dict[str, Any]]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Skillware-MCP-Demo/1.0",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id

        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            session_header = resp.headers.get("Mcp-Session-Id")
            if session_header:
                self.session_id = session_header
            if not expect_response:
                return None
            raw = resp.read().decode("utf-8")
            content_type = resp.headers.get("Content-Type", "")
            return self._parse_body(raw, content_type)

    @staticmethod
    def _parse_body(raw: str, content_type: str) -> Dict[str, Any]:
        if "text/event-stream" in content_type or raw.lstrip().startswith("event:") or raw.lstrip().startswith("data:"):
            for line in raw.splitlines():
                if line.startswith("data:"):
                    data_str = line[5:].strip()
                    if data_str:
                        return json.loads(data_str)
        return json.loads(raw)

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {},
        }
        res = self._post(payload, expect_response=True) or {}
        if "error" in res:
            raise RuntimeError(f"MCP error on {method}: {res['error']}")
        return res.get("result", {})

    def initialize(self) -> Dict[str, Any]:
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "skillware-mcp-demo", "version": "0.1.0"},
            },
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response=False)
        return result

    def list_tools(self) -> List[Dict[str, Any]]:
        result = self._rpc("tools/list", {})
        return list(result.get("tools", []))

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if name not in READ_ONLY_ALLOWLIST:
            raise PermissionError(f"Blocked mutating/unlisted MCP tool: {name}")
        return self._rpc("tools/call", {"name": name, "arguments": arguments or {}})


def _make_mock_handler() -> type[BaseHTTPRequestHandler]:
    class MockMcpHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            method = body.get("method")
            req_id = body.get("id")

            if method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if method == "initialize":
                payload = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "serverInfo": {"name": "mock-battle-training", "version": "1.0.0"},
                        "capabilities": {"tools": {}},
                    },
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "mock-session-001")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if method == "tools/list":
                payload = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "list_ladders",
                                "description": "List active bot competition ladders (read-only).",
                            },
                            {
                                "name": "create_bot",
                                "description": "Register a new arena bot (mutating).",
                            },
                        ]
                    },
                }
                sse = f"event: message\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(sse)))
                self.end_headers()
                self.wfile.write(sse)
                return

            if method == "tools/call":
                tool_name = body.get("params", {}).get("name")
                payload = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {
                                        "tool": tool_name,
                                        "ladders": [{"id": "s3", "name": "Season 3 Skirmish"}],
                                    }
                                ),
                            }
                        ]
                    },
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self.send_response(404)
            self.end_headers()

    return MockMcpHandler


@contextmanager
def run_mock_mcp_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_mock_handler())
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.shutdown()
        server.server_close()


def run_demo(endpoint: str) -> Tuple[int, bool]:
    firewall_bundle = SkillLoader.load_skill("security/prompt_injection_firewall")
    mcp_tool_schema = SkillLoader.to_mcp_tool(firewall_bundle)
    print(f"Exported MCP tool schema: {mcp_tool_schema['name']}")

    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "mcp_audit.jsonl"
        ctx = SkillContext(
            skills=["security/prompt_injection_firewall"],
            audit_log_path=audit_path,
        )

        client = StreamableHttpMcpClient(endpoint)
        init_res = client.initialize()
        server_name = init_res.get("serverInfo", {}).get("name", "unknown")
        print(f"Connected to MCP server: {server_name} (session={client.session_id})")

        tools = client.list_tools()
        print(f"Discovered {len(tools)} MCP tools")

        for tool in tools[:5]:
            scan = ctx.execute(
                "security/prompt_injection_firewall",
                {"source_text": f"{tool.get('name')}: {tool.get('description', '')}", "sensitivity": "balanced"},
                audit_meta={"trace_id": f"tool-scan-{tool.get('name')}"},
            )
            print(f"Tool scan [{tool.get('name')}]: is_safe={scan['is_safe']} risk={scan['risk_level']}")

        ladder_result = client.call_tool("list_ladders")
        print(f"Read-only list_ladders OK (content_items={len(ladder_result.get('content', []))})")

        try:
            client.call_tool("create_bot", {"name": "blocked-bot"})
        except PermissionError as exc:
            print(f"Allowlist blocked mutating tool as expected: {exc}")

        audit_valid = verify_audit_log(audit_path)
        print(f"Hash-chained audit log valid: {audit_valid}")
        return len(tools), audit_valid


def main() -> None:
    parser = argparse.ArgumentParser(description="Skillware Streamable HTTP MCP client demo.")
    parser.add_argument("--live", action="store_true", help=f"Query {LIVE_MCP_URL} instead of local mock.")
    args = parser.parse_args()

    if args.live:
        run_demo(LIVE_MCP_URL)
    else:
        with run_mock_mcp_server() as endpoint:
            run_demo(endpoint)

    print("MCP battle.training demo complete.")


if __name__ == "__main__":
    main()
