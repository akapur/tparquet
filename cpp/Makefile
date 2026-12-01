# C and C++: the patched Arrow C++ (cpp/arrow), the tparquet C++ library, its tests, the
# libFuzzer targets and the mutation check. Everything builds under target/cpp; the Arrow
# builds are incremental (and ccache'd when ccache is installed), so re-runs are fast.
#
#   make -C cpp build        Arrow (release) + libtparquet_read + the library, CLI and tests
#   make -C cpp test         the tests (gtest), the C smoke test of rust/cread
#   make -C cpp arrow-python  the Arrow build pyarrow needs (build.sh python)
#   make -C cpp pyarrow      the pyarrow wheel on the fork (build-pyarrow.sh), PYTHON=interpreter
#   make -C cpp pyarrow-venv target/cpp/venv-fork-<tag>: the wheel, pytest, numpy, polars
#   make -C cpp pyarrow-test the tests of the fork's pyarrow (arrow/python-tests) in that venv
#   make -C cpp tpq-query    bench/trade-store/cpp/tpq_query on the python variant's install
#   make -C cpp tpq-query-test  its tests (test_tpq_query.py) in the fork venv
#   make -C cpp asan         Arrow and the tests with clang, ASan and UBSan; runs the tests
#   make -C cpp fuzz-smoke   both libFuzzer targets for FUZZ_TIME seconds each (default 60)
#   make -C cpp mutants      the mutation check of the fork's changed functions (cpp/mutation)
#   make -C cpp downstream   installs the package and builds cpp/examples/downstream with it
#   make -C cpp check-fork   scripts/check-cpp-fork.sh
ROOT := $(abspath ..)
T := $(ROOT)/target/cpp
JOBS ?= 3
FUZZ_TIME ?= 60
CARGO ?= cargo
READ_LIB := $(ROOT)/target/release/libtparquet_read.so
READ_INC := $(ROOT)/rust/cread/include
# the pyarrow wheel: the interpreter it is built for, its tag (cp314) and the wheel's version,
# whose single definition is in build-pyarrow.sh
PYTHON ?= $(shell uv python find 3.14)
PYTAG = $(shell $(PYTHON) -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')
PYARROW_VERSION := $(shell sed -n 's/^version=//p' arrow/build-pyarrow.sh)
VENV = $(T)/venv-fork-$(PYTAG)
# Every C/C++ dependency (gtest included) comes from vcpkg in manifest mode (vcpkg.json).
# vcpkg builds ports with the cmake it pins, not the system's (cmake 4.5 fails boost-locale)
export VCPKG_FORCE_DOWNLOADED_BINARIES := 1
VCPKG := -DCMAKE_TOOLCHAIN_FILE=$(VCPKG_ROOT)/scripts/buildsystems/vcpkg.cmake \
	-DVCPKG_TARGET_TRIPLET=x64-linux-release -DVCPKG_MANIFEST_DIR=$(ROOT)/cpp \
	-DVCPKG_INSTALLED_DIR=$(T)/vcpkg_installed
# Ubuntu's GCC predefines _FORTIFY_SOURCE=3, which slows Arrow's string kernels about 3x;
# the release builds turn it off as arrow/build.sh does (the reasons and figures are there)
NOFORTIFY := '-DCMAKE_C_FLAGS=-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0' \
	'-DCMAKE_CXX_FLAGS=-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0'
COMMON := -G Ninja -DTPARQUET_READ_LIB=$(READ_LIB) -DTPARQUET_READ_INCLUDE_DIR=$(READ_INC) $(VCPKG)
# ASan: Rust's allocator and the Arrow pools free at exit what they own; leaks of the test
# process itself are still reported
ASAN_ENV := ASAN_OPTIONS=detect_leaks=1:abort_on_error=1:strict_string_checks=1 \
	UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1

.PHONY: arrow arrow-asan arrow-python pyarrow pyarrow-venv pyarrow-test tpq-query tpq-query-test rust build test asan fuzz-build fuzz-smoke mutants install downstream \
	check-fork clean

arrow: rust
	JOBS=$(JOBS) arrow/build.sh release

arrow-asan: rust
	JOBS=$(JOBS) arrow/build.sh asan

arrow-python: rust
	JOBS=$(JOBS) arrow/build.sh python

pyarrow: arrow-python
	JOBS=$(JOBS) arrow/build-pyarrow.sh $(PYTHON)

pyarrow-venv:
	uv venv --clear --python $(PYTHON) $(VENV)
	uv pip install --python $(VENV)/bin/python $(T)/wheels/pyarrow-$(PYARROW_VERSION)-$(PYTAG)-*.whl \
	  pytest numpy==2.5.4 polars==2.1.0

pyarrow-test:
	$(VENV)/bin/python -m pytest $(ROOT)/cpp/arrow/python-tests

# the C++ query tool of P2's benchmark; links the shared Arrow install, so no vcpkg
tpq-query:
	cmake -S $(ROOT)/bench/trade-store/cpp -B $(T)/build-tpq-query -G Ninja \
	  -DCMAKE_BUILD_TYPE=Release $(NOFORTIFY) -DCMAKE_PREFIX_PATH=$(T)/arrow-python/install
	cmake --build $(T)/build-tpq-query -j $(JOBS)

tpq-query-test: tpq-query
	TPQ_QUERY=$(T)/build-tpq-query/tpq_query $(VENV)/bin/python -m pytest \
	  $(ROOT)/bench/trade-store/cpp/test_tpq_query.py

rust:
	$(CARGO) build --release -j $(JOBS) -p tparquet-capi -p tparquet-cread

build: arrow
	cmake -S . -B $(T)/build-release $(COMMON) -DCMAKE_BUILD_TYPE=RelWithDebInfo $(NOFORTIFY) \
	  -DCMAKE_PREFIX_PATH=$(T)/arrow-release/install -DCMAKE_INSTALL_PREFIX=$(T)/install
	cmake --build $(T)/build-release -j $(JOBS)

test: build
	$(T)/build-release/tparquet-tests
	$(MAKE) -C ../rust/cread c-test

asan: arrow-asan
	cmake -S . -B $(T)/build-asan $(COMMON) -DCMAKE_BUILD_TYPE=Debug \
	  -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ -DTPARQUET_SANITIZE=ON \
	  -DCMAKE_PREFIX_PATH=$(T)/arrow-asan/install
	cmake --build $(T)/build-asan -j $(JOBS)
	$(ASAN_ENV) TPARQUET_PROPERTY_CASES=200 $(T)/build-asan/tparquet-tests

fuzz-build: arrow-asan
	cmake -S . -B $(T)/build-fuzz $(COMMON) -DCMAKE_BUILD_TYPE=Debug \
	  -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ -DTPARQUET_SANITIZE=ON \
	  -DTPARQUET_FUZZ=ON -DTPARQUET_BUILD_TESTS=OFF -DCMAKE_PREFIX_PATH=$(T)/arrow-asan/install
	cmake --build $(T)/build-fuzz -j $(JOBS)

# seeds: the payload vectors (prefixed with their expected size) and the vector files
fuzz-smoke: fuzz-build
	rm -rf $(T)/fuzz && mkdir -p $(T)/fuzz/payloads $(T)/fuzz/files $(T)/fuzz/artifacts
	python3 fuzz/seeds.py $(ROOT)/testdata $(T)/fuzz/payloads
	cp $(ROOT)/testdata/files/*.parquet $(T)/fuzz/files/
	$(ASAN_ENV) $(T)/build-fuzz/pcodec_decompress_fuzz -max_total_time=$(FUZZ_TIME) \
	  -artifact_prefix=$(T)/fuzz/artifacts/ $(T)/fuzz/payloads
	$(ASAN_ENV) $(T)/build-fuzz/parquet_read_fuzz -max_total_time=$(FUZZ_TIME) -rss_limit_mb=4096 \
	  -artifact_prefix=$(T)/fuzz/artifacts/ $(T)/fuzz/files

mutants: build
	python3 mutation/run.py --root $(ROOT) --jobs $(JOBS)

install: build
	cmake --install $(T)/build-release

downstream: install
	cmake -S examples/downstream -B $(T)/build-downstream -G Ninja \
	  -DCMAKE_PREFIX_PATH="$(T)/install;$(T)/arrow-release/install"
	cmake --build $(T)/build-downstream
	$(T)/build-downstream/downstream $(ROOT)/testdata/files/mixed.parquet $(T)/downstream.parquet
	$(T)/build-downstream/downstream-c $(T)/downstream.parquet

check-fork:
	$(ROOT)/scripts/check-cpp-fork.sh

clean:
	rm -rf $(T)/build-release $(T)/build-asan $(T)/build-fuzz $(T)/build-downstream $(T)/install
