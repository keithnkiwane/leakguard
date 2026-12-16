"""HTTP layer for the live API (stdlib only). Used by the Vercel functions in site/api/*.py, by the local dev
server (scripts/serve_live.py) and by the tests. Routes:

  GET  /api/packs                       list packs
  GET  /api/schema/<pack>               columns, types, items, rules, template + sample CSV links
  GET  /api/analyze?pack=P&sample=1     run the labeled SYNTHETIC sample (add &format=html for a page)
  POST /api/analyze                     multipart/form-data (pack, files agreements/events/charges/settlements, sample, format)
                                        or JSON {"pack": "...", "sample": true} / {"pack": "...", "files": {"events": "<csv text>", ...}}
"""
import html
import json
from email.parser import BytesParser
from email.policy import HTTP
from urllib.parse import parse_qs, urlsplit

from .service import MAX_BYTES, AnalyzeError, analyze, packs_list, schema

e = html.escape
from . import ratelimit  # noqa: E402

NOT_STORED = "File contents are processed in memory and not stored by the application. The hosting platform keeps standard request logs."
RL_WINDOW, RL_PUBLIC, RL_KEYED = ratelimit.WINDOW, ratelimit.LIMIT_PUBLIC, ratelimit.LIMIT_KEYED
RL_NOTE = ("Two layers. (1) Vercel Firewall: a platform rule shared across all instances denies any IP that sends more than "
           f"{RL_KEYED} requests per {RL_WINDOW} s to /api/*. (2) In the function: {RL_PUBLIC} requests per {RL_WINDOW} s per IP, or "
           f"{RL_KEYED} with a valid X-API-Key. Layer 2 is best effort: its counters live in the memory of one serverless instance, "
           "and instances do not share memory, so the effective per-instance limit can be higher, up to the firewall ceiling.")


def usage(base):
    return {"name": "LeakGuard live API", "deterministic": True, "stored": False, "privacy": NOT_STORED,
            "rate_limit": {"per_ip": {"requests": RL_PUBLIC, "window_seconds": RL_WINDOW},
                           "with_api_key": {"requests": RL_KEYED, "window_seconds": RL_WINDOW, "header": "X-API-Key",
                                            "note": "optional; only active if the operator sets LEAKGUARD_LIVE_API_KEY"},
                           "honest_limit": RL_NOTE},
            "endpoints": {"GET /api/packs": f"{base}/api/packs", "GET /api/schema/<pack>": f"{base}/api/schema/banking",
                          "GET /api/analyze?pack=<pack>&sample=1": f"{base}/api/analyze?pack=banking&sample=1",
                          "POST /api/analyze": "multipart/form-data fields: pack, agreements, events, charges, settlements (CSV files), "
                                               "optional sample=1, format=json|html. Or JSON body {pack, sample} / {pack, files: {table: csv_text}}"},
            "example": f"curl -X POST {base}/api/analyze -F pack=banking -F agreements=@agreements.csv -F events=@events.csv "
                       f"-F charges=@charges.csv -F settlements=@settlements.csv",
            "max_upload_bytes": MAX_BYTES}


def _truthy(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def parse_body(headers, body):
    """Return (fields, files) from a JSON or multipart body."""
    ctype = headers.get("content-type", "")
    fields, files = {}, {}
    if not body:
        return fields, files
    if "application/json" in ctype:
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception:
            raise AnalyzeError(400, "body is not valid JSON")
        for k, v in data.items():
            if k == "files" and isinstance(v, dict):
                files = {t: (c.encode("utf-8") if isinstance(c, str) else b"") for t, c in v.items()}
            else:
                fields[k] = v
    elif "multipart/form-data" in ctype:
        msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            data = part.get_payload(decode=True) or b""
            if part.get_filename() is not None:
                if data:
                    files[name] = data
            else:
                fields[name] = data.decode("utf-8", "replace")
    elif "application/x-www-form-urlencoded" in ctype:
        fields = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
    else:
        raise AnalyzeError(415, "send multipart/form-data or application/json")
    return fields, files


def handle(method, url, headers, body=b"", base=""):
    """Return (status, content_type, bytes, extra_headers). headers: dict with lower-case keys."""
    headers = {k.lower(): v for k, v in headers.items()}
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    if query.get("lg_path"):                 # set by the deployment rewrites so every /api/* call reaches one function
        path = query["lg_path"].rstrip("/")
    want_html = query.get("format") == "html"
    extra = {}
    if method != "OPTIONS":
        allowed, limit, remaining, retry, _ = ratelimit.check(headers)
        extra = {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(remaining)}
        if not allowed:
            extra["Retry-After"] = str(retry)
            msg = {"error": "rate limit exceeded", "limit": limit, "window_seconds": RL_WINDOW, "retry_after_seconds": retry,
                   "honest_limit": RL_NOTE}
            if want_html:
                return 429, "text/html; charset=utf-8", shell_html("Rate limit", f"<h1>Rate limit exceeded</h1><p>Try again in {retry} seconds.</p>").encode(), extra
            st, ct, data = _json(429, msg)
            return st, ct, data, extra
    st, ct, data = _route(method, path, query, headers, body, base, want_html)
    return st, ct, data, extra


OPTS = ("as_of", "tolerance_pct", "minutes_per_record")


def _opts(src):
    return {k: src.get(k) for k in OPTS if src.get(k) not in (None, "")}


def _route(method, path, query, headers, body, base, want_html):
    try:
        if method == "OPTIONS":
            return 204, "text/plain", b""
        if path.endswith("/api/packs"):
            return _json(200, packs_list(base))
        if "/api/schema" in path:
            name = query.get("pack") or (path.rsplit("/", 1)[-1] if not path.endswith("/api/schema") else "")
            if not name:
                return _json(200, packs_list(base))
            return _json(200, schema(name, base))
        if path.endswith("/api/analyze"):
            if method == "GET":
                if not query.get("pack"):
                    return _json(200, usage(base))
                res = analyze(query["pack"], sample=_truthy(query.get("sample", "0")), **_opts(query))
                return _page(res) if want_html else _json(200, res)
            if method == "POST":
                if len(body) > MAX_BYTES + 100_000:
                    raise AnalyzeError(413, f"upload too large (max {MAX_BYTES} bytes)")
                fields, files = parse_body(headers, body)
                want_html = want_html or fields.get("format") == "html"
                pack = fields.get("pack") or query.get("pack")
                sample = _truthy(fields.get("sample", query.get("sample", "0"))) and not files
                res = analyze(pack, files=files, sample=sample, **_opts({**query, **{k: v for k, v in fields.items() if k in OPTS}}))
                return _page(res) if want_html else _json(200, res)
            return _json(405, {"error": "method not allowed"})
        return _json(404, {"error": "not found", **usage(base)})
    except AnalyzeError as exc:
        if want_html:
            return 400 if exc.status < 500 else exc.status, "text/html; charset=utf-8", shell_html(
                "Could not analyze", f"<h1>Could not analyze</h1><p>{e(exc.message)}</p><pre>{e(json.dumps(exc.details, indent=1))}</pre>"
                                     '<p><a href="/analyze">Back to the analyzer</a></p>').encode()
        return _json(exc.status, {"error": exc.message, **exc.details})


def _json(status, obj):
    return status, "application/json; charset=utf-8", json.dumps(obj, indent=1, default=str).encode()


def shell_html(title, body):
    nav = "".join(f'<a href="{h}">{t}</a>' for h, t in [("/", "Overview"), ("/analyze", "Analyze (live)"), ("/packs/telecom", "Telecom pack"),
                                                        ("/packs/banking", "Banking pack"), ("/packs/airports", "Airports pack"),
                                                        ("/packs/construction", "Construction pack"), ("/packs/telecom-full", "Telecom full pipeline"),
                                                        ("/evaluation", "Evaluation"), ("/review", "Review guide (for AI)"),
                                                        ("/docs/api", "API docs"), ("/llms.txt", "llms.txt")])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} | LeakGuard</title><link rel="stylesheet" href="/style.css"></head><body>
<div class="banner"><strong>LeakGuard</strong> universal revenue-leakage engine &middot; <strong>{e(NOT_STORED)}</strong></div>
<div class="layout"><nav class="side"><div class="brand">LeakGuard</div>{nav}</nav><main>{body}</main></div></body></html>"""


def _usd(x):
    return f"USD {x:,.2f}"


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def render(res):
    notice = (f"<p><strong>{e(res['notice'])}</strong></p>" if res.get("synthetic")
              else f"<p><strong>Your uploaded data.</strong> {e(NOT_STORED)}</p>")
    warn = "".join(f"<li>{e(w)}</li>" for w in res["warnings"])
    by_rule = "".join(f"<tr><td><code>{e(r['rule_id'])}</code></td><td>{e(r['name'])}</td><td><code>{e(r['kind'])}</code></td>"
                      f"<td>{r['findings']}</td><td>{r['records']}</td><td>{_usd(r['estimated_loss_usd'])}</td>"
                      + ((lambda m: f"<td>{_pct(m['precision'])}</td><td>{_pct(m['recall'])}</td><td>{_pct(m['recall_wilson95'][0])} - {_pct(m['recall_wilson95'][1])}</td>"
                                     f"<td>{m['incidents']}</td><td>{_pct(m['caught_loss_pct'])}</td>")(res['evaluation'][r['rule_id']])
                         if "evaluation" in res else "")
                      + f"<td><code>{e(json.dumps(r.get('thresholds', {})))}</code></td>" + "</tr>"
                      for r in res["by_rule"])
    ev_head = "<th>Precision</th><th>Recall</th><th>Recall 95% CI (Wilson)</th><th>Incidents</th><th>Caught (vs ground truth)</th>" if "evaluation" in res else ""
    rows = "".join(f"<tr><td>{e(f['id'])}</td><td>{e(f['rule'])}</td><td>{e(str(f['counterparty']))}</td><td>{f['n_affected']}</td>"
                   f"<td>{_usd(f['estimated_loss_usd'])}</td><td>{e(', '.join(map(str, f['affected_ids'][:8])))}{' ...' if f['n_affected'] > 8 else ''}</td></tr>"
                   for f in res["findings"][:100])
    return f"""<h1>{e(res['title'])}: {res['total_findings']} findings, {_usd(res['total_estimated_loss_usd'])} estimated leakage</h1>{notice}
<p>Review date (as_of): <strong>{e(res['as_of'])}</strong> ({e(res['as_of_source'])}). Mode: {e(res['mode'])}. Rows loaded: {e(', '.join(f'{k} {v:,}' for k, v in res['rows'].items()))}. Deterministic: same input, same output.</p>
{f'<h2>Data warnings</h2><ul>{warn}</ul>' if warn else ''}
<p>Totals above count recoverable leakage only. <strong>Overbilling risk</strong> (charged above the agreed rate, not recoverable): {res['overbilling_risk']['findings']} findings, {_usd(res['overbilling_risk']['amount_usd'])}.
<strong>Disputed</strong> charges excluded from 'uncollected': {res['disputed']['count']}, {_usd(res['disputed']['open_amount_usd'])} open.</p>
<h2>By rule</h2><table><thead><tr><th>Rule</th><th>Name</th><th>Kind</th><th>Findings</th><th>Records</th><th>Estimated loss</th>{ev_head}<th>Thresholds</th></tr></thead><tbody>{by_rule}</tbody></table>
<h2>Findings (largest first{', first 100' if res['total_findings'] > 100 else ''})</h2>
<table><thead><tr><th>Finding</th><th>Rule</th><th>Counterparty</th><th>Records</th><th>Estimated loss</th><th>Affected ids</th></tr></thead><tbody>{rows}</tbody></table>
<p>Same result as JSON: POST the same request without format=html, or <a href="/api/analyze?pack={e(res['pack'])}&amp;sample=1">GET the sample as JSON</a>. <a href="/analyze">Run another analysis</a>.</p>"""


def _page(res):
    return 200, "text/html; charset=utf-8", shell_html(f"{res['title']} analysis", render(res)).encode()
