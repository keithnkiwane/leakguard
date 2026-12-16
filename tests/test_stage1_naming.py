"""Stage 1: naming and honesty checks on the built site and docs, plus rate limiting and the optional API key."""
import json
import re
from pathlib import Path

import pytest

from leakguard.universal import ratelimit
from leakguard.universal.web import NOT_STORED, handle

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
STORAGE = "File contents are processed in memory and not stored by the application. The hosting platform keeps standard request logs."
# Host names we cannot rename (the old Vercel URLs) are the only allowed occurrences of "demo".
SELF = Path(__file__).resolve()
OLD_HOSTS = re.compile(r"leakguard-demo[a-z0-9-]*\.vercel\.app")
TEXT_SUFFIXES = {".html", ".txt", ".md", ".json", ".xml", ".py", ".toml", ".yml", ".yaml", ".css"}


def text_files():
    skip = {".venv", ".git", "__pycache__", ".pytest_cache", "data"}
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in TEXT_SUFFIXES and not (set(p.relative_to(ROOT).parts) & skip) and "samples" not in p.parts:
            if p.resolve() != SELF:
                yield p


def test_word_demo_removed_everywhere():
    hits = []
    for p in text_files():
        text = OLD_HOSTS.sub("", p.read_text(errors="replace"))
        for n, line in enumerate(text.splitlines(), 1):
            if re.search(r"demo", line, re.I):
                hits.append(f"{p.relative_to(ROOT)}:{n}")
    assert hits == [], hits[:20]


def test_storage_sentence_is_exact():
    assert NOT_STORED == STORAGE
    for rel in ["analyze.html", "docs/api.html", "index.html", "llms.txt", "llms-full.txt"]:
        assert STORAGE in (SITE / rel).read_text(), rel
    for p in text_files():
        t = p.read_text(errors="replace").lower()
        assert ("nothing is " + "stored or logged") not in t, p
        assert ("nothing is " + "stored") not in t, p


def test_sample_approvals_wording():
    page = (SITE / "packs/telecom-full.html").read_text()
    assert "sample approvals" in page and "SYNTHETIC sample data" in page
    m = json.loads((SITE / "reports/metrics.json").read_text())["telecom_full_pipeline"]
    assert "sample_approvals_usd" in m and "recovered_to_date_usd" not in m


def test_canonical_urls_and_synthetic_labels():
    for rel in ["llms.txt", "llms-full.txt", "sitemap.xml", "robots.txt", "docs/api.html", "review.html"]:
        t = (SITE / rel).read_text()
        assert "https://leakguard.bykeith.com" in t, rel
    assert "SYNTHETIC" in (SITE / "index.html").read_text()
    for rel in ["README.md", "REVIEW_GUIDE.md"]:
        assert "https://leakguard.bykeith.com" in (ROOT / rel).read_text(), rel


def call(url="/api/packs", headers=None):
    return handle("GET", url, headers or {}, b"", "https://example.test")


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    ratelimit.reset()
    monkeypatch.delenv(ratelimit.KEY_ENV, raising=False)
    yield
    ratelimit.reset()


def test_per_ip_limit_returns_429():
    h = {"x-real-ip": "203.0.113.7"}
    for i in range(ratelimit.LIMIT_PUBLIC):
        s, _, _, extra = call(headers=h)
        assert s == 200
        assert extra["X-RateLimit-Remaining"] == str(ratelimit.LIMIT_PUBLIC - i - 1)
    s, _, d, extra = call(headers=h)
    assert s == 429 and "Retry-After" in extra and json.loads(d)["error"] == "rate limit exceeded"
    assert call(headers={"x-real-ip": "203.0.113.8"})[0] == 200          # other IPs are separate


def test_window_resets():
    h = {"x-forwarded-for": "198.51.100.1, 10.0.0.1"}
    for _ in range(ratelimit.LIMIT_PUBLIC + 1):
        last = ratelimit.check(h, now=1000.0)
    assert not last[0]
    assert ratelimit.check(h, now=1000.0 + ratelimit.WINDOW)[0]


def test_api_key_gets_higher_limit(monkeypatch):
    monkeypatch.setenv(ratelimit.KEY_ENV, "k-" + "x" * 20)
    h = {"x-real-ip": "203.0.113.9", "x-api-key": "k-" + "x" * 20}
    for _ in range(ratelimit.LIMIT_PUBLIC + 5):
        assert call(headers=h)[0] == 200
    assert ratelimit.LIMIT_KEYED > ratelimit.LIMIT_PUBLIC
    wrong = {"x-real-ip": "203.0.113.10", "x-api-key": "wrong"}
    codes = [call(headers=wrong)[0] for _ in range(ratelimit.LIMIT_PUBLIC + 1)]
    assert codes[-1] == 429                                                 # a wrong key gets the normal per-IP limit


def test_key_ignored_when_not_configured():
    h = {"x-real-ip": "203.0.113.11", "x-api-key": "anything"}
    codes = [call(headers=h)[0] for _ in range(ratelimit.LIMIT_PUBLIC + 1)]
    assert codes[-1] == 429


def test_rewritten_api_paths_resolve():
    s, _, d, _ = call("/api/analyze?lg_path=/api/packs")
    assert s == 200 and len(json.loads(d)["packs"]) == 4
    s, _, d, _ = call("/api/analyze?lg_path=/api/schema/banking")
    assert s == 200 and json.loads(d)["pack"] == "banking"
