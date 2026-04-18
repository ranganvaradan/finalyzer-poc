.PHONY: install seed run test test-golden lint fmt clean serve demo

install:
	pip install -e '.[dev]'

seed:
	finalyzer-lite seed

run:
	finalyzer-lite run-period --entity TVS --period Mar25

demo:
	finalyzer-lite seed
	finalyzer-lite onboard --entity TVS --period Mar25
	finalyzer-lite run-period --entity TVS --period Mar25
	finalyzer-lite show --entity TVS --period Mar25 --note 2
	finalyzer-lite show --entity TVS --period Mar25 --note 7
	finalyzer-lite show --entity TVS --period Mar25 --note 14
	finalyzer-lite show --entity TVS --period Mar25 --note 32

serve:
	finalyzer-lite serve

test:
	pytest -v

test-golden:
	pytest -v tests/test_golden.py

lint:
	ruff check backend/src tests

fmt:
	ruff format backend/src tests
	ruff check --fix backend/src tests

clean:
	rm -rf build dist *.egg-info .pytest_cache .ruff_cache .mypy_cache
	rm -f finalyzer.sqlite
	rm -rf out runs
