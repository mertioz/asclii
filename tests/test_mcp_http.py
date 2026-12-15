from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from asclii.extensions import MCP


def test_local_mcp_streamable_http(env, monkeypatch):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(
                (msg["method"], self.headers["Authorization"], self.headers.get("Mcp-Session-Id"))
            )
            if "id" not in msg:
                self.send_response(202)
                self.end_headers()
                return
            result = {
                "initialize": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}},
                "tools/list": {
                    "tools": [
                        {"name": "exemple", "description": "Echo local", "inputSchema": {"type": "object"}}
                    ]
                },
                "tools/call": {"content": [{"type": "text", "text": "bonjour"}]},
            }[msg["method"]]
            response = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
            event = msg["method"] == "tools/call"
            payload = json.dumps(response)
            if event:
                payload = "event: message\ndata: " + payload + "\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if event else "application/json")
            self.send_header("Mcp-Session-Id", "session-locale")
            self.send_header("Content-Length", str(len(payload.encode())))
            self.end_headers()
            self.wfile.write(payload.encode())

    monkeypatch.setenv("DEMO_MCP_TOKEN", "local-token-test")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/mcp"
        client = MCP("demo", {"url": base, "token_env": "DEMO_MCP_TOKEN"}, env.root)
        try:
            assert client.call("exemple", {}) == "bonjour"
            assert received[0] == ("initialize", "Bearer local-token-test", None)
            assert received[-1] == ("tools/call", "Bearer local-token-test", "session-locale")
        finally:
            client.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
