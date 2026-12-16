"""Local preview of the deployed site: static files from site/ (clean URLs) + the live API.

    PYTHONPATH=src:. python scripts/serve_live.py [port]      # then open http://localhost:8765/analyze"""
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from leakguard.universal.web import handle  # noqa: E402

SITE_DIR = ROOT / "site"


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(SITE_DIR), **k)

    def _api(self, method):
        n = int(self.headers.get("content-length") or 0)
        status, ctype, data, extra = handle(method, self.path, dict(self.headers.items()), self.rfile.read(n) if n else b"",
                                     f"http://{self.headers.get('host')}")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        p = self.path.split("?")[0]
        if p != "/" and not Path(SITE_DIR, p.lstrip("/")).exists() and Path(SITE_DIR, p.lstrip("/") + ".html").exists():
            self.path = p + ".html"
        return super().do_GET()

    def do_POST(self):
        return self._api("POST")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
