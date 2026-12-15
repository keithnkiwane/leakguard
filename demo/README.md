# Static read-only demo

Deployed at https://leakguard-demo-keith-442e.vercel.app (Vercel project leakguard-demo).

Regenerate the data from the real pipeline and eval outputs, then preview locally:

    PYTHONPATH=src:. python scripts/export_demo.py
    cd demo && python3 -m http.server 8765

demo/data/demo.json is a snapshot: overview totals, top 200 findings, 12 representative findings with evidence and tickets, and eval results for default, hard and holdout. All data is SYNTHETIC.
