.PHONY: help install install-dev test test-unit test-integration coverage lint format clean check-example all

PACKAGES = src/qualix extensions

help:
	@echo "Qualix development commands"
	@echo ""
	@echo "  make install           Install qualix and the bundled plugins"
	@echo "  make install-dev       Install with test and lint tools"
	@echo "  make test              All tests (external services are skipped when unreachable)"
	@echo "  make test-unit         Fast unit tests only"
	@echo "  make test-integration  Engine, CLI and SQLite end-to-end tests"
	@echo "  make coverage          Tests with an HTML coverage report (htmlcov/)"
	@echo "  make lint              flake8 + mypy"
	@echo "  make format            black + isort"
	@echo "  make check-example     Validate examples/qualix.toml"
	@echo "  make clean             Remove build artifacts and caches"

install:
	pip install -e ".[extensions]"

install-dev:
	pip install -e ".[dev,extensions]"

test:
	pytest -q

test-unit:
	pytest -q -m unit

test-integration:
	pytest -q -m integration

coverage:
	pytest -q --cov=qualix --cov=qualix_junit --cov=qualix_gcov --cov=qualix_cppcheck \
		--cov=qualix_lizard --cov=qualix_gcc --cov=qualix_graphviz --cov=qualix_confluence \
		--cov-report=html --cov-report=term-missing

lint:
	flake8 $(PACKAGES)
	mypy src/qualix

format:
	black $(PACKAGES) tests
	isort $(PACKAGES) tests

check-example:
	qualix check -c examples/qualix.toml

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf build/ dist/ *.egg-info src/*.egg-info extensions/*/src/*.egg-info htmlcov .coverage

all: format lint test
