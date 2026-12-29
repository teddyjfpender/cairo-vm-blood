.PHONY: all check test verify lib check-bindings check-lean check-host verify-extended reports
all test verify lib check-bindings check-lean check-host verify-extended reports:
	$(MAKE) -C blood $@
check: verify check-bindings

.PHONY: sdk-check
sdk-check:
	$(MAKE) -C sdk check
