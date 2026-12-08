INVENTORY    ?= inventory/hosts.yml
LIMIT        ?=
VAULT        ?= 0
CHECK        ?= 0
ANSIBLE_USER ?=
EXTRA_ARGS   ?=

USER_FLAGS  := $(if $(strip $(ANSIBLE_USER)),-u $(ANSIBLE_USER),)
LIMIT_FLAGS := $(if $(strip $(LIMIT)),--limit '$(LIMIT)',)
VAULT_FLAGS := $(if $(filter 1,$(VAULT)),--ask-vault-pass,)
CHECK_FLAGS := $(if $(filter 1,$(CHECK)),--check,)

ANSIBLE_FLAGS := -i $(INVENTORY) $(USER_FLAGS) $(LIMIT_FLAGS) $(VAULT_FLAGS) $(CHECK_FLAGS) $(EXTRA_ARGS)

.PHONY: help preflight maintain reboot verify maintain-and-reboot lint test gitleaks validate

help:
	@printf '%s\n' \
		'Multi-distro Ansible Core Server Maintenance' \
		'' \
		'Usage:' \
		'  make <target> [INVENTORY=inventory/hosts.yml] [LIMIT=<host|group>] [CHECK=0|1] [VAULT=0|1] [ANSIBLE_USER=<user>] [EXTRA_ARGS="..."]' \
		'' \
		'Operator targets:' \
		'  preflight            Read-only fleet inspection, OS identity guard, and dependency graph check' \
		'  maintain             Run opted-in maintenance stages without rebooting (pass -e maint_apply_updates=true, etc.)' \
		'  reboot               Run serialized rolling reboots (pass EXTRA_ARGS="-e maint_reboot=true" to execute)' \
		'  verify               Read-only post-maintenance health, service, and config drift verification' \
		'  maintain-and-reboot  Convenience chain: maintain -> reboot (-e maint_reboot=true) -> verify' \
		'' \
		'Quality & CI targets:' \
		'  lint                 Run yamllint and ansible-lint' \
		'  test                 Compile scripts, run CI guard checks, and verify playbook syntax' \
		'  gitleaks             Scan working tree with Gitleaks using .gitleaks.toml' \
		'  validate             Run full repository validation (scripts/validate-repo.py --require-nix)'

preflight:
	ansible-playbook playbooks/preflight.yml $(ANSIBLE_FLAGS)

maintain:
	ansible-playbook playbooks/maintain.yml $(ANSIBLE_FLAGS)

reboot:
	ansible-playbook playbooks/reboot.yml $(ANSIBLE_FLAGS)

verify:
	ansible-playbook playbooks/verify.yml $(ANSIBLE_FLAGS)

maintain-and-reboot:
	ansible-playbook playbooks/maintain.yml $(ANSIBLE_FLAGS)
	ansible-playbook playbooks/reboot.yml $(ANSIBLE_FLAGS) -e maint_reboot=true
	ansible-playbook playbooks/verify.yml $(ANSIBLE_FLAGS)

lint:
	yamllint -c .yamllint .
	ansible-lint

test:
	python3 -m py_compile scripts/*.py
	python3 scripts/test-ci-guards.py
	ansible-playbook -i inventory/hosts.yml.example --syntax-check \
		playbooks/preflight.yml \
		playbooks/maintain.yml \
		playbooks/reboot.yml \
		playbooks/verify.yml \
		site.yml

gitleaks:
	gitleaks dir --config .gitleaks.toml --redact --verbose .

validate:
	python3 scripts/validate-repo.py --require-nix
