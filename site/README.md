# Deployed site (live app)

Deployed at https://leakguard.bykeith.com (Vercel project leakguard). Built by scripts/build_site.py:

- api/analyze.py: Vercel Python function (stdlib + duckdb, see requirements.txt) that serves every /api/* path. It calls leakguard/universal/web.py, a vendored copy of src/leakguard/universal created at build time (gitignored here).
- *.html: server-rendered pages (no JavaScript). llms.txt, llms-full.txt, robots.txt, sitemap.xml.
- templates/<pack>/*.csv: upload templates. leakguard/universal/samples/<pack>/*.csv: labeled SYNTHETIC samples, served at /data/packs/<pack>/. reports/*.json: snapshot results.
- data/snapshot.json: telecom full-pipeline snapshot (scripts/export_snapshot.py).

    PYTHONPATH=src:. python scripts/build_site.py
    PYTHONPATH=src:. python scripts/serve_live.py      # http://localhost:8765

File contents are processed in memory and not stored by the application. The hosting platform keeps standard request logs. All sample data is SYNTHETIC.
