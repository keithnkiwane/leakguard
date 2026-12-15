"""python -m leakguard.mcp --db data/leakguard.duckdb [--audit-dir data/agent]"""
import argparse

from .server import serve
from .tools import ReadOnlyTools


def main() -> None:
    ap = argparse.ArgumentParser(description="LeakGuard read-only MCP server (stdio)")
    ap.add_argument("--db", default="data/leakguard.duckdb")
    ap.add_argument("--audit-dir", default=None, help="if set, every tool call is written to the audit log")
    a = ap.parse_args()
    audit = None
    if a.audit_dir:
        from ..audit import AuditLog
        audit = AuditLog(a.audit_dir)
    serve(ReadOnlyTools(a.db), audit=audit)


if __name__ == "__main__":
    main()
