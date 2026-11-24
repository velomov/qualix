# Qualix monorepo: qualix-core (library), qualix-plugins/*, qualix-cli (the 'qualix' command),
# qualix-web. Every package is installed in editable mode with one pip call so they resolve
# each other locally.

PIP ?= python3 -m pip
PYTEST ?= python3 -m pytest -q
PLUGINS := $(wildcard qualix-plugins/*)
EDITABLE := -e "qualix-core[dev,postgresql,mariadb]" $(foreach p,$(PLUGINS),-e $(p)) \
            -e "qualix-cli[dev]" -e "qualix-web[dev]"

.PHONY: help install frontend test test-core test-cli test-web test-frontend coverage lint \
        format docker dev-db clean

help:
	@echo "make install        editable install of every package (+ test tools)"
	@echo "make frontend       build the web UI into qualix-web/src/qualix_web/static"
	@echo "make test           all test suites (core, cli, web, frontend)"
	@echo "make test-core      qualix-core (engine, data model, plugins)"
	@echo "make test-cli       the qualix command"
	@echo "make test-web       qualix-web backend"
	@echo "make coverage       core and plugins with an HTML report (htmlcov/)"
	@echo "make lint / format  flake8 + mypy / black + isort"
	@echo "make docker         build the qualix-web image"
	@echo "make dev-db         start the local MariaDB (dev/compose.yaml)"
	@echo "make clean          remove caches and build artifacts"

install:
	$(PIP) install $(EDITABLE)

frontend:
	cd qualix-web/frontend && npm ci && npm run build

test: test-core test-cli test-web test-frontend

test-core:
	cd qualix-core && $(PYTEST)

test-cli:
	cd qualix-cli && $(PYTEST)

test-web:
	cd qualix-web && $(PYTEST)

test-frontend:
	cd qualix-web/frontend && npm run typecheck && npm run lint && npm run test

coverage:
	cd qualix-core && $(PYTEST) --cov=qualix $(foreach p,$(PLUGINS),--cov=$(notdir $(p))) \
		--cov-report=html:../htmlcov --cov-report=term-missing

lint:
	flake8 qualix-core/src qualix-cli/src qualix-web/src qualix-plugins
	mypy qualix-core/src/qualix

format:
	black qualix-core qualix-cli qualix-web/src qualix-web/tests qualix-plugins
	isort qualix-core qualix-cli qualix-web/src qualix-web/tests qualix-plugins

docker:
	docker build -f qualix-web/Dockerfile -t qualix-web .

dev-db:
	docker compose -f dev/compose.yaml up -d mariadb

clean:
	find . -type d -name __pycache__ -prune -not -path "./dev/*" -exec rm -rf {} +
	rm -rf build dist htmlcov .coverage */.pytest_cache */src/*.egg-info qualix-plugins/*/src/*.egg-info
