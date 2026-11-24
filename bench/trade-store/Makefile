# The trade-store gate (docs/plans/2026-11-22-P2-trade-store-gate.md): the stock-pyarrow venv
# and the tests of the bench harness (harness/, a copy of ETL tmp/fmtbench; harness/README.md).
#
#   make -C bench/trade-store venv-stock    target/bench/venv-stock-cp314: stock pyarrow 26.0.1
#   make -C bench/trade-store harness-test  harness/test_*.py, each run as a script with PY_STOCK
ROOT := $(abspath ../..)
H := $(CURDIR)/harness
VENV_STOCK := $(ROOT)/target/bench/venv-stock-cp314
PY_STOCK ?= $(VENV_STOCK)/bin/python

.PHONY: venv-stock harness-test

$(VENV_STOCK)/bin/python:
	uv venv --python 3.14 $(VENV_STOCK)
	uv pip install --python $(VENV_STOCK)/bin/python pyarrow==26.0.1 polars==2.1.0 numpy==2.5.4 pytest

venv-stock: $(VENV_STOCK)/bin/python

# The tests are scripts (they print OK and exit non-zero on a failed assert), not pytest modules.
harness-test: $(PY_STOCK)
	set -e; for t in $(H)/test_*.py; do echo "=== $$(basename $$t)"; $(PY_STOCK) -u $$t; done
