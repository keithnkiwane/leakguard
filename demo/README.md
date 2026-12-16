# Deployed site (live app)

Deployed at https://leakguard-demo-keith-442e.vercel.app (Vercel project leakguard-demo). Built by scripts/build_site.py:

- api/*.py: Vercel Python functions (stdlib + duckdb, see requirements.txt). They call leakguard/universal/web.py, a vendored copy of src/leakguard/universal created at build time (gitignored here).
- *.html: server-rendered pages (no JavaScript). llms.txt, llms-full.txt, robots.txt, sitemap.xml.
- templates/<pack>/*.csv: upload templates. data/packs/<pack>/*.csv: labeled SYNTHETIC samples. reports/*.json: snapshot results.
- data/demo.json: telecom full-pipeline snapshot (scripts/export_demo.py).

    PYTHONPATH=src:. python scripts/build_site.py
    PYTHONPATH=src:. python scripts/serve_live.py      # http://localhost:8765

Uploaded files are processed in memory for one request and deleted. Nothing is stored. All sample data is SYNTHETIC.
