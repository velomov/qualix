.PHONY: help install install-dev clean test lint format docs

help:
	@echo "Qualix Development Commands"
	@echo ""
	@echo "  make install        Install package"
	@echo "  make install-dev    Install with dev dependencies"
	@echo "  make test           Run tests"
	@echo "  make lint           Run linting checks"
	@echo "  make format         Format code"
	@echo "  make clean          Clean build artifacts"
	@echo "  make docs           Build documentation"
	@echo "  make all            Run all checks"

install:
	pip install -e .

install-dev:
	pip install -e ".[dev,docs]"

test:
	pytest -v

coverage:
	pytest --cov=qualix --cov-report=html --cov-report=term-missing

lint:
	flake8 src/qualix
	mypy src/qualix

format:
	black src/qualix
	isort src/qualix

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf build/ dist/ *.egg-info

docs:
	cd docs && make html
	@echo "Documentation built in docs/build/html/index.html"

all: format lint test

.PHONY: run-example run-example-validate
run-example:
	qualix run --config examples/qualix-sample.json

run-example-validate:
	qualix validate --config examples/qualix-sample.json

list-plugins:
	qualix list-plugins
