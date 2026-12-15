TARGETS = start stop restart status logs backup restore export sleep wake deep-sleep verify
.PHONY: $(TARGETS)
export BACKUP KEEP KEY_FILE SERVICE RAW
$(TARGETS):
	@python3 scripts/stack.py $@
