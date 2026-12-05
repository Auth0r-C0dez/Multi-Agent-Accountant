.PHONY: run test eval lint
run:
	docker compose up --build
test:
	pytest tests -q
eval:
	python scripts/run_simulation.py
lint:
	python -m compileall -q src scripts tests
