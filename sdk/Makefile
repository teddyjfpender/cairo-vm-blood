BLOOD ?= blood
PYTHON ?= python3
.PHONY: check demo test lint bindings package-check bench-build sanitize

check: lint test demo bindings bench-build
	$(PYTHON) -B bench/perseverance/check.py ../build/sdkbench

lint:
	$(BLOOD) check
	@result="$$($(BLOOD) lint 2>&1)"; status=$$?; echo "$$result"; \
	    test $$status = 0 && echo "$$result" | grep -q 'ok: 0 lint findings'

test:
	$(BLOOD) test --release --guard --timeout 90
	$(BLOOD) test invariants_tests.blood ready_tests.blood recovery_tests.blood --release --guard --seeds 128

demo:
	$(BLOOD) run --release quickstart.main
	$(BLOOD) run --release rpcinterop.main

bindings:
	BLOOD="$(BLOOD)" sh tools/bindgen/check.sh

# Uses the committed package, independently of the workspace.
package-check:
	BLOOD="$(BLOOD)" $(PYTHON) -B bench/check_consumer.py

bench-build:
	mkdir -p ../build
	$(BLOOD) build sdkbench.main --release --opt 3 -o ../build/sdkbench

sanitize:
	$(BLOOD) test --release --asan --timeout 150
	$(BLOOD) test --release --ubsan --timeout 150
