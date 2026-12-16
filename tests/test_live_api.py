"""Live API (leakguard.universal.web.handle): the same code the Vercel functions run. No network, no server."""
import json
from pathlib import Path

import pytest

from leakguard.universal.core import COLUMN_TYPES
from leakguard.universal.service import SAMPLE_DIR, analyze
from leakguard.universal.web import handle

PACKS = ["telecom", "banking", "airports", "construction"]


def call(method, url, body=b"", ctype=None):
    headers = {"Content-Type": ctype} if ctype else {}
    status, content_type, data, _rl = handle(method, url, headers, body, "https://example.test")
    return status, content_type, data


def multipart(fields, files):
    b = "lgBOUNDARY"
    out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for k, (fname, data) in files.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\nContent-Type: text/csv\r\n\r\n'.encode() + data + b"\r\n"
    return out + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def sample_files(pack, tables=tuple(COLUMN_TYPES)):
    return {t: (f"{t}.csv", (SAMPLE_DIR / pack / f"{t}.csv").read_bytes()) for t in tables}


def test_packs_and_schema():
    s, ct, d = call("GET", "/api/packs")
    assert s == 200 and "json" in ct
    assert [p["pack"] for p in json.loads(d)["packs"]] == PACKS
    s, _, d = call("GET", "/api/schema/airport")             # alias
    sch = json.loads(d)
    assert s == 200 and sch["pack"] == "airports" and "concession_sales" in sch["items"]
    assert [c["name"] for c in sch["tables"]["charges"]["columns"]] == list(COLUMN_TYPES["charges"]) + ["approved_at", "beneficiary"]
    assert call("GET", "/api/schema?pack=banking")[0] == 200
    assert call("GET", "/api/schema/nope")[0] == 404


@pytest.mark.parametrize("pack", PACKS)
def test_sample_run_is_scored_and_marked_synthetic(pack):
    s, _, d = call("GET", f"/api/analyze?pack={pack}&sample=1")
    res = json.loads(d)
    assert s == 200 and res["synthetic"] and res["stored"] is False and res["mode"] == "sample"
    assert res["total_findings"] > 0 and set(res["evaluation"]) == {r["rule_id"] for r in res["by_rule"]}
    assert all(m["recall"] >= 0.7 for m in res["evaluation"].values())


@pytest.mark.parametrize("pack", PACKS)
def test_upload_of_sample_files_matches_sample_run(pack):
    body, ct = multipart({"pack": pack}, sample_files(pack))
    s, _, d = call("POST", "/api/analyze", body, ct)
    up = json.loads(d)
    ref = analyze(pack, sample=True)
    assert s == 200 and up["mode"] == "upload" and up["synthetic"] is False and "evaluation" not in up
    assert [f["affected_ids"] for f in up["findings"]] == [f["affected_ids"] for f in ref["findings"]]
    assert up["total_estimated_loss_usd"] == ref["total_estimated_loss_usd"]


def test_json_body_with_csv_text_and_optional_settlements():
    files = {t: (SAMPLE_DIR / "construction" / f"{t}.csv").read_text() for t in ("agreements", "events", "charges")}
    s, _, d = call("POST", "/api/analyze", json.dumps({"pack": "construction", "files": files}).encode(), "application/json")
    res = json.loads(d)
    assert s == 200 and res["rows"]["settlements"] == 0
    assert any("no settlements" in w for w in res["warnings"])


def test_json_sample_and_html_format():
    s, _, d = call("POST", "/api/analyze", b'{"pack": "banking", "sample": true}', "application/json")
    assert s == 200 and json.loads(d)["mode"] == "sample"
    s, ct, d = call("GET", "/api/analyze?pack=banking&sample=1&format=html")
    assert s == 200 and "text/html" in ct and b"findings" in d and b"SYNTHETIC" in d
    body, ctype = multipart({"pack": "banking", "format": "html"}, sample_files("banking", ("agreements", "events", "charges")))
    s, ct, d = call("POST", "/api/analyze", body, ctype)
    assert s == 200 and "text/html" in ct and b"not stored by the application" in d


def test_validation_errors():
    body, ct = multipart({"pack": "banking"}, sample_files("banking", ("events",)))
    s, _, d = call("POST", "/api/analyze", body, ct)
    assert s == 400 and "missing required" in json.loads(d)["error"]
    bad = (SAMPLE_DIR / "banking" / "events.csv").read_text().replace("qty,", "", 1).encode()
    files = sample_files("banking", ("agreements", "charges")) | {"events": ("events.csv", bad)}
    body, ct = multipart({"pack": "banking"}, files)
    s, _, d = call("POST", "/api/analyze", body, ct)
    assert s == 400 and "qty" in json.loads(d)["error"]
    files = sample_files("banking", ("agreements", "charges")) | {"events": ("events.csv", b"event_id,ts,counterparty,item,qty,value,source\nE1,not-a-date,A,wire_fee,1,0,system\n")}
    body, ct = multipart({"pack": "banking"}, files)
    s, _, d = call("POST", "/api/analyze", body, ct)
    assert s == 400 and "could not load" in json.loads(d)["error"]
    assert call("POST", "/api/analyze", b"x", "text/plain")[0] == 415
    assert call("GET", "/api/analyze?pack=mars&sample=1")[0] == 404
    assert call("GET", "/api/analyze")[0] == 200                       # usage doc


def test_uploads_leave_no_files(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    body, ct = multipart({"pack": "airports"}, sample_files("airports"))
    assert call("POST", "/api/analyze", body, ct)[0] == 200
    assert list(Path(tmp_path).iterdir()) == []


def test_live_engine_does_not_need_pandas():
    import subprocess
    import sys
    code = ("import sys; sys.modules['pandas'] = None; sys.modules['numpy'] = None\n"
            "from leakguard.universal.service import analyze\nprint(analyze('banking', sample=True)['total_findings'])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert out.returncode == 0, out.stderr
