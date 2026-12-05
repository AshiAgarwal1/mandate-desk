.PHONY: run test local benchmark

run:
	docker build -t mandate-desk . && docker run --rm -p 8000:8000 mandate-desk

test:
	PYTHONPATH=src python -m pytest -q

local:
	PYTHONPATH=src python -m pms.cli && PYTHONPATH=src uvicorn pms.api:app --host 0.0.0.0 --port 8000

benchmark:
	PYTHONPATH=src python scripts/benchmark.py
