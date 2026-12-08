# Ansible server maintenance

## TL;DR

> This repository automates safe-by-default server maintenance across nine operating system profiles using Ansible Core and `ansible.builtin.*` modules with zero external Galaxy collections. Every mutating action defaults to disabled, so preflight inspection and accidental runs leave hosts unchanged until an operator passes explicit opt-in flags.

---

## What this repository does

The playbooks inspect, patch, clean up, reboot, and verify mixed fleets running Debian, Ubuntu, Armbian, RHEL-family Linux, openSUSE, Arch Linux, Alpine Linux, Flatcar Container Linux, Fedora CoreOS, openSUSE MicroOS, and macOS. It also maintains user-space package managers, Homebrew, container runtimes, and Gitea Actions runners through opt-in roles.

All tasks use built-in Ansible modules. No `requirements.yml` or external collections are required.

```mermaid
flowchart TD
    subgraph Preflight["1. Preflight (playbooks/preflight.yml)"]
        direction LR
        P1["Detect control node and hypervisor"] --> P2["Build dependency waves"] --> P3["Verify OS, health, and risky updates"]
    end

    subgraph Maintain["2. Maintain (playbooks/maintain.yml)"]
        direction LR
        M1["Waves maint_wave_0 through maint_wave_7"] --> M2["Final wave (maint_wave_control)"]
    end

    subgraph RebootVerify["3. Reboot and verify"]
        direction LR
        R1{"Is maint_reboot true?"} -->|Yes| R2["Rolling reboots (playbooks/reboot.yml)"]
        R2 --> R3["Verify fleet (playbooks/verify.yml)"]
        R1 -->|No| R3
    end

    Preflight --> Maintain --> RebootVerify
```

## Quick start

1. Enter the pinned development shell if you have Nix installed, or ensure `ansible-core`, `python3`, `yamllint`, `ansible-lint`, `gitleaks`, and `make` are available on your `PATH`. Details on the flake environment live in [gitea-runner-and-ci.md](/docs/gitea-runner-and-ci.md).

   ```bash
   nix develop
   ```

2. Copy the example inventory and group variable templates into live gitignored files and replace the placeholder hosts and addresses.

   ```bash
   cp inventory/hosts.yml.example inventory/hosts.yml
   cp group_vars/all.yml.example group_vars/all.yml
   ```

   Copy any per-distro templates from `group_vars/*.yml.example` that apply to your fleet. Real `inventory/hosts.yml`, `group_vars/*.yml`, and `host_vars/*.yml` files are ignored by `.gitignore` and blocked from Git commits by CI guards.

3. Run a read-only preflight inspection across the inventory.

   ```bash
   make preflight
   ```

4. Preview or apply opted-in maintenance without rebooting.

   ```bash
   make maintain CHECK=1 EXTRA_ARGS="-e maint_apply_updates=true"
   make maintain EXTRA_ARGS="-e maint_apply_updates=true"
   ```

5. Run serialized rolling reboots only for hosts that report a reboot requirement, then verify fleet health.

   ```bash
   make reboot EXTRA_ARGS="-e maint_reboot=true"
   make verify
   ```

> [!IMPORTANT]
> Running `make maintain` without extra variables changes nothing on target hosts because `maint_apply_updates`, `maint_stage_update`, `maint_extra_packages_enabled`, `maint_homebrew_enabled`, `maint_container_prune_enabled`, `maint_gitea_runner_maintenance`, and all cleanup toggles default to `false`.

## Inventory and host organization

[inventory/hosts.yml.example](/inventory/hosts.yml.example) organizes hosts into distro profile groups (`debian`, `redhat`, `alpine`, `suse`, `arch`, `flatcar`, `fedora_coreos`, `microos`, and `macos`) alongside functional groups such as `proxmox_nodes`, `homebrew_hosts`, and `gitea_runners`.

- Operating system patching modes, immutable staging, risky-update guardrails, stale service restarts, and cleanup live in [distros-and-patching.md](/docs/distros-and-patching.md).
- Non-OS package managers such as `npm`, `uv`, `pipx`, `pip`, `cargo`, `go`, `gem`, `flatpak`, `snap`, and Homebrew live in [extra-packages-and-homebrew.md](/docs/extra-packages-and-homebrew.md).
- Host dependencies, Proxmox hypervisor discovery, wave ordering, HA anti-affinity, control-node protection, and rolling reboot guards live in [dependencies-reboots-and-self-awareness.md](/docs/dependencies-reboots-and-self-awareness.md).
- Gitea Actions runner maintenance, secret hygiene, Nix tooling, and CI workflows live in [gitea-runner-and-ci.md](/docs/gitea-runner-and-ci.md).

## Make targets and playbooks

Run `make help` to list every operator and validation target. All operator targets accept optional Make variables: `INVENTORY` (default `inventory/hosts.yml`), `LIMIT`, `CHECK=0|1`, `VAULT=0|1`, `ANSIBLE_USER`, and `EXTRA_ARGS`.

| Target | Entrypoint | Purpose |
| --- | --- | --- |
| `make preflight` | `playbooks/preflight.yml` | Read-only fleet inspection, OS identity guard, dependency graph validation, and risky-update report. |
| `make maintain` | `playbooks/maintain.yml` | Wave-ordered maintenance for opted-in OS updates, extra packages, Homebrew, containers, and Gitea runners without rebooting. |
| `make reboot` | `playbooks/reboot.yml` | Serialized rolling reboots across dependency-safe and HA-safe waves. Requires `-e maint_reboot=true`. |
| `make verify` | `playbooks/verify.yml` | Read-only post-maintenance health, service, container, and configuration drift verification. |
| `make maintain-and-reboot` | `maintain.yml`, `reboot.yml`, `verify.yml` | Chains maintenance, gated reboots with `-e maint_reboot=true`, and verification in sequence. |
| `make lint` | `yamllint`, `ansible-lint` | Lints all YAML files and Ansible playbooks and roles. |
| `make test` | `scripts/test-ci-guards.py`, `--syntax-check` | Compiles Python scripts, runs repository security guards, and checks playbook syntax. |
| `make gitleaks` | `gitleaks dir` | Scans the working tree for unencrypted secrets using `.gitleaks.toml`. |
| `make validate` | `scripts/validate-repo.py --require-nix` | Runs full YAML parsing, linting, syntax checks, Nix flake checks, and Python unit tests. |

[site.yml](/site.yml) chains `playbooks/preflight.yml`, `playbooks/maintain.yml`, an optional `playbooks/reboot.yml` run gated on `maint_reboot=true`, and `playbooks/verify.yml` in a single `ansible-playbook` invocation.

```bash
ansible-playbook -i inventory/hosts.yml site.yml -e maint_apply_updates=true
```

## Documentation and role reference

Browse [docs/README.md](/docs/README.md) for the full topic and role index. Each role keeps its authoritative variable reference in its own README under `/roles/`:

- [preflight](/roles/preflight/README.md)
- [os_maintenance](/roles/os_maintenance/README.md)
- [extra_packages](/roles/extra_packages/README.md)
- [homebrew_maintenance](/roles/homebrew_maintenance/README.md)
- [container_maintenance](/roles/container_maintenance/README.md)
- [gitea_runner_maintenance](/roles/gitea_runner_maintenance/README.md)
- [reboot_and_verify](/roles/reboot_and_verify/README.md)
