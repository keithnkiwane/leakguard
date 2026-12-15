PY ?= .venv/bin/python
export PYTHONPATH := src

.PHONY: setup data sample detect agent test clean

setup:            ## create venv and install dependencies
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

data:             ## full synthetic dataset: 50k subscribers x 90 days -> data/
	$(PY) -m leakguard.datagen --config config/default.toml --out data

sample:           ## small committed sample (CSV) -> data/sample/
	$(PY) -m leakguard.datagen --config config/small.toml --out data/sample --csv && rm -f data/sample/leakguard.duckdb

detect:           ## run reconciliation + all detectors on data/leakguard.duckdb
	$(PY) -m leakguard.detectors --db data/leakguard.duckdb --out data

agent:            ## draft tickets for all findings with the offline mock LLM
	$(PY) -m leakguard.agent run

test:
	$(PY) -m pytest -q

clean:
	rm -rf data/leakguard.duckdb data/ground_truth.csv data/run_manifest.json
