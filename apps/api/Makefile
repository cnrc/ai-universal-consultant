.PHONY: help install install-dev run test test-cov lint

help:
	@echo "Available commands:"
	@echo "  make install       - Install production dependencies"
	@echo "  make install-dev   - Install development dependencies"
	@echo "  make run           - Run application"
	@echo "  make test          - Run tests"
	@echo "  make test-cov      - Run tests with coverage report"
	@echo "  make lint          - Run code linter"

install:
	pip install -r requirements.txt

install-dev:
	pip install -r requirements-dev.txt

run:
	python -m app.main

test:
	cd .. && pytest api/tests/ -v

test-cov:
	cd .. && pytest api/tests/ -v --cov=api/app --cov-report=term-missing --cov-report=html

lint:
	ruff check app/
