PY ?= python

.PHONY: eda fixtures test

eda:  ## Phase 1
	$(PY) -m src.eval.eda

fixtures:  ## Phase 2
	$(PY) -m tests.fixtures.build_fixtures

test:  ## Phase 2
	$(PY) -m pytest -q tests

templates:  ## Phase 3
	$(PY) -m src.annotation.templates

blind: templates  ## Phase 3
	$(PY) -m src.annotation.export_blind
