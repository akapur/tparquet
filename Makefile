# Local equivalents of .github/workflows/rust.yml. `make check` runs them all but the slow
# ones (fuzz-smoke, mutants). The C++ side has its own Makefile (cpp/Makefile).
OWN := -p tparquet-core -p tparquet-capi
JOBS ?= 2
CARGO := cargo
FUZZ_TIME ?= 60

.PHONY: check fmt fmt-check clippy test c-test check-fork fuzz-smoke mutants cpp-test

check: fmt-check clippy test c-test check-fork

fmt:
	$(CARGO) fmt $(OWN)

fmt-check:
	$(CARGO) fmt $(OWN) --check

clippy:
	$(CARGO) clippy -j $(JOBS) --no-deps $(OWN) --all-targets -- -D warnings

test:
	$(CARGO) test -j $(JOBS) $(OWN)

c-test:
	$(MAKE) -C rust/capi c-test

check-fork:
	scripts/check-cpp-fork.sh

# --target: cargo-fuzz defaults to the platform it was built for, and prebuilt cargo-fuzz
# binaries (as CI installs) are musl builds, for which nightly ships no sanitizer std
fuzz-smoke:
	cd rust/core && host=$$(rustc +nightly -vV | sed -n 's/^host: //p') && \
	for t in $$($(CARGO) +nightly fuzz list); do \
		$(CARGO) +nightly fuzz run --target $$host $$t -- -max_total_time=$(FUZZ_TIME) || exit 1; done

# cargo mutants exits 3 when some mutants only made the tests hang (a timeout). A hang is a
# detected mutant, so exit 3 is accepted, but only when no mutant was missed: cargo-mutants
# also exits 3 when there are both timeouts and missed mutants, so missed.txt is checked.
MUTANTS_OK = || { [ $$? -eq 3 ] && [ ! -s mutants.out/missed.txt ]; }

mutants:
	$(CARGO) mutants --workspace -j $(JOBS) $(MUTANTS_OK)

# the C++ library and the Arrow C++ fork (cpp/README.md)
cpp-test:
	$(MAKE) -C cpp test
