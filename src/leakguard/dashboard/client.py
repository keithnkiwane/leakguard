"""Tiny stdlib HTTP client for the LeakGuard API (the dashboard never opens the databases itself)."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request


class ApiError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class ApiClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        self.base = (base_url or os.environ.get("LEAKGUARD_API_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.key = api_key if api_key is not None else os.environ.get("LEAKGUARD_API_KEY", "")

    def _call(self, path: str, params: dict | None = None, body: dict | None = None):
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})
        url = self.base + path + ("?" + query if query else "")
        headers = {"Content-Type": "application/json"}
        if body is not None and self.key:
            headers["X-API-Key"] = self.key
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = json.loads(e.read() or b"{}").get("detail", e.reason)
            raise ApiError(e.code, str(detail)) from None
        except urllib.error.URLError as e:
            raise ApiError(0, f"cannot reach the API at {self.base} ({e.reason})") from None

    def health(self):
        return self._call("/health")

    def metrics(self):
        return self._call("/metrics")

    def findings(self, **params):
        return self._call("/findings", params)

    def finding(self, finding_id: str):
        return self._call("/findings/" + urllib.parse.quote(finding_id))

    def decide(self, ticket_id: str, approver: str, decision: str, note: str = ""):
        return self._call("/approve", body={"ticket_id": ticket_id, "approver": approver, "decision": decision, "note": note})

    @property
    def can_write(self) -> bool:
        return bool(self.key)
