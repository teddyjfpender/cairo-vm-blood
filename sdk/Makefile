BLOOD ?= blood
PYTHON ?= python3
ORACLE ?= ../../cairo-vm-lean/tools/oracle
.PHONY: check demo test lint bindings package-check bench-build sanitize mainnet-check proposal-build proposal-check

check: lint test demo bindings bench-build proposal-check
	$(PYTHON) -B bench/report.py --check
	$(PYTHON) -B bench/perseverance/check.py ../build/sdkbench

lint:
	$(BLOOD) check
	@result="$$($(BLOOD) lint 2>&1)"; status=$$?; echo "$$result"; \
	    test $$status = 0 && echo "$$result" | grep -q 'ok: 0 lint findings'

test:
	$(BLOOD) test --release --guard --timeout 90
	$(BLOOD) test src/tests/invariants_tests.blood src/node/admission/ready_tests.blood src/node/admission/candidates_tests.blood consensus/builder/model_tests.blood --release --guard --seeds 128

demo:
	$(BLOOD) run --release quickstart.main
	$(BLOOD) run --release rpcinterop.main

bindings:
	BLOOD="$(BLOOD)" sh tools/bindgen/check.sh

# Uses the committed package, independently of the workspace.
package-check:
	BLOOD="$(BLOOD)" $(PYTHON) -B bench/check_consumer.py
	BLOOD="$(BLOOD)" $(PYTHON) -B bench/check_consensus.py

bench-build:
	mkdir -p ../build
	$(BLOOD) build sdkbench.main --release --opt 3 -o ../build/sdkbench

sanitize:
	$(BLOOD) test --release --asan --timeout 150
	$(BLOOD) test --release --ubsan --timeout 150

# Optional archive check. Requires the pinned fixture only, with no live RPC.
mainnet-check:
	mkdir -p ../build
	$(BLOOD) build archivecheck.main --release --opt 3 -o ../build/archivecheck
	$(PYTHON) -B bench/mainnet/check.py ../build/archivecheck "$(ORACLE)"


proposal-build:
	mkdir -p ../build
	$(BLOOD) build proposalbench.main --release --opt 3 -o ../build/proposalbench

proposal-check: proposal-build
	$(PYTHON) -B bench/proposal/reference/check.py ../build/proposalbench

# Optional interop and timing jobs. The application SDK needs no Rust toolchain.
.PHONY: proposal-reference proposal-interop proposal-compare
PROPOSAL_RESULTS ?= ../build/sdk/results
PROPOSAL_WORK ?= ../build/sdk/perseverance
PROPOSAL_REV_ARG = $(if $(SDK_REVISION),--revision "$(SDK_REVISION)")
PROPOSAL_ARGS ?= --pairs 10 --first-pairs 40 --target-ms 100
ifndef PROPOSAL_PEER
PROPOSAL_PEER = $(PROPOSAL_WORK)/target/release/proposal-reference
proposal-reference:
	@test -n "$(PERSEVERANCE)" || { echo 'Set PERSEVERANCE to the pinned node checkout or supply PROPOSAL_PEER' >&2; exit 1; }
	$(PYTHON) -B bench/proposal/reference/build.py "$(PERSEVERANCE)" --out-dir "$(PROPOSAL_WORK)"
else
proposal-reference:
	@test -x "$(PROPOSAL_PEER)" || { echo 'PROPOSAL_PEER must point to a built reference' >&2; exit 1; }
endif

proposal-interop: proposal-build proposal-reference
	$(PYTHON) -B bench/proposal/reference/check.py "$(PROPOSAL_PEER)" $(if $(PERSEVERANCE),--checkout "$(PERSEVERANCE)") --random-fill 56
	$(PYTHON) -B bench/proposal/reference/check.py ../build/proposalbench $(if $(PERSEVERANCE),--checkout "$(PERSEVERANCE)") --random-fill 56
	$(PYTHON) -B bench/proposal/check_payload.py "$(PROPOSAL_PEER)"
	$(PYTHON) -B bench/proposal/check_stream.py "$(PROPOSAL_PEER)"
	$(PYTHON) -B bench/proposal/replay.py "$(ORACLE)" "$(PROPOSAL_PEER)" ../build/proposalbench

proposal-compare: proposal-interop
	$(PYTHON) -B bench/proposal/run.py --peer "$(PROPOSAL_PEER)" --archive "$(ORACLE)" \
	    $(PROPOSAL_ARGS) $(PROPOSAL_REV_ARG) --out "$(PROPOSAL_RESULTS)/proposals.json"
	$(PYTHON) -B bench/proposal/preparation.py "$(ORACLE)" $(PROPOSAL_REV_ARG) --out "$(PROPOSAL_RESULTS)/preparation.json"
