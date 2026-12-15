PY ?= .venv/bin/python
export PYTHONPATH := src:.

.PHONY: setup data sample detect agent hard holdout eval test clean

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

hard:             ## hard dataset (subtle, overlapping leaks) -> data/hard/, then detectors
	$(PY) -m leakguard.datagen --config config/hard.toml --out data/hard
	$(PY) -m leakguard.detectors --db data/hard/leakguard.duckdb --out data/hard

holdout:          ## holdout dataset (generated after the Phase 4b detector freeze) -> data/holdout/
	$(PY) -m leakguard.datagen --config config/holdout.toml --out data/holdout

eval:             ## score detectors + agent on default and hard -> evals/results.md
	$(PY) -m evals.run --dataset default=data --dataset hard_dev=data/hard --dataset holdout=data/holdout

test:
	$(PY) -m pytest -q

clean:
	rm -rf data/leakguard.duckdb data/ground_truth.csv data/run_manifest.json
