BLOOD ?= blood
CAIRO_VM_LEAN ?= $(abspath ../../cairo-vm-lean)
.PHONY: all test verify lib check-bindings check-lean check-host verify-extended reports
all:
	mkdir -p ../build
	$(BLOOD) build --release --opt 3 -o ../build/blood-vm

lib:
	mkdir -p ../build
	$(BLOOD) build --release --opt 3 --emit staticlib --rt-prefix cairo_blood_rt \
	    --emit-header ../build/cairo_blood.h -o ../build/libcairo_blood.a

test:
	$(BLOOD) check
	$(BLOOD) lint
	$(BLOOD) test --timeout 90

verify: all test reports
	$(BLOOD) test --seeds 128
	python3 -B formal/check.py
	python3 -B formal/mutations.py
	python3 -B stack/modern/chain_tests.py
	python3 -B stack/modern/window_tests.py
	python3 -B stack/modern/result_tests.py

reports:
	python3 -B score.py results/stock-arm64 --require-rotation --require-both-c
	python3 -B ../tools/speed_chart.py --check
	python3 -B score.py results/merged-arm64 --require-rotation

check-bindings: lib
	cargo fmt --manifest-path rust/Cargo.toml --check
	cargo test --locked --release --manifest-path rust/Cargo.toml
	cargo clippy --locked --release --all-targets --manifest-path rust/Cargo.toml -- -D warnings

check-lean: all
	cd "$(CAIRO_VM_LEAN)" && lake build CairoVM.Execution.Dispatch CairoVM.Trace.Types
	CAIRO_VM_LEAN="$(abspath $(CAIRO_VM_LEAN))" python3 -B lean_parity.py

check-host: all
	test -d "$(ORACLE)/fixtures"
	cargo build --locked --release --examples --target-dir ../build/blood-rust --manifest-path rust/Cargo.toml
	cd .. && python3 -B blood/stack/modern/host_check.py "$(ORACLE)/fixtures" build/blood-rust/release/examples

verify-extended: all
	test -d "$(ORACLE)/fixtures/windows/accounts"
	cd .. && python3 -B blood/stack/modern/extended.py "$(ORACLE)/fixtures" --json build/extended.json
