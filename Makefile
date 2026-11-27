.PHONY: check format

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src/ scripts/
	uv run python scripts/check_line_limits.py

format:
	uv run ruff format .
	uv run ruff check --fix .
