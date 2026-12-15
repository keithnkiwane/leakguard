"""Minimal MCP-compatible server: JSON-RPC 2.0 over stdio, one JSON message per line.
Supports initialize, notifications/initialized, ping, tools/list, tools/call. Standard library only; the official
MCP Python SDK could replace this file without changing the tools."""
import json
import sys

from .tools import ReadOnlyTools, ToolError

PROTOCOL = "2024-11-05"


def handle(tools: ReadOnlyTools, msg: dict, audit=None) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:                                   # notification: no response
        return None
    try:
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", PROTOCOL), "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "leakguard-readonly", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tools.list()}
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            try:
                out, err = tools.call(name, args), False
            except ToolError as e:
                out, err = {"error": str(e)}, True
            if audit is not None:
                audit.append(run_id="mcp-server", event="tool_call", actor="mcp-client", tool=name, input=args, output=out)
            result = {"content": [{"type": "text", "text": json.dumps(out, default=str)}], "isError": err}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as e:                            # never crash the server on one bad request
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def serve(tools: ReadOnlyTools, inp=sys.stdin, out=sys.stdout, audit=None) -> None:
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            resp = handle(tools, msg, audit)
        if resp is not None:
            out.write(json.dumps(resp, default=str) + "\n")
            out.flush()
