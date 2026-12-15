"""Minimal in-process ASGI test client (stdlib only). Starlette's TestClient needs httpx, which is not an allowed dependency."""
import asyncio
import json
from urllib.parse import urlsplit


class Response:
    def __init__(self, status, headers, body):
        self.status_code, self.headers, self.content = status, headers, body

    def json(self):
        return json.loads(self.content)


class Client:
    def __init__(self, app):
        self.app = app

    def request(self, method, url, headers=None, json_body=None):
        parts = urlsplit(url)
        body = json.dumps(json_body).encode() if json_body is not None else b""
        hdrs = [(b"host", b"test"), (b"content-length", str(len(body)).encode())]
        if json_body is not None:
            hdrs.append((b"content-type", b"application/json"))
        hdrs += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": parts.path,
                 "raw_path": parts.path.encode(), "query_string": parts.query.encode(), "headers": hdrs, "server": ("test", 80),
                 "client": ("127.0.0.1", 1), "root_path": ""}
        sent, out = [False], {"status": 500, "headers": {}, "body": b""}

        async def receive():
            if not sent[0]:
                sent[0] = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(msg):
            if msg["type"] == "http.response.start":
                out["status"], out["headers"] = msg["status"], {k.decode(): v.decode() for k, v in msg["headers"]}
            elif msg["type"] == "http.response.body":
                out["body"] += msg.get("body", b"")

        asyncio.run(self.app(scope, receive, send))
        return Response(out["status"], out["headers"], out["body"])

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, json=None, **kw):
        return self.request("POST", url, json_body=json, **kw)
