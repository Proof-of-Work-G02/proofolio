# Thin wrapper around scripts/dev.py, which does the real work on every OS.
# Windows without make: run `python scripts/dev.py <target>` instead.
PYTHON ?= python3

TARGETS := up up-infra down smoke demo-cv reset migrate migrate-down migration-test ps logs contracts-setup contracts-validate contracts-types contracts-check contracts-breaking test backend-test worker-test cv-extraction-test worker-integration fixtures-validate eval

.PHONY: $(TARGETS)
$(TARGETS):
	$(PYTHON) scripts/dev.py $@
