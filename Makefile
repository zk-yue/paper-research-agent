PYTHON ?= python
SKILL_ZIP ?= dist/paper-research.zip

.PHONY: help install lint test build release-check check

help:
	@echo "install        Install skill and development dependencies"
	@echo "lint           Check Python formatting and imports"
	@echo "test           Run offline tests with temporary data"
	@echo "build          Package the skill for another project"
	@echo "release-check  Check source, history, and the skill archive"
	@echo "check          Run lint and tests"

install:
	$(PYTHON) -m pip install -e '.[dev]'

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

test:
	$(PYTHON) -m pytest

build:
	$(PYTHON) scripts/package_skill.py "$(SKILL_ZIP)"
	$(PYTHON) scripts/check_release.py --archive "$(SKILL_ZIP)"

release-check: build
	$(PYTHON) scripts/check_release.py
	$(PYTHON) scripts/check_release.py --history

check: lint test
