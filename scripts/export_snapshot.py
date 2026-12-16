"""Export real pipeline + eval outputs to site/data/snapshot.json for the static read-only snapshot.

    PYTHONPATH=src:. python scripts/export_snapshot.py

Everything comes from the same FastAPI app the dashboard uses (read-only findings DB, agent tickets) and from
evals/results.json. Nothing is typed in by hand. All data is SYNTHETIC."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from asgi_client import Client  # noqa: E402  (stdlib in-process ASGI client, same as the API tests)
from leakguard.api import create_app  # noqa: E402

LEAK_TYPES = ["unbilled_usage", "interconnect_bypass", "misrating", "prepaid_mismatch", "float_mismatch", "commission_abuse"]
PER_TYPE = 2          # representative findings per leak type
TOP_N = 200


def representatives(client: Client) -> list:
    """Top findings by loss for each leak type, preferring a different detector pattern for the second pick."""
    chosen = []
    for lt in LEAK_TYPES:
        items = client.get(f"/findings?leak_type={lt}&sort=loss_desc&limit=50").json()["items"]
        picks, kinds = [], set()
        for it in items:
            d = client.get(f"/findings/{it['id']}").json()
            kind = d["evidence"]["summary"].get("pattern") or d["evidence"]["summary"].get("kind") or ""
            if picks and kind in kinds:
                continue
            picks.append(d)
            kinds.add(kind)
            if len(picks) == PER_TYPE:
                break
        for it in items:                                   # fill up if patterns did not differ
            if len(picks) == PER_TYPE:
                break
            if it["id"] not in {p["finding"]["id"] for p in picks}:
                picks.append(client.get(f"/findings/{it['id']}").json())
        chosen += picks
    return chosen


def main() -> None:
    client = Client(create_app(ROOT / "data/leakguard.duckdb", ROOT / "data/agent", ROOT / "evals/results.json"))
    metrics = client.get("/metrics").json()
    evals = metrics.pop("eval_summary")
    top = client.get(f"/findings?sort=loss_desc&limit={TOP_N}").json()
    out = {
        "notice": "SYNTHETIC data. Mano Telecom is a fictional operator.",
        "metrics": metrics,
        "top_findings": top["items"],
        "details": {d["finding"]["id"]: d for d in representatives(client)},
        "evals": evals,
    }
    path = ROOT / "site/data/snapshot.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, separators=(",", ":"), default=str))
    print(f"wrote {path.relative_to(ROOT)}: {len(out['top_findings'])} top findings, {len(out['details'])} detail findings, "
          f"{path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
