#!/bin/sh
# One entry point for every step. "all" = data (default dataset), then detect, then agent drafts.
set -e
case "$1" in
  all)
    python -m leakguard.datagen --config config/default.toml --out data
    python -m leakguard.detectors --db data/leakguard.duckdb --out data
    python -m leakguard.agent run --db data/leakguard.duckdb
    ;;
  api)       exec python -m leakguard.api --host 0.0.0.0 --port 8000 ;;
  dashboard) exec python -m streamlit run src/leakguard/dashboard/app.py --server.address 0.0.0.0 --server.port 8501 ;;
  *)         exec "$@" ;;
esac
