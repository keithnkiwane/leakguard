"""Live analysis service used by the HTTP API (stdlib + duckdb only, no pandas).

Uploaded files are written to a private temporary directory for the duration of one request, loaded into an
in-memory DuckDB, and deleted before the response is returned.
File contents are processed in memory and not stored by the application. The hosting platform keeps standard request logs."""
import csv
import datetime as _date
import io
import shutil
import tempfile
from pathlib import Path

from .core import (COLUMN_TYPES, OPTIONAL_CHARGE_COLUMNS, RULE_KINDS, STATUSES, connect_csv, detect, disputed_report,
                   evaluate, resolve_as_of, with_overbilling)
from .stats import MINUTES_PER_RECORD, from_rule_metrics, recall_ci
from .packs import PACKS

ALIASES = {"airport": "airports", "bank": "banking", "telco": "telecom"}
REQUIRED = ["agreements", "events", "charges"]          # settlements and approvers are optional
OPTIONAL = ["settlements", "approvers"]
SWEEP_TOLERANCES = [0.0, 0.005, 0.01, 0.02, 0.05, 0.10]   # tolerance_pct values for the tolerance sweep
MAX_BYTES = 4_400_000                                     # Vercel request bodies are capped at 4.5 MB
SAMPLE_DIR = Path(__file__).resolve().parent / "samples"
COLUMN_DOCS = {
    "agreement_id": "Unique id of the agreement / tariff line", "counterparty": "Customer, account, airline, tenant or project id",
    "item": "Billable item code (must match the pack's items)", "basis": "per_unit | pct_of_value | cost_plus",
    "rate": "per_unit: price per unit; pct_of_value: fraction of value (0.015 = 1.5%); cost_plus: markup fraction",
    "event_id": "Unique id of the event (usage, movement, timesheet, fee trigger...)", "ts": "Date, YYYY-MM-DD",
    "qty": "Units (minutes, tonnes, hours, pax...)", "value": "Money value of the event in USD (balance, notional, cost, sales)",
    "source": "system (normal events) | reported / measured (for revenue-share items)",
    "charge_id": "Unique id of the invoice / posting line", "due_ts": "Payment due date, YYYY-MM-DD",
    "amount": "Amount in USD", "status": "billed | waived | disputed | void | reversed | cancelled (void/reversed/cancelled do not count as billed; disputed is excluded from 'uncollected')",
    "approved_by": "Name of the approver for a waiver (blank if none)",
    "approved_at": "OPTIONAL. Date the waiver was approved, YYYY-MM-DD; an approval dated before the usage is invalid",
    "beneficiary": "OPTIONAL. Who benefits from the waiver; defaults to the charge's counterparty. An approver who is the beneficiary is invalid",
    "approver_id": "approvers.csv (OPTIONAL): one authorised approver per row; if given, a waiver approved by anyone else is invalid",
    "settlement_id": "Unique id of the payment",
}


class AnalyzeError(Exception):
    def __init__(self, status, message, details=None):
        super().__init__(message)
        self.status, self.message, self.details = status, message, details or {}


def get_pack(name):
    key = ALIASES.get((name or "").strip().lower(), (name or "").strip().lower())
    if key not in PACKS:
        raise AnalyzeError(404, f"unknown pack '{name}'", {"packs": sorted(PACKS)})
    return key, PACKS[key]


def pack_items(mod):
    return sorted({i for r in mod.RULES for i in r.items})


def packs_list(base=""):
    return {"synthetic_samples": True, "packs": [{
        "pack": k, "title": m.TITLE, "summary": m.SUMMARY, "rules": len(m.RULES), "items": pack_items(m),
        "schema": f"{base}/api/schema/{k}", "run_sample": f"{base}/api/analyze?pack={k}&sample=1",
        "page": f"{base}/packs/{k}", "templates": {t: f"{base}/templates/{k}/{t}.csv" for t in COLUMN_TYPES},
    } for k, m in PACKS.items()]}


def schema(name, base=""):
    key, mod = get_pack(name)
    return {
        "pack": key, "title": mod.TITLE, "summary": mod.SUMMARY, "currency": "USD", "date_format": "YYYY-MM-DD",
        "required_tables": REQUIRED, "optional_tables": OPTIONAL, "charge_statuses": list(STATUSES),
        "optional_columns": {"charges": {c: COLUMN_DOCS[c] for c in OPTIONAL_CHARGE_COLUMNS}},
        "parameters": {"as_of": "review date YYYY-MM-DD used by grace periods (unbilled, uncollected). Sample default: the pack's fixed as_of; "
                               "upload default: latest date in the uploaded data",
                       "tolerance_pct": "optional override of the rate/share tolerance for every rule (e.g. 0.02)",
                       "minutes_per_record": "ASSUMPTION for analyst hours (default 5)"},
        "backward_compatibility": "Files in the earlier format (charges without approved_at/beneficiary, no approvers.csv) still work.", "max_upload_bytes": MAX_BYTES,
        "items": pack_items(mod), "bases": ["per_unit", "pct_of_value", "cost_plus"],
        "tables": {t: {"meaning": mod.MAPPING.get(t, "Optional list of approvers allowed to approve waivers"),
                       "columns": [{"name": c, "type": ty, "doc": COLUMN_DOCS[c], "required": c not in OPTIONAL_CHARGE_COLUMNS}
                                   for c, ty in ({**cols, **OPTIONAL_CHARGE_COLUMNS} if t == "charges" else cols).items()],
                       "template": f"{base}/templates/{key}/{t}.csv", "sample": f"{base}/data/packs/{key}/{t}.csv"}
                   for t, cols in COLUMN_TYPES.items()},
        "rules": [r.describe() for r in with_overbilling(mod.RULES)], "rule_kinds": {k: v[1] for k, v in RULE_KINDS.items()},
        "join_keys": "events -> agreements on (counterparty, item); charges -> events on event_id; settlements -> charges on charge_id",
    }


def _check_header(table, data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AnalyzeError(400, f"{table}.csv is not UTF-8 text")
    header = next(csv.reader(io.StringIO(text)), [])
    header = [h.strip().lower() for h in header]
    missing = [c for c in COLUMN_TYPES[table] if c not in header]
    if missing:
        raise AnalyzeError(400, f"{table}.csv is missing columns: {', '.join(missing)}",
                           {"expected": list(COLUMN_TYPES[table]), "got": header})
    return text


def analyze(name, files=None, sample=False, as_of=None, tolerance_pct=None, minutes_per_record=None):
    """files: {table: bytes}. sample=True runs the pack's labeled SYNTHETIC sample and scores it against ground truth."""
    key, mod = get_pack(name)
    as_of_requested = bool(as_of)
    tmp = Path(tempfile.mkdtemp(prefix="lg-"))
    try:
        if sample or not files:
            if not sample:
                raise AnalyzeError(400, "send CSV files (agreements, events, charges, optional settlements) or sample=1")
            d = SAMPLE_DIR / key
            paths = {t: d / f"{t}.csv" for t in COLUMN_TYPES if (d / f"{t}.csv").exists()}
            as_of = as_of or getattr(mod, "AS_OF", None)
        else:
            files = {k.lower().removesuffix(".csv"): v for k, v in files.items() if v}
            unknown = sorted(set(files) - set(COLUMN_TYPES))
            if unknown:
                raise AnalyzeError(400, f"unknown table(s): {', '.join(unknown)}", {"tables": list(COLUMN_TYPES)})
            miss = [t for t in REQUIRED if t not in files]
            if miss:
                raise AnalyzeError(400, f"missing required file(s): {', '.join(miss)}", {"required": REQUIRED})
            if sum(len(v) for v in files.values()) > MAX_BYTES:
                raise AnalyzeError(413, f"upload too large (max {MAX_BYTES} bytes in total)")
            paths = {}
            for t, data in files.items():
                text = _check_header(t, data)
                paths[t] = tmp / f"{t}.csv"
                paths[t].write_text(text)
        if as_of:
            try:
                as_of = _date.date.fromisoformat(str(as_of)[:10]).isoformat()
            except ValueError:
                raise AnalyzeError(400, f"as_of must be a date YYYY-MM-DD, got '{as_of}'")
        try:
            tolerance_pct = None if tolerance_pct in (None, "") else float(tolerance_pct)
            minutes = MINUTES_PER_RECORD if minutes_per_record in (None, "") else float(minutes_per_record)
        except ValueError:
            raise AnalyzeError(400, "tolerance_pct and minutes_per_record must be numbers")
        if tolerance_pct is not None and not 0 <= tolerance_pct < 1:
            raise AnalyzeError(400, "tolerance_pct must be between 0 and 1 (0.01 = 1%)")
        try:
            con = connect_csv(paths)
        except AnalyzeError:
            raise
        except Exception as exc:  # bad dates / numbers
            raise AnalyzeError(400, "could not load the CSVs: " + str(exc).splitlines()[0][:300])
        rows = {t: con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0] for t in COLUMN_TYPES}
        q = lambda sql: con.execute(sql).fetchall()[0][0]  # noqa: E731
        items = pack_items(mod)
        quoted = ", ".join("'" + i + "'" for i in items)
        warnings = []
        n = q("SELECT count(*) FROM events e WHERE NOT EXISTS (SELECT 1 FROM agreements a WHERE a.counterparty = e.counterparty AND a.item = e.item)")
        if n:
            warnings.append(f"{n} events have no matching agreement (counterparty, item) and are ignored by price-based rules")
        n = q(f"SELECT count(*) FROM events WHERE item NOT IN ({quoted})")
        if n:
            warnings.append(f"{n} events use items this pack has no rule for (expected items: {', '.join(items)})")
        n = q("SELECT count(*) FROM charges c WHERE NOT EXISTS (SELECT 1 FROM events e WHERE e.event_id = c.event_id)")
        if n:
            warnings.append(f"{n} charges reference an event_id that is not in events")
        if rows["settlements"] == 0:
            warnings.append("no settlements: the 'uncollected' rule will treat every past-due charge as unpaid")
        as_of_used = resolve_as_of(con, as_of)
        if not as_of:
            warnings.append(f"as_of not given: using the latest date in the uploaded data, {as_of_used}. Pass as_of=YYYY-MM-DD to set the review date.")
        base_rules = with_overbilling(mod.RULES)
        rules = _with_tolerance(base_rules, tolerance_pct)
        findings = detect(con, rules, key, as_of_used)
        recoverable = [f for f in findings if f["category"] == "recoverable"]
        over = [f for f in findings if f["category"] == "overbilling_risk"]
        out = {"pack": key, "title": mod.TITLE, "mode": "sample" if sample else "upload", "synthetic": bool(sample),
               "stored": False, "deterministic": True, "rows": rows, "warnings": warnings,
               "as_of": as_of_used, "as_of_source": "request" if as_of_requested else ("pack config (fixed sample as_of)" if as_of else "latest date in the data (fallback)"),
               "thresholds": {r.id: dict(r.params) for r in rules},
               "tolerance_override_pct": tolerance_pct,
               "total_findings": len(recoverable), "total_estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in recoverable), 2),
               "overbilling_risk": {"findings": len(over), "records": sum(f["n_affected"] for f in over),
                                    "amount_usd": round(sum(f["estimated_loss_usd"] for f in over), 2),
                                    "note": "Charges above the agreed rate. Customer-overbilling risk, NOT counted as recoverable leakage."},
               "disputed": disputed_report(con, rules, as_of_used),
               "by_rule": [{"rule_id": r.id, "name": r.name, "kind": r.kind, "category": "overbilling_risk" if r.kind == "overbilling" else "recoverable",
                            "thresholds": dict(r.params),
                            "findings": sum(1 for f in findings if f["rule_id"] == r.id),
                            "records": sum(f["n_affected"] for f in findings if f["rule_id"] == r.id),
                            "estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in findings if f["rule_id"] == r.id), 2)}
                           for r in rules],
               "findings": sorted(findings, key=lambda f: -f["estimated_loss_usd"])}
        if sample:
            out["notice"] = "SYNTHETIC sample data generated by LeakGuard with labeled ground truth."
            with open(SAMPLE_DIR / key / "ground_truth.csv", newline="") as fh:
                gt = list(csv.DictReader(fh))
            ev = evaluate(con, rules, findings, gt)
            out["evaluation"] = {}
            for k, s in ev.items():
                lo, hi = recall_ci(s)
                out["evaluation"][k] = {m: (round(v, 4) if isinstance(v, float) else v) for m, v in s.items()}
                out["evaluation"][k]["recall_wilson95"] = [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)]
            rec_ids = [r.id for r in rules if r.kind != "overbilling"]
            out["workload"] = {k: (round(v, 4) if isinstance(v, float) else v)
                               for k, v in from_rule_metrics([ev[i] for i in rec_ids], minutes).items()}
            out["tolerance_sweep"] = tolerance_sweep(con, base_rules, gt, as_of_used)
        con.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _with_tolerance(rules, tolerance_pct):
    if tolerance_pct is None:
        return rules
    from dataclasses import replace
    return [replace(r, params={**r.params, "tolerance_pct": tolerance_pct}) if "tolerance_pct" in r.params else r for r in rules]


def tolerance_sweep(con, rules, gt, as_of) -> dict:
    """Precision/recall of each tolerance-based rule at several tolerance_pct values (SYNTHETIC sample)."""
    out = {}
    for r in rules:
        if "tolerance_pct" not in r.params:
            continue
        rows = []
        for t in sorted(set(SWEEP_TOLERANCES + [r.params["tolerance_pct"]])):
            rr = _with_tolerance([r], t)
            f = detect(con, rr, "sweep", as_of)
            m = evaluate(con, rr, f, gt)[r.id]
            tp = round((m["precision"] or 0) * m["flagged_records"])
            rows.append({"tolerance_pct": t, "configured": t == r.params["tolerance_pct"], "flagged_records": m["flagged_records"],
                         "false_positive_records": m["flagged_records"] - tp,
                         "precision": None if m["precision"] is None else round(m["precision"], 4),
                         "recall": None if m["recall"] is None else round(m["recall"], 4)})
        out[r.id] = rows
    return out



