# Qualix monorepo: qualix-core (library), qualix-plugins/*, qualix-cli (the 'qualix' command),
# qualix-web. Every package is installed in editable mode with one pip call so they resolve
# each other locally.

PIP ?= python3 -m pip
PYTEST ?= python3 -m pytest -q
PLUGINS := $(wildcard qualix-plugins/*)
EDITABLE := -e "qualix-core[dev,postgresql,mariadb]" $(foreach p,$(PLUGINS),-e $(p)) \
            -e "qualix-cli[dev]" -e "qualix-web[dev]"

MYPY_TARGETS := qualix-core/src/qualix qualix-cli/src/qualix_cli qualix-web/src/qualix_web \
                $(foreach p,$(PLUGINS),$(p)/src/$(notdir $(p)))

.PHONY: help install frontend check test test-core test-cli test-web test-frontend test-vscode \
        vscode coverage \
        lint format typecheck versions docs docker dev-db hooks clean

help:
	@echo "make install        editable install of every package (+ test tools)"
	@echo "make frontend       build the web UI into qualix-web/src/qualix_web/static"
	@echo "make vscode         build the VS Code extension (qualix-vscode/*.vsix)"
	@echo "make check          everything CI checks: lint, types, versions, all tests"
	@echo "make test           all test suites (core, cli, web, frontend, vscode)"
	@echo "make test-core      qualix-core (engine, data model, plugins)"
	@echo "make test-cli       the qualix command"
	@echo "make test-web       qualix-web backend"
	@echo "make test-vscode    the VS Code extension: typecheck, lint, unit tests"
	@echo "make coverage       core and plugins with an HTML report (htmlcov/)"
	@echo "make lint           ruff: lint and formatting check (no changes)"
	@echo "make format         ruff: fix what can be fixed and format"
	@echo "make typecheck      mypy on every package"
	@echo "make docs           build the documentation site into docs/_build/html (Python 3.13+)"
	@echo "make hooks          install the git pre-commit hooks"
	@echo "make docker         build the qualix-web image"
	@echo "make dev-db         start the local MariaDB (dev/compose.yaml)"
	@echo "make clean          remove caches and build artifacts"

install:
	$(PIP) install $(EDITABLE)

frontend:
	cd qualix-web/frontend && npm ci && npm run build

vscode:
	cd qualix-vscode && npm ci && npm run package

test: test-core test-cli test-web test-frontend test-vscode

test-core:
	cd qualix-core && $(PYTEST)

test-cli:
	cd qualix-cli && $(PYTEST)

test-web:
	cd qualix-web && $(PYTEST)

test-frontend:
	cd qualix-web/frontend && npm run typecheck && npm run lint && npm run test

test-vscode:
	cd qualix-vscode && npm run typecheck && npm run lint && npm run test

coverage:
	cd qualix-core && $(PYTEST) --cov=qualix $(foreach p,$(PLUGINS),--cov=$(notdir $(p))) \
		--cov-report=html:../htmlcov --cov-report=term-missing

check: lint typecheck versions test

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

typecheck:
	mypy $(MYPY_TARGETS)

versions:
	python3 dev/check_versions.py

# The tools are in docs/requirements.txt, apart from the packages: they need a newer Python
docs:
	python3 -m sphinx -W --keep-going -E -b html docs docs/_build/html

hooks:
	pre-commit install

docker:
	docker build -f qualix-web/Dockerfile -t qualix-web .

dev-db:
	docker compose -f dev/compose.yaml up -d mariadb

clean:
	find . -type d -name __pycache__ -prune -not -path "./dev/*" -exec rm -rf {} +
	rm -rf build dist htmlcov docs/_build .coverage */.pytest_cache */src/*.egg-info qualix-plugins/*/src/*.egg-info
