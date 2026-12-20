UV ?= uv
export UV_CACHE_DIR ?= .uv-cache

.PHONY: setup test demo eval schema design

setup:
	$(UV) sync --locked

test:
	.venv/bin/python -m pytest -q

demo:
	.venv/bin/python -m lab.demo

eval:
	.venv/bin/python -m lab.evaluate

schema:
	.venv/bin/agent schema > schemas/approval_package.schema.json

design:
	.venv/bin/python scripts/export_design.py
