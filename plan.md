# Plan: Multi-distro server maintenance Ansible repository

## Goal

Create a standalone, zero-external-dependency Ansible Core repository (`ansible.builtin.*` only) that performs safe, repeatable maintenance across heterogeneous Linux and optional macOS hosts accessible over SSH.

It must support:

- Explicitly assigning hosts to distro-specific inventory groups (with preflight OS verification to prevent mismatches).
- General host maintenance, health checks, cleanup, and OS/security patching across traditional package managers (`apt`, `dnf`/`dnf5`/`yum`/`rpm`, `zypper`, `pacman`, `apk`).
- Immutable and container Linux distributions, including Flatcar Container Linux (`update_engine_client`) and extensible support for Fedora CoreOS (`rpm-ostree`) and openSUSE MicroOS (`transactional-update`).
- Declarative variables to update additional non-OS packages installed via language and user-space managers (`npm`/`pnpm`/`yarn`, `uv`, `pip`, `pipx`, `cargo`, `go`, `gem`, `flatpak`, `snap`, and custom updaters).
- An opt-in toggle to update Homebrew/Linuxbrew itself, formulae, casks, and cleanup independently whenever Homebrew is installed.
- Package exemptions, risky-update version guardrails, policy-driven stale service restarts, and rolling OS reboots.
- Dynamic, multi-source host dependencies (hypervisors, gateways like Pangolin, HA anti-affinity groups, and optional live guest discovery) with wave-ordered execution and blast-radius protection.
- Optional, opt-in maintenance for host-specific workloads such as Gitea Actions runners (preserved from the original Flatcar plan) and Docker/Podman runtimes.

The repository must not provision VMs, deploy application stacks, manage Kubernetes, embed credentials, or require Proxmox (hypervisor guest discovery is strictly opt-in). It operates only on already-existing hosts.

## Security and operating model

- **Zero external Galaxy dependencies**: Use `ansible.builtin.*` modules only. For package managers without builtin modules (`zypper`, `pacman`, `apk`, `brew`, `npm`, `uv`, `pipx`, `cargo`, `update_engine_client`, `rpm-ostree`, etc.), use `ansible.builtin.command` with explicit `argv` lists (never shell string interpolation) and `--check`-safe `changed_when`.
- **Authentication and privilege model**:
  - Use SSH agent authentication by default. Do not copy, commit, or generate private keys.
  - Set `ansible_user` per distro group or host (for example `core` on Flatcar/CoreOS, `ubuntu`/`debian` on Debian-family, admin user on macOS).
  - Use `become: true` for OS-level operations; drop privileges (`become: false` or `become_user`) for user-space package managers such as Homebrew, `uv`, `pipx`, `npm`, and `cargo`.
- **Safe-by-default mutations**: All state-changing actions default to `false` (or read-only inspection). Running without opt-in flags must not patch packages, stage OS updates, upgrade Homebrew/extra packages, restart services, or reboot hosts.
- **OS identity guard**: Preflight must inspect `/etc/os-release` (or `sw_vers` on macOS) and fail if a host's actual distribution conflicts with its assigned inventory group or `maint_distro_profile`.
- **Immutable OS respect**: Never run `apt`, `dnf`, `rpm`, or ad-hoc package installs on Flatcar, Fedora CoreOS, or MicroOS.
- **Non-interactive and lock-safe upgrades**: Enforce `DEBIAN_FRONTEND=noninteractive`, safe dpkg config defaults (`--force-confdef --force-confold`), and package-manager lock timeouts (`lock_timeout: 300` on `apt`, retries on `dnf`/`zypper`) so background timers like `unattended-upgrades` do not cause hangs or flaky failures.
- **Controlled reboots**: Never reboot by default. Reboots require an explicit runtime flag, default to `serial: 1`, and verify that an update is staged or a reboot is actually required unless explicitly overridden.
- **Secrets hygiene**: Never commit real inventories, host/group vars containing environment details, tokens, or credentials. Use `no_log: true` on any task handling drain/resume hooks, webhook URLs, environment files, or container configs. Scan every push and PR with Gitleaks.
- **Full `--check` mode support**: All read-only and preflight tasks run normally in `--check` mode. Mutating tasks must either run in dry-run/outdated-inspection mode or clearly report that they were skipped in check mode.

## Repository layout

Aligned with the `ansible-service-deployment` blueprint:

```text
ansible-server-maintenance/
├── .gitea/workflows/
│   ├── gitleaks.yml                    # Static gitleaks binary scan on push/PR
│   ├── release-on-main.yml             # SemVer release on merged PRs
│   └── validate.yml                    # YAML, ansible --syntax-check, CI guards, flake check
├── .gitleaks.toml                      # Default rules + custom unencrypted YAML secret rules
├── .gitignore                          # Ignore real inventory/hosts.yml, group_vars/*.yml, host_vars/*.yml
├── .pre-commit-config.yaml             # Optional local gitleaks + yamllint hook
├── LICENSE                             # MIT
├── Makefile                            # Operator targets (preflight, maintain, reboot, verify, lint)
├── README.md                           # Standalone docs (no em-dashes, TL;DR blockquote)
├── ansible.cfg                         # Core defaults, roles_path, pipelining, fact settings
├── flake.nix                           # Dev shell (ansible, ansible-lint, yamllint, python, gitleaks, make)
├── flake.lock
├── inventory/
│   └── hosts.yml.example               # Multi-distro example inventory (real hosts.yml gitignored)
├── group_vars/
│   ├── all.yml.example                 # Global defaults & feature toggles
│   ├── debian.yml.example              # Debian / Ubuntu settings
│   ├── redhat.yml.example              # RHEL / Rocky / Alma / Fedora settings
│   ├── suse.yml.example                # openSUSE / SLES settings
│   ├── arch.yml.example                # Arch Linux settings
│   ├── alpine.yml.example              # Alpine Linux settings
│   ├── flatcar.yml.example             # Flatcar Container Linux settings
│   ├── fedora_coreos.yml.example       # Fedora CoreOS / rpm-ostree settings
│   ├── microos.yml.example             # openSUSE MicroOS settings
│   ├── macos.yml.example               # macOS / Homebrew settings
│   └── gitea_runners.yml.example       # Optional Gitea runner defaults
├── host_vars/
│   └── .gitkeep
├── playbooks/
│   ├── preflight.yml                   # Read-only fleet inspection & OS identity check
│   ├── maintain.yml                    # Preflight + OS patching/staging + extra pkgs + Homebrew + cleanup
│   ├── reboot.yml                      # Serialized, gated rolling reboot + drain/resume + verification
│   └── verify.yml                      # Read-only post-maintenance health & drift verification
├── roles/
│   ├── preflight/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml
│   │   ├── tasks/control_node.yml
│   │   ├── tasks/dependency_graph.yml
│   │   ├── tasks/os_identity.yml
│   │   ├── tasks/health_checks.yml
│   │   ├── tasks/risky_updates.yml
│   │   └── README.md
│   ├── os_maintenance/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml
│   │   ├── tasks/distros/debian.yml
│   │   ├── tasks/distros/redhat.yml
│   │   ├── tasks/distros/suse.yml
│   │   ├── tasks/distros/arch.yml
│   │   ├── tasks/distros/alpine.yml
│   │   ├── tasks/distros/flatcar.yml
│   │   ├── tasks/distros/fedora_coreos.yml
│   │   ├── tasks/distros/microos.yml
│   │   ├── tasks/distros/macos.yml
│   │   ├── tasks/service_restarts.yml
│   │   ├── tasks/cleanup.yml
│   │   └── README.md
│   ├── extra_packages/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml
│   │   ├── tasks/managers/node.yml     # npm, pnpm, yarn, bun
│   │   ├── tasks/managers/python.yml   # uv, pip, pipx
│   │   ├── tasks/managers/cargo.yml
│   │   ├── tasks/managers/go.yml
│   │   ├── tasks/managers/gem.yml
│   │   ├── tasks/managers/flatpak.yml
│   │   ├── tasks/managers/snap.yml
│   │   ├── tasks/managers/custom.yml
│   │   └── README.md
│   ├── homebrew_maintenance/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml
│   │   └── README.md
│   ├── container_maintenance/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml              # Optional Docker / Podman health & safe prune
│   │   └── README.md
│   ├── gitea_runner_maintenance/
│   │   ├── defaults/main.yml
│   │   ├── tasks/main.yml              # Optional digest-pinned runner updates & drain/resume
│   │   └── README.md
│   └── reboot_and_verify/
│       ├── defaults/main.yml
│       ├── tasks/reboot.yml
│       ├── tasks/verify.yml
│       └── README.md
├── scripts/
│   ├── create-merged-release.py
│   ├── test-ci-guards.py
│   └── validate-repo.py
├── tests/
│   └── syntax.yml
└── site.yml                            # Optional top-level entrypoint importing preflight/maintain/verify
```

Keep real host inventories, SSH configuration, and secret files outside Git. Commit `.example` templates only.

## Inventory contract and distro targeting

Use standard YAML inventory. Assign each server to a distro group so operators can configure distro-specific defaults and target a single distro with `--limit <distro>` (or `make maintain LIMIT=redhat`). Hosts can also belong to cross-cutting functional groups (`homebrew_hosts`, `gitea_runners`, `docker_hosts`).

```yaml
all:
  vars:
    ansible_become: true
    # Additive group-level dependencies (merged across all groups a host belongs to; never clobbers)
    maint_group_dependencies:
      pve_01_guests: ["pve-01"]
      pve_02_guests: ["pve-02"]
      pangolin_dependents: ["pangolin-01"]
    # Anti-affinity / HA groups: never reboot more than 1 member at a time
    maint_ha_groups:
      - proxmox_nodes
  children:
    debian:
      vars:
        maint_distro_profile: debian
        ansible_user: debian
      hosts:
        pve-01:
          ansible_host: 192.0.2.2
          ansible_user: root
          maint_hypervisor_type: proxmox
        pve-02:
          ansible_host: 192.0.2.3
          ansible_user: root
          maint_hypervisor_type: proxmox
        pangolin-01:
          ansible_host: 192.0.2.5
        web-01:
          ansible_host: 192.0.2.10
          maint_hypervisor: pve-01
          maint_depends_on:
            - pangolin-01
        lxc-proxy-01:
          ansible_host: 192.0.2.11
          maint_is_lxc: true
          maint_hypervisor: pve-02
          maint_vmid: 101
          maint_depends_on:
            - pangolin-01
    redhat:
      vars:
        maint_distro_profile: redhat
        ansible_user: rocky
      hosts:
        app-01:
          ansible_host: 192.0.2.20
          maint_os_exempt_packages:
            - "postgresql*"
          maint_risky_packages:
            - name: "docker-ce"
              reason: "Docker engine upgrades restart running containers"
            - name: "nodejs"
              max_version: "22.99.99"
              reason: "Served app validated on Node 22 LTS only"
    alpine:
      vars:
        maint_distro_profile: alpine
        ansible_user: alpine
      hosts:
        edge-01:
          ansible_host: 192.0.2.30
    suse:
      vars:
        maint_distro_profile: suse
        ansible_user: opensuse
      hosts: {}
    arch:
      vars:
        maint_distro_profile: arch
        ansible_user: arch
      hosts: {}
    flatcar:
      vars:
        maint_distro_profile: flatcar
        ansible_user: core
      hosts:
        ci-runner-01:
          ansible_host: 192.0.2.40
          maint_gitea_runner_enabled: true
        utility-01:
          ansible_host: 192.0.2.41
    fedora_coreos:
      vars:
        maint_distro_profile: fedora_coreos
        ansible_user: core
      hosts: {}
    microos:
      vars:
        maint_distro_profile: microos
        ansible_user: root
      hosts: {}
    macos:
      vars:
        maint_distro_profile: macos
        ansible_user: admin
        ansible_become: false
        maint_homebrew_enabled: true
      hosts:
        mac-mini-01:
          ansible_host: 192.0.2.50
    homebrew_hosts:
      vars:
        maint_homebrew_enabled: true
      hosts:
        web-01: {}
        mac-mini-01: {}
    gitea_runners:
      vars:
        maint_gitea_runner_enabled: true
      hosts:
        ci-runner-01: {}
    proxmox_nodes:
      hosts:
        pve-01: {}
        pve-02: {}
    pve_01_guests:
      hosts:
        app-01: {}
        ci-runner-01: {}
    pve_02_guests:
      hosts:
        utility-01: {}
    pangolin_dependents:
      hosts:
        app-01: {}
        ci-runner-01: {}
```

### Python-less minimal and immutable hosts

Base Flatcar Linux and minimal Alpine installations do not ship `python3` by default. Handle this cleanly in the plan:

- Support configuring `ansible_python_interpreter` per distro group (for example `/opt/bin/python` on Flatcar hosts provisioned with portable Python/PyPy).
- For `flatcar` (and optionally `alpine` preflight), provide a `raw`-capable fallback path for OS identity checks and `update_engine_client` inspection/staging when `maint_raw_mode: true`, or fail clearly in preflight with instructions if Python is absent and `maint_raw_mode` is disabled.

## Supported distributions and OS patching matrix

OS patching is controlled by `maint_patch_mode` (`check_only`, `security`, or `all`) and gated behind `maint_apply_updates: false` (or `maint_stage_update: false` for immutable distros).

| Distro profile | Target OS examples | Package / update mechanism | `security` mode behavior | `all` mode behavior | Reboot-required detection | Special handling |
| --- | --- | --- | --- | --- | --- | --- |
| `debian` | Debian, Ubuntu, Armbian | `ansible.builtin.apt` | Security origins only (`unattended-upgrade` or security-filtered `apt`) | `apt` `upgrade: safe` (or `dist` when `maint_apt_dist_upgrade: true`) | `/var/run/reboot-required` (+ `needrestart -b` if present) | `DEBIAN_FRONTEND=noninteractive`, `confdef`/`confold`, `lock_timeout: 300`, `.dpkg-dist` check |
| `redhat` | RHEL, Rocky, Alma, Fedora, CentOS Stream, Amazon Linux | `ansible.builtin.dnf` (`dnf5`/`dnf`/`yum`) + `rpm` | `dnf` with `security: true` | `dnf` `name: "*"` `state: latest` | `needs-restarting -r` (rc `1`) + `-s` for stale services | Respect `maint_os_exempt_packages`, `.rpmnew`/`.rpmsave` scan, optional `rpm` DB check |
| `suse` | openSUSE Leap, Tumbleweed, SLES | `zypper` (`command` `argv`) | `zypper --non-interactive patch --category security` | `zypper --non-interactive update` (`dup` only on Tumbleweed with explicit opt-in) | `zypper needs-rebooting` (rc `102`) | Respect zypper locks (`al`/`ll`) and `maint_os_exempt_packages` |
| `arch` | Arch Linux, EndeavourOS | `pacman` (`command` `argv`) | Refused by default (Arch does not support partial upgrades) | `pacman -Syu --noconfirm` (requires `maint_arch_allow_full_upgrade: true`) | Compare `uname -r` vs `/usr/lib/modules` | `.pacnew`/`.pacsave` drift scan, `--ignore` from `maint_os_exempt_packages` |
| `alpine` | Alpine Linux | `apk` (`command` `argv`) | Refused or mapped only with `maint_alpine_allow_full_upgrade: true` | `apk update && apk upgrade --available` (`--simulate` in `--check`) | Compare `uname -r` vs installed kernel package (skipped in LXC) | OpenRC (`rc-status`) instead of systemd |
| `flatcar` | Flatcar Container Linux | `update_engine_client` (`command` `argv`) | Same as immutable staging (`update_engine_client -check_for_update`) | Same as immutable staging | `CURRENT_OP=UPDATE_STATUS_UPDATED_NEED_REBOOT` | Immutable; inspect `update-engine`, `locksmithd`, Docker; never run `apt`/`dnf` |
| `fedora_coreos` | Fedora CoreOS, Silverblue | `rpm-ostree` / `zincati` (`command` `argv`) | Stages next ostree deployment (`rpm-ostree upgrade`) | Stages next ostree deployment | Pending deployment in `rpm-ostree status --json` | Immutable; never reboot automatically |
| `microos` | openSUSE MicroOS | `transactional-update` (`command` `argv`) | `transactional-update --non-interactive patch` | `transactional-update --non-interactive up` | Pending Btrfs snapshot status | Immutable; changes take effect only after reboot |
| `macos` | macOS (Intel / Apple Silicon) | `softwareupdate` (read-only by default) + Homebrew | Read-only check (`softwareupdate --list`) | Optional macOS update staging (off by default) | Reported from `softwareupdate --list` | Primary patching via `homebrew_maintenance` role |

### LXC container awareness

Echoing the `ansible-service-deployment` LXC vs VM pattern:

- Auto-detect LXC via `ansible_virtualization_type == 'lxc'`, overridable via `maint_is_lxc`.
- On LXC hosts, skip kernel-version reboot checks, `/boot` capacity checks, old-kernel pruning, and hardware firmware checks (`fwupdmgr`), because LXC containers share the host kernel.

## Extra / non-OS package managers

The `extra_packages` role updates packages installed outside the OS package manager using declarative host or group variables. It runs only when `maint_extra_packages_enabled: true` (default `false`).

### Execution rules

- **User-space execution**: Run as `maint_extra_pkg_user` (default `ansible_user`, `become: false`, or explicit `user` per entry) rather than `root`, unless an entry specifies `become: true`.
- **Binary discovery**: Resolve each tool binary (checking common paths such as `~/.local/bin`, `~/.cargo/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, `/home/linuxbrew/.linuxbrew/bin`). If a manager is listed with packages but not installed on the host, behave according to `maint_extra_pkg_missing_manager_action` (`warn` default, or `fail`).
- **PEP 668 protection**: For `pip`, require a `venv` path on externally-managed Python environments unless `maint_pip_allow_system_packages: true` is explicitly set.
- **Check mode**: Inspect outdated packages where supported (for example `npm outdated -g --json`, `pip list --outdated --format=json`) or clearly mark skipped in `--check` mode.

### Declarative variable schema

```yaml
# Enable non-OS package updates (opt-in)
maint_extra_packages_enabled: false
maint_extra_pkg_missing_manager_action: warn   # warn | fail

# Node.js global packages
maint_npm_packages:
  - typescript
  - name: pm2
    version: "5.4.3"
maint_npm_update_all_global: false
maint_pnpm_packages: []
maint_yarn_packages: []
maint_bun_packages: []

# Python: uv tools, pipx, and venv-scoped pip
maint_uv_tools:
  - ruff
  - httpie
maint_uv_upgrade_all_tools: false
maint_uv_self_update: false

maint_pipx_packages: []
maint_pipx_upgrade_all: false

maint_pip_packages:
  - name: ansible-lint
    venv: /opt/venvs/tools
  - name: requests
    venv: /opt/venvs/app
    version: "2.32.3"
maint_pip_allow_system_packages: false

# Other common ecosystems
maint_cargo_packages: []     # e.g., ["ripgrep", "bat"]
maint_go_packages: []        # e.g., ["github.com/junegunn/fzf@latest"]
maint_gem_packages: []       # e.g., ["bundler"]

# Desktop / universal Linux app managers (opt-in)
maint_flatpak_enabled: false
maint_flatpak_packages: []   # empty + enabled = update all
maint_snap_enabled: false
maint_snap_packages: []      # empty + enabled = refresh all

# Generic safe escape hatch (argv only, never shell strings)
maint_custom_updaters:
  - name: "Update GitHub CLI extensions"
    check_bin: gh
    argv: ["gh", "extension", "upgrade", "--all"]
    user: "{{ ansible_user }}"
```

## Homebrew maintenance

The `homebrew_maintenance` role provides strict opt-in toggles for macOS and Linuxbrew hosts, separating Homebrew/Linuxbrew self-updates from formula upgrades, cask upgrades, and cleanup.

- **Master host toggle**: `maint_homebrew_enabled: false` (set `true` per host, in `homebrew_hosts`/`macos` group vars, or via `-e maint_homebrew_enabled=true`). Enabling this flag alone makes no changes; it opts the host into read-only Homebrew inspection (`brew outdated --json=v2`) in `preflight.yml` and permits the explicit action toggles below.
- **Automatic prefix detection** (unless overridden by `maint_homebrew_bin`):
  1. `/opt/homebrew/bin/brew` (Apple Silicon macOS)
  2. `/usr/local/bin/brew` (Intel macOS)
  3. `/home/linuxbrew/.linuxbrew/bin/brew` (system Linuxbrew)
  4. `~/.linuxbrew/bin/brew` (user Linuxbrew)
- **Graceful absence handling**: If `maint_homebrew_enabled: true` on a mixed group and `brew` is not found on a host, skip with a clear notice unless `maint_homebrew_fail_if_missing: true`.
- **Non-root execution**: Homebrew refuses to run as `root`. Always execute as `maint_homebrew_user` (auto-detected from the owner of the `brew` binary or `ansible_user`, with `become: false` or `become_user`).
- **Independent action toggles (all default to `false`)**:
  - `maint_homebrew_update_self: false`: Runs `brew update` to update Homebrew/Linuxbrew itself and its taps. Whenever `maint_homebrew_update_self: false`, set `HOMEBREW_NO_AUTO_UPDATE: "1"` in the task environment so `brew upgrade` never silently self-updates Homebrew behind the scenes.
  - `maint_homebrew_upgrade_formulae: false`: Runs `brew upgrade --formula` (CLI packages and libraries on both macOS and Linuxbrew). Upgrades all outdated formulae when `maint_homebrew_formulae: []` is empty, or only the listed formulae, respecting `maint_homebrew_exempt_formulae: []`.
  - `maint_homebrew_upgrade_casks: false`: Runs `brew upgrade --cask` (macOS GUI apps/binaries only; automatically skipped on Linuxbrew). Upgrades all outdated casks when `maint_homebrew_casks: []` is empty, or only the listed casks, respecting `maint_homebrew_exempt_casks: []` and optional `maint_homebrew_cask_greedy: false`.
  - `maint_homebrew_cleanup: false`: Runs `brew cleanup --prune={{ maint_homebrew_prune_days }}` (default `14`), plus optional `maint_homebrew_autoremove: false` (`brew autoremove`).
  - `maint_homebrew_doctor_check: false`: Optional read-only `brew doctor` warning in preflight.
- **Explicit `--formula` / `--cask` separation**: Never invoke bare `brew upgrade` without `--formula` or `--cask`, so enabling CLI formula updates on macOS cannot unintentionally close or upgrade GUI casks.
- **Check mode**: Run `brew outdated --json=v2` (with `HOMEBREW_NO_AUTO_UPDATE=1`) to report exact pending formula and cask upgrades without modifying the host.

## Risky update guardrails and package exemptions

To protect served applications from breaking upgrades while still allowing routine security patching, separate **exempting a package** (permanently skip upgrading it) from **flagging a risky update** (inspect candidate versions before patching and gate or warn if a version ceiling or major bump would be crossed).

### 1. Package exemptions (`maint_*_exempt_*`)

- **`maint_os_exempt_packages: []`**: OS packages ignored during patching across distros. Because package managers handle exclusions differently, each distro task enforces exemptions natively:
  - `redhat` (`dnf`/`yum`): passed to `exclude`.
  - `debian` (`apt`): `apt-get upgrade` has no native `--exclude` flag; check `apt-mark showhold` and either enforce holds (`maint_apt_manage_holds: true`) or filter the upgradable package list safely so exempt packages are never upgraded silently.
  - `suse` (`zypper`): verify or manage `zypper` package locks (`zypper locks` / `addlock`).
  - `arch` (`pacman`): passed to `--ignore`.
  - `alpine` (`apk`): pin installed version constraint or filter upgrades safely.
- **`maint_homebrew_exempt_formulae: []`** and **`maint_homebrew_exempt_casks: []`**: Subtracted from `brew outdated --json=v2` before calling `brew upgrade --formula <allowed...>` or `brew upgrade --cask <allowed...>` (since `brew upgrade` has no native `--exclude` flag).
- **`maint_extra_exempt_packages: {}`**: Optional per-manager exclusion map (for example `npm: ["pm2"]`, `uv: ["ruff"]`, `pipx: ["poetry"]`) applied when `*_upgrade_all` toggles are used.

### 2. Flagging risky or breaking version updates (`maint_risky_packages`)

During `preflight.yml` (and before any mutation in `maintain.yml`), compare pending candidate versions from OS package managers, Homebrew (`brew outdated --json=v2`), and inspectable extra managers against `maint_risky_packages` using Ansible Core's built-in `version` comparison test.

```yaml
# Action when a pending update matches a risky rule during maintain.yml:
# - fail (default): abort patching on that host unless maint_allow_risky_updates=true
# - skip: dynamically add matched packages to that run's exempt list and patch the rest
# - warn: emit a prominent warning in the summary and continue
maint_risky_update_action: fail
maint_allow_risky_updates: false

maint_risky_packages:
  # Flag ANY pending update to a sensitive runtime package
  - name: "docker-ce"
    scope: os                  # os (default) | homebrew | npm | pip | uv | all
    reason: "Engine upgrades restart running containers"

  # Flag only if candidate version crosses a configured ceiling
  - name: "postgresql*"
    scope: os
    max_version: "16.99.99"
    reason: "PostgreSQL 17 requires pg_upgrade data migration"

  # Flag if candidate major version exceeds currently installed major version
  - name: "nodejs"
    scope: all
    block_major_upgrade: true
    reason: "Hosted apps are validated on the current Node LTS major"
```

- In `playbooks/preflight.yml`, matched risky updates are always reported prominently in the per-host summary without failing the read-only inspection.
- In `playbooks/maintain.yml`, the configured `maint_risky_update_action` (`fail`, `skip`, or `warn`) is enforced before any package upgrade runs. Operators can review the flagged list and either add a package to `maint_*_exempt_*`, adjust `maint_risky_update_action=skip`, or override explicitly for that run with `-e maint_allow_risky_updates=true`.

## Host dependencies, hypervisors, and dynamic wave ordering

Servers frequently have multiple overlapping dependencies, such as running on one of several Proxmox hypervisors (`pve-01`, `pve-02`) while also relying on shared infrastructure like a Pangolin ingress/tunnel server, internal DNS, or a database host.

### 1. Additive dependency composition (zero group-var clobbering)

In standard Ansible, setting a single `maint_depends_on` list on two groups (`pve_01_guests` and `pangolin_dependents`) would cause one group to overwrite the other. Instead, the dependency resolver computes the **union** of all dependency sources for each host:

1. **Host-level explicit dependencies**: `maint_depends_on: [...]` (hostnames or group references via `maint_depends_on_groups: [...]`).
2. **Hypervisor containment**: `maint_hypervisor: pve-01` (automatically adds `pve-01` as a containment dependency and enables hypervisor-aware reboot checks).
3. **Additive group dependency map**: `maint_group_dependencies` (for example `{ pve_01_guests: ["pve-01"], pve_02_guests: ["pve-02"], pangolin_dependents: ["pangolin-01"] }`). A host belonging to both `pve_01_guests` and `pangolin_dependents` automatically inherits both `pve-01` and `pangolin-01`.
4. **Optional live hypervisor / CMDB discovery** (handles migrated VMs/LXCs without editing inventory):
   - **Proxmox read-only discovery (`maint_discover_hypervisor_guests: false`, opt-in)**: On hypervisor hosts tagged `maint_hypervisor_type: proxmox`, run read-only `qm list` and `pct list` in preflight and match running VM/CT names or `maint_vmid` to inventory hosts, dynamically binding each guest to whichever Proxmox node (`pve-01` or `pve-02`) currently hosts it.
   - **Generic discovery hook (`maint_dependency_discovery_command`)**: Optional operator-supplied script/command returning JSON `{ "<host>": ["<dep1>", "<dep2>"] }` for any other hypervisor (libvirt/KVM, ESXi, cloud) or external CMDB.

### 2. Redundant / HA anti-affinity groups (`maint_ha_groups`)

For paired or clustered infrastructure (such as `pve-01` + `pve-02`, or `dns-01` + `dns-02`):

- Hosts in any group listed in `maint_ha_groups` are **never** rebooted concurrently (enforced max 1 member per HA group per wave, even if `maint_reboot_batch_size > 1`).
- Optional `maint_depends_on_any` supports redundant dependencies (at least one listed upstream host must remain healthy and online, allowing rolling maintenance of `dns-01` while `dns-02` stays up).

### 3. Graph validation and blast-radius awareness

During `preflight.yml` (and before any wave runs in `maintain.yml` or `reboot.yml`), a `run_once` dependency-graph pass built with Ansible Core primitives validates the merged graph:

- **Reference validation**: Fail fast if any resolved dependency does not exist in inventory.
- **Cycle detection**: Fail fast on circular dependencies (for example `A -> B -> A`).
- **Topological tier calculation**: Compute wave tiers automatically (for example `pve-01`/`pve-02` = Tier 0, `pangolin-01` = Tier 1 if hosted on `pve-01`, `web-01`/`app-01`/`ci-runner-01` = Tier 2) and build the reverse dependent map for every host.
- **Blast-radius reporting and guard**: Even when targeting a single core host (`--limit pve-01` or `--limit pangolin-01`), inspect `groups['all']` (plus any live-discovered guests) to list every affected downstream host. Require `-e maint_allow_dependency_disruption=true` before rebooting a host with dependents when `maint_require_dependency_ack: true`.

### 4. Wave-ordered execution and hypervisor-aware reboots

When hosts with dependencies are maintained or rebooted together, execution runs wave-by-wave so a host and its upstream dependency are never rebooted in the same concurrent batch:

- **`maint_dependency_order: dependencies_first` (default)**: Run Tier 0 (`pve-01`, then `pve-02` serially due to `maint_ha_groups`) -> verify healthy -> Tier 1 (`pangolin-01`) -> verify healthy -> Tier 2 (`web-01`, `app-01`, `ci-runner-01`).
- **`maint_dependency_order: dependents_first`**: Run leaf hosts first and core infrastructure (`pangolin-01`, `pve-01`/`pve-02`) last. Useful when a gateway carries SSH/tunnel access to downstream hosts.
- **`maint_dependency_order: ignore`**: Bypass wave ordering for manual one-off runs.
- **Avoid double-rebooting guests**: When a hypervisor (`pve-01`) reboots in an earlier wave after its guests were already patched, `reboot.yml` re-checks `reboot_required` on each guest before rebooting it. Guests that already booted onto their new kernel/state when `pve-01` came back up are automatically skipped instead of rebooted twice.
- **Downstream halt on upstream failure (`maint_dependency_abort_on_failure: true`)**: If `pve-01` or `pangolin-01` fails patching, reboot, or verification, automatically skip/abort all downstream hosts that depend on it rather than compounding an outage.
- **Pre-action upstream health check (`maint_check_dependencies: true`)**: Before maintaining or rebooting a dependent host on its own (for example `--limit web-01`), verify its resolved upstream dependencies are reachable.
- **Post-reboot dependent verification (`maint_verify_dependents_after_reboot: true`)**: After rebooting a hypervisor or gateway (`pve-01`, `pangolin-01`), optionally wait for and verify hosted guests / dependent services came back healthy.

## Service restarts and OS reboots

### 1. Stale service restarts (`maint_service_restart_policy`)

When shared libraries (`openssl`, `glibc`, `zlib`, etc.) are patched, running daemons remain on the old in-memory libraries until restarted. Detection runs read-only during `preflight.yml` and after OS patching in `maintain.yml`:

- **RedHat / Fedora**: `needs-restarting -s`
- **Debian / Ubuntu**: `needrestart -b` (`NEEDRESTART-SVC:` lines when `needrestart` is installed)
- **SUSE**: `zypper ps -s`
- **Immutable OS (Flatcar / CoreOS / MicroOS)**: skipped (updates activate on reboot, not in-place)

Restart behavior is controlled by `maint_service_restart_policy`:

- **`report` (default)**: List stale services in the summary (calling out protected/disruptive units) and restart nothing automatically.
- **`allowlist`**: Restart only detected stale services explicitly listed in `maint_service_restart_allow: []` (for example `["nginx", "caddy", "chronyd", "node_exporter"]`).
- **`safe_only`**: Restart detected stale services except anything matching `maint_service_restart_exclude`, which defaults to a protected denylist (`dbus*`, `systemd-*`, `networking*`, `NetworkManager*`, `sshd*`, `docker*`, `containerd*`, `podman*`, `postgresql*`, `mariadb*`, `mysql*`, `gitea-runner*`, `tailscaled*`).

Safeguards:

- Skip redundant service restarts on any host where a reboot is already required and scheduled (`maint_reboot: true`).
- Immediately verify every restarted unit (`systemctl is-active` or OpenRC status) and fail if it does not return healthy.
- Keep excluded/protected stale services visible in the summary report so operators know a manual restart or reboot is still pending.

### 2. Rolling OS reboots (`playbooks/reboot.yml`)

Keep `playbooks/maintain.yml` reboot-free so patching runs fast in parallel across the fleet, and isolate reboots inside `playbooks/reboot.yml` (or chain both via `make maintain-and-reboot` when explicitly desired):

- **Per-distro reboot triggers**: `/var/run/reboot-required` (+ `.pkgs`) and `needrestart -b` on Debian/Ubuntu, `needs-restarting -r` on RedHat/Fedora, `zypper needs-rebooting` on SUSE, running vs installed kernel mismatch on Arch/Alpine, and pending OS updates on Flatcar/CoreOS/MicroOS.
- **Blast-radius protection**: Default `serial: 1` (`maint_reboot_batch_size`) combined with **`max_fail_percentage: 0`**, so if host #1 fails to boot or fails post-boot service health checks after a bad kernel update, Ansible halts immediately and does not reboot subsequent hosts.
- **LXC reboot guard**: LXC containers share the Proxmox host kernel, so kernel-mismatch checks are skipped on LXC and `playbooks/reboot.yml` skips LXC hosts unless `maint_allow_lxc_reboot: true` is explicitly set (for example after a `libc`/`systemd` upgrade).
- **Drain, reboot, verify, resume**: Run pre-reboot drain hooks, reboot via `ansible.builtin.reboot`, wait for SSH (`maint_reboot_timeout`), verify the new kernel/OS version and `maint_verify_services`, and run resume hooks only after verification succeeds.

### 3. Control-node self-awareness

When the server running Ansible (the control node) is itself listed in the inventory, or is hosted as a VM/LXC on a hypervisor in the inventory (such as `pve-01`), rebooting it synchronously mid-play would kill the running Ansible process and abort remaining hosts.

- **Automatic + explicit detection (`roles/preflight/tasks/control_node.yml`)**:
  - Auto-detect the control node during preflight by checking `ansible_connection == 'local'` and comparing the control node's local `machine-id`, FQDN/hostname, and IP addresses (gathered once on `localhost`) against each target host.
  - Allow an explicit inventory override `maint_is_control_node: true` (useful behind NAT/VPNs).
  - Using the resolved dependency graph, also identify any **control-node hosting hypervisor** (for example if the control node is a VM on `pve-01`, `pve-01` is automatically flagged as a control-node ancestor!).
- **Safe execution ordering**:
  - Always schedule the control node (and its hosting hypervisor) in the **final wave**, after all remote hosts finish maintenance and verification, so an updated Python/Ansible/SSH package or brief network hiccup on the control node cannot sever in-flight sessions.
- **Never synchronously reboot itself (`maint_control_node_reboot_policy`)**:
  - **`defer` (default)**: Patch/stage the control node normally, reboot and verify all other hosts first, then skip rebooting the control node (and its hosting hypervisor) while printing a prominent summary banner instructing the operator to reboot it manually once the run exits.
  - **`schedule` (opt-in)**: Run only as the very last task of the final wave after all other hosts succeed and final summary output is flushed, then schedule a detached delayed reboot (`shutdown -r +{{ maint_control_node_reboot_delay_minutes }}` or `systemd-run --on-active=...`, default `1` minute) so Ansible exits cleanly with code `0` before the reboot begins.
  - **`fail`**: Abort in preflight if a reboot is requested and the target set includes the control node or its hosting hypervisor.

## General maintenance and cleanup

All cleanup and maintenance tasks beyond read-only inspection are opt-in or use conservative defaults:

- **Disk and `/boot` guard (preflight)**: Warn at `maint_disk_warn_pct: 80` and fail before patching at `maint_disk_fail_pct: 90` on `/`, `/var`, and `/boot` (skipped for `/boot` on LXC and immutable hosts).
- **Package cleanup**: `maint_cleanup_pkg_autoremove: false`, `maint_cleanup_pkg_cache: false`.
- **Journal vacuuming**: `maint_journal_vacuum_enabled: false`, `maint_journal_max_size: "500M"`, `maint_journal_max_age: "30d"`.
- **Old kernel retention**: `maint_keep_kernels: 2` (non-LXC, non-immutable hosts, opt-in via `maint_cleanup_old_kernels: false`).
- **Config drift scan**: Report new `.dpkg-dist`, `.dpkg-old`, `.rpmnew`, `.rpmsave`, `.pacnew`, and `.pacsave` files in `verify.yml`.
- **Optional container runtime maintenance (`container_maintenance`)**: `maint_container_prune_enabled: false` (safe dangling image and build-cache prune only; never prune volumes).
- **Optional pre/post hooks**: `maint_pre_patch_hook` and `maint_post_patch_hook` (for example triggering external snapshots or maintenance-window alerts, with `no_log: true` support).

## Required variables, flags, and validation gates

All mutating variables default to `false`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `maint_distro_profile` | `auto` | Expected distro profile (`debian`, `redhat`, `suse`, `arch`, `alpine`, `flatcar`, `fedora_coreos`, `microos`, `macos`, or `auto`). |
| `maint_depends_on` | `[]` | Host-level list of upstream inventory hostnames this host depends on (merged additively with group/hypervisor deps). |
| `maint_depends_on_groups` | `[]` | Inventory groups whose members this host depends on. |
| `maint_depends_on_any` | `[]` | Redundant upstream host list where at least one member must remain healthy (for HA pairs like dual DNS). |
| `maint_group_dependencies` | `{}` | Additive map of `group_name: [upstream_hosts]` merged across all groups a host belongs to (prevents group-var clobbering). |
| `maint_hypervisor` | unset | Static hypervisor hostname hosting this VM/LXC (for example `pve-01` or `pve-02`). |
| `maint_hypervisor_type` | unset | Optional hypervisor type on host nodes (for example `proxmox`) for opt-in live guest discovery. |
| `maint_discover_hypervisor_guests` | `false` | Opt-in read-only live guest discovery on hypervisors (`qm list`/`pct list` on Proxmox) to track migrated VMs/LXCs dynamically. |
| `maint_dependency_discovery_command` | unset | Optional external command returning JSON `{ "host": ["dep1", ...] }` for dynamic CMDB/hypervisor dependency discovery. |
| `maint_ha_groups` | `[]` | Groups whose members must never be rebooted concurrently (for example `["proxmox_nodes"]`). |
| `maint_dependency_order` | `dependencies_first` | Wave order when dependent hosts run together (`dependencies_first`, `dependents_first`, or `ignore`). |
| `maint_dependency_abort_on_failure` | `true` | Skip/abort downstream dependents if any upstream dependency fails maintenance, reboot, or verification. |
| `maint_check_dependencies` | `true` | Verify upstream dependencies are reachable before maintaining or rebooting a dependent host. |
| `maint_require_dependency_ack` | `true` | Require `-e maint_allow_dependency_disruption=true` before rebooting a host that has downstream dependents. |
| `maint_allow_dependency_disruption` | `false` | Explicit runtime acknowledgement when rebooting a host with declared or live-discovered dependents. |
| `maint_verify_dependents_after_reboot` | `false` | Opt-in post-reboot verification that hosted guests / dependent hosts returned healthy after an upstream host reboots. |
| `maint_batch_size` | `100%` | Optional execution pacing for `playbooks/maintain.yml` (`serial`). Defaults to all targeted hosts in parallel (`100%`); override with `1`, `2`, `25%`, or progressive batches like `["1", "25%", "100%"]`. |
| `maint_max_fail_percentage` | unset | Optional failure halt threshold for `playbooks/maintain.yml` (set `0` with `maint_batch_size` to halt remaining batches on first failure). |
| `maint_apply_updates` | `false` | Permit OS package patching on mutable distros or update staging on immutable distros. |
| `maint_patch_mode` | `security` | `check_only`, `security`, or `all`. |
| `maint_os_exempt_packages` | `[]` | OS packages exempted/ignored during OS patching. |
| `maint_extra_exempt_packages` | `{}` | Per-manager map of extra packages exempted when `*_upgrade_all` toggles are enabled. |
| `maint_risky_packages` | `[]` | Package rules (`name`, optional `scope`, `max_version` or `block_major_upgrade`, `reason`) flagged before upgrades. |
| `maint_risky_update_action` | `fail` | Behavior in `maintain.yml` when a pending update matches `maint_risky_packages` (`fail`, `skip`, or `warn`). |
| `maint_allow_risky_updates` | `false` | Explicit runtime override to proceed past flagged risky updates after review. |
| `maint_stage_update` | `false` | Alias/explicit Flatcar and immutable OS update-staging toggle (`update_engine_client -check_for_update`, `rpm-ostree upgrade`, `transactional-update`). |
| `maint_extra_packages_enabled` | `false` | Permit updates for configured `npm`/`uv`/`pip`/`pipx`/`cargo`/`go`/`gem`/`flatpak`/`snap`/custom lists. |
| `maint_homebrew_enabled` | `false` | Opt a host into Homebrew inspection (`preflight`) and permit Homebrew action toggles. Alone changes nothing. |
| `maint_homebrew_update_self` | `false` | Update Homebrew/Linuxbrew itself and taps (`brew update`). When `false`, sets `HOMEBREW_NO_AUTO_UPDATE=1`. |
| `maint_homebrew_upgrade_formulae` | `false` | Upgrade Homebrew formulae (`brew upgrade --formula`) on macOS and Linuxbrew. |
| `maint_homebrew_upgrade_casks` | `false` | Upgrade Homebrew casks (`brew upgrade --cask`) on macOS only (auto-skipped on Linux). |
| `maint_homebrew_cleanup` | `false` | Run `brew cleanup --prune={{ maint_homebrew_prune_days }}` (and optional `brew autoremove`). |
| `maint_service_restart_policy` | `report` | Handling for stale services needing restart after library updates (`report`, `allowlist`, or `safe_only`). |
| `maint_service_restart_allow` | `[]` | Explicit service unit allowlist used when `maint_service_restart_policy: allowlist`. |
| `maint_service_restart_exclude` | protected defaults | Denylist of critical/disruptive units never restarted automatically (`dbus*`, `systemd-*`, `sshd*`, `docker*`, DBs, etc.). |
| `maint_reboot` | `false` | Permit rolling host reboots in `playbooks/reboot.yml`. |
| `maint_reboot_batch_size` | `1` | Number of hosts rebooted concurrently (`serial`, with `max_fail_percentage: 0`). |
| `maint_reboot_timeout` | `900` | Seconds to wait for SSH and post-boot readiness. |
| `maint_require_reboot_needed` | `true` | Refuse reboot unless OS reports reboot needed or an immutable update is staged. |
| `maint_allow_unneeded_reboot` | `false` | Explicit override to reboot even when no reboot is indicated. |
| `maint_allow_lxc_reboot` | `false` | Explicit opt-in required before rebooting LXC containers. |
| `maint_is_control_node` | `auto` | Auto-detected (or explicitly `true`) when a target host is the Ansible control node itself. |
| `maint_control_node_reboot_policy` | `defer` | How `playbooks/reboot.yml` handles the control node or its hosting hypervisor (`defer`, `schedule`, or `fail`). |
| `maint_control_node_reboot_delay_minutes` | `1` | Delay in minutes for detached reboot when `maint_control_node_reboot_policy: schedule`. |
| `maint_drain_command` | unset | Optional generic pre-reboot/pre-restart drain command. |
| `maint_resume_command` | unset | Optional generic post-verification resume command. |
| `maint_verify_services` | `[]` | List of systemd/OpenRC services asserted healthy in `verify.yml`. |
| `maint_gitea_runner_enabled` | `false` | Declare that a host runs a Gitea Actions runner. Alone changes nothing. |
| `maint_gitea_runner_maintenance` | `false` | Permit Gitea runner health checks and controlled maintenance. |
| `maint_gitea_runner_image` | unset | New runner image reference; must be digest-pinned (`name@sha256:<64 hex>`). |
| `maint_gitea_runner_update_image` | `false` | Pull digest-pinned runner image and restart its systemd service. |
| `maint_gitea_runner_service` | `gitea-runner` | Systemd unit name for the Gitea runner. |
| `maint_gitea_runner_container` | `gitea-runner` | Docker container name for the Gitea runner. |
| `maint_gitea_runner_drain_command` | unset | Optional drain command before Gitea runner restart or host reboot. |
| `maint_gitea_runner_resume_command` | unset | Optional resume command after Gitea runner validation succeeds. |
| `maint_gitea_runner_allow_undrained` | `false` | Explicit acknowledgement required to restart/reboot a Gitea runner without a drain command. |

### Validation assertions

Fail fast in preflight if any of the following hold:

- Detected OS does not match the host's configured `maint_distro_profile`.
- Any host referenced in `maint_depends_on` is missing from inventory, or a circular dependency exists in the dependency graph.
- Rebooting a host that has downstream dependents when `maint_require_dependency_ack: true` and `maint_allow_dependency_disruption: false`.
- An upstream host in `maint_depends_on` is unreachable (when `maint_check_dependencies: true`) or failed earlier in the same run (when `maint_dependency_abort_on_failure: true`).
- Free disk space on `/`, `/var`, or `/boot` is below the safety threshold when `maint_apply_updates: true`.
- `maint_patch_mode: security` is requested on `arch` without `maint_arch_allow_full_upgrade: true`.
- A pending OS, Homebrew, or extra package update matches `maint_risky_packages` during `maintain.yml` while `maint_risky_update_action: fail` and `maint_allow_risky_updates: false`.
- `maint_os_exempt_packages` contains an upgradable package on `debian` that is not held when `maint_apt_manage_holds: false` (preventing silent upgrade of an exempt package).
- `maint_reboot: true` is run when no reboot is needed / no immutable update is staged and `maint_allow_unneeded_reboot: true` was not supplied.
- `maint_gitea_runner_update_image: true` unless both `maint_gitea_runner_enabled` and `maint_gitea_runner_maintenance` are `true`.
- `maint_gitea_runner_image` is not digest-pinned (`name@sha256:<64 hex>`). Never accept mutable tags such as `latest`.
- Any configured drain command (`maint_drain_command` or `maint_gitea_runner_drain_command`) exits nonzero.
- A Gitea runner restart or reboot is attempted without a drain command and without `maint_gitea_runner_allow_undrained: true`.

## Playbooks

### `playbooks/preflight.yml`

Read-only; safe to run frequently across the entire fleet.

1. Verify SSH connectivity, privilege escalation, LXC/VM type, and OS identity against `maint_distro_profile`.
2. Check disk capacity (`/`, `/var`, `/boot`), memory, time sync (`timedatectl`/`chronyc`), failed systemd/OpenRC units, and package-manager health.
3. Inspect pending OS updates, reboot-required state (including `update_engine_client -status`, `needs-restarting`, `/var/run/reboot-required`, `rpm-ostree status`, `zypper needs-rebooting`), and stale services needing restart.
4. When enabled, inspect outdated Homebrew formulae/casks (`brew outdated --json=v2`) and configured extra package managers, and evaluate all pending candidate versions against `maint_risky_packages` and `maint_*_exempt_*`.
5. On optional Gitea runner hosts, inspect runner service, container state, and configured image without reading `/var/lib/gitea-runner/runner.env`.
6. Emit a concise per-host summary report (distro, OS/kernel version, pending updates, reboot needed, failed units, runner/Homebrew status).

### `playbooks/maintain.yml`

Runs across all targeted hosts in parallel by default (`serial: "{{ maint_batch_size | default('100%') }}"`), while allowing operators to target a single host (`--limit web-01`), a distro or functional group (`--limit debian`), or the entire fleet, and optionally pace execution one host or batch at a time (`-e maint_batch_size=1`, optionally paired with `-e maint_max_fail_percentage=0`).

Runs preflight first, then executes only explicitly enabled maintenance stages without rebooting:

1. Optional pre-patch hook (`maint_pre_patch_hook`).
2. OS patching or immutable update staging (`os_maintenance`) when `maint_apply_updates: true` or `maint_stage_update: true`.
3. Non-OS package updates (`extra_packages`) when `maint_extra_packages_enabled: true`.
4. Homebrew maintenance (`homebrew_maintenance`) when `maint_homebrew_enabled: true` and one or more action toggles (`maint_homebrew_update_self`, `maint_homebrew_upgrade_formulae`, `maint_homebrew_upgrade_casks`, `maint_homebrew_cleanup`) are enabled.
5. Stale service restart evaluation (`maint_service_restart_policy`: `report`, `allowlist`, or `safe_only`) with post-restart health verification.
6. Optional cleanup (package cache, journal vacuum, safe container prune) when toggled on.
7. Optional Gitea runner image update (`gitea_runner_maintenance`) when explicitly enabled with a digest-pinned image.
8. Optional post-patch hook (`maint_post_patch_hook`) and post-maintenance status summary (including pending reboots and any remaining stale services).

### `playbooks/reboot.yml`

Runs only with `maint_reboot=true`, using `serial: "{{ maint_reboot_batch_size | default(1) }}"` and `max_fail_percentage: 0` (stop-on-first-failure):

1. Run preflight and enforce the reboot-needed / staged-update gate and LXC reboot guard (`maint_allow_lxc_reboot`).
2. Execute configured drain commands (`maint_drain_command` and/or `maint_gitea_runner_drain_command`) before reboot.
3. Reboot hosts in controlled batches (`serial: 1` default).
4. Wait for SSH to return (`maint_reboot_timeout`), then verify OS/kernel version, `update-engine` (Flatcar), Docker/Podman, `maint_verify_services`, and optional Gitea runner health.
5. Run configured resume commands only after verification succeeds; halt remaining batches if verification fails.

### `playbooks/verify.yml`

Read-only post-maintenance verification. Reports OS/kernel version, update status, failed units, config drift files (`.dpkg-dist`/`.rpmnew`/`.pacnew`), requested services (`maint_verify_services`), container runtime health, and optional Gitea runner state. Exits nonzero if required services are unhealthy or unexpected failed units exist.

## Optional Gitea Actions runner integration

Preserved verbatim in safety spirit from the original Flatcar plan, and decoupled so it works on Flatcar or any Linux host running a Gitea runner:

- Never affects hosts where `maint_gitea_runner_enabled: false`.
- Never obtains, rotates, reads, or logs `/var/lib/gitea-runner/runner.env` or registration tokens (`no_log: true` wherever container env or hooks are touched).
- Never assumes a Gitea URL or API; draining and resuming use optional operator-supplied commands.
- Requires digest-pinned image references (`name@sha256:<64 hex>`) and restarts the managed systemd unit rather than starting unmanaged containers.
- Verifies both the systemd unit and named container are active/running afterward.

## Makefile and example operating commands

Provide a `Makefile` following the `ansible-service-deployment` pattern, with `INVENTORY`, `LIMIT`, `VAULT=0/1`, `CHECK=0/1`, `EXTRA_ARGS`, and optional `ANSIBLE_USER` (only passing `-u` when explicitly overridden so per-distro `ansible_user` in inventory works seamlessly):

```bash
# Inspect entire fleet (read-only)
make preflight
# or directly:
ansible-playbook -i inventory/hosts.yml playbooks/preflight.yml

# Security-patch a single server
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  --limit web-01 \
  -e maint_apply_updates=true \
  -e maint_patch_mode=security

# Security-patch only Debian and RedHat groups (all at once by default, no reboot)
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  --limit 'debian:redhat' \
  -e maint_apply_updates=true \
  -e maint_patch_mode=security

# Patch an entire group or fleet one server at a time (optional rolling pacing; halt on first failure)
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  -e maint_apply_updates=true \
  -e maint_batch_size=1 \
  -e maint_max_fail_percentage=0

# Stage updates on Flatcar hosts without rebooting
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  --limit flatcar \
  -e maint_stage_update=true

# Update OS packages, configured uv/npm/pip lists, and Homebrew self + formulae (dry run first with --check)
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  -e maint_apply_updates=true \
  -e maint_extra_packages_enabled=true \
  -e maint_homebrew_update_self=true \
  -e maint_homebrew_upgrade_formulae=true \
  --check

# Update macOS Homebrew casks explicitly (without touching OS packages)
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  --limit macos \
  -e maint_homebrew_update_self=true \
  -e maint_homebrew_upgrade_casks=true \
  -e maint_homebrew_cleanup=true

# Reboot one host at a time in dependency wave order (halts on first failure)
ansible-playbook -i inventory/hosts.yml playbooks/reboot.yml \
  -e maint_reboot=true \
  -e maint_allow_dependency_disruption=true

# Reboot leaf dependents first and core infrastructure (such as pangolin-01) last
ansible-playbook -i inventory/hosts.yml playbooks/reboot.yml \
  -e maint_reboot=true \
  -e maint_dependency_order=dependents_first \
  -e maint_allow_dependency_disruption=true

# Single-command convenience wrapper: maintain (parallel) -> reboot (serial) -> verify
make maintain-and-reboot LIMIT=debian EXTRA_ARGS="-e maint_apply_updates=true -e maint_service_restart_policy=allowlist"

# Controlled digest-pinned Gitea runner image update
ansible-playbook -i inventory/hosts.yml playbooks/maintain.yml \
  --limit gitea_runners \
  -e maint_gitea_runner_maintenance=true \
  -e maint_gitea_runner_update_image=true \
  -e 'maint_gitea_runner_image=docker.io/gitea/act_runner@sha256:REPLACE_WITH_64_HEX_DIGEST'

# Post-maintenance verification across the fleet
ansible-playbook -i inventory/hosts.yml playbooks/verify.yml
```

## Nix flake, Gitea CI guardrails, and quality gates

Follow all tooling and CI guardrails from `ansible-service-deployment`:

- **`flake.nix` and `flake.lock`**: Target `x86_64-linux`, `aarch64-linux`, and `aarch64-darwin` on `nixpkgs-unstable` (do not include `x86_64-darwin`). Provide `ansible`, `ansible-lint`, `yamllint`, `python3` (with `pyyaml` and `jinja2`), `gitleaks`, and `gnumake`.
- **Static Gitleaks binary in CI**: Never run `docker run -v "$PWD:/repo"` on Docker-outside-of-Docker Gitea runners. Download the pinned Linux `gitleaks` release tarball matching `uname -m` and run `gitleaks git --config .gitleaks.toml --redact --verbose .`.
- **Container-safe Nix install in CI**: Pre-create `/nix` and `/etc/nix`, configure `sandbox = false`, `filter-syscalls = false`, and `build-users-group =`, download the installer to `/tmp/nix-install.sh` (no `curl | sh`), verify `test -s`, execute, and verify `nix --version`.
- **Validation scripts**:
  - `scripts/validate-repo.py --require-nix`: validates all YAML files, `ansible-playbook --syntax-check` across all playbooks with `inventory/hosts.yml.example`, `ansible-lint`, `yamllint`, and `nix flake check --no-build --all-systems`.
  - `scripts/test-ci-guards.py`: verifies zero external Galaxy collection dependencies, static Gitleaks usage, container-safe Nix install, `--require-nix` enforcement in CI, no `curl | sh`, and no mutable container image tags in defaults.

### Local verification checklist

Before committing or opening a PR:

```bash
python3 -m py_compile scripts/*.py
scripts/test-ci-guards.py
scripts/validate-repo.py --require-nix
gitleaks dir --config .gitleaks.toml --redact --verbose .
```

### Automated and mocked test coverage

Add lightweight container/Molecule or fixture-based tests covering:

- Distro profile mismatch refusal (for example Flatcar host placed in `debian` group).
- Read-only preflight across Debian, RedHat, Alpine, and mocked Flatcar/macOS hosts.
- Security patching vs full patching, plus Arch partial-upgrade refusal.
- Package exemption (`maint_os_exempt_packages`, `maint_homebrew_exempt_*`, `maint_extra_exempt_packages`) enforcement across distros and managers.
- Risky update detection (`maint_risky_packages`): bare name match, `max_version` ceiling match, `block_major_upgrade` detection, `fail` gate refusal, `skip` auto-exemption, and `-e maint_allow_risky_updates=true` override.
- Flatcar update staging without reboot and reboot refusal when no update is staged.
- Extra package manager updates (`npm`, `uv`, `pip` venv, missing manager warning/failure) and PEP 668 guard.
- Homebrew strict opt-in: master toggle off (skipped), master toggle on with all action flags false (read-only/no-op), missing `brew` (graceful skip), `HOMEBREW_NO_AUTO_UPDATE=1` enforced when `maint_homebrew_update_self: false`, `--formula` vs `--cask` isolation (casks skipped on Linuxbrew), non-root execution, and `--check` outdated inspection.
- LXC mode skipping `/boot` and kernel reboot checks, and LXC reboot guard (`maint_allow_lxc_reboot: false`).
- Stale service restart policy: `report` (no restarts), `allowlist` (only listed units), `safe_only` (honors protected default denylist like `dbus*`/`sshd*`/`docker*`), skipped when reboot is scheduled, and post-restart health check failure.
- Rolling reboot safety: `serial: 1` + `max_fail_percentage: 0` halting before host #2 on post-boot verification failure.
- Host dependency graph: additive union across `maint_depends_on`, `maint_group_dependencies`, `maint_hypervisor`, and mocked live Proxmox (`qm list`/`pct list`) / `maint_dependency_discovery_command` output; multi-tier wave ordering (`dependencies_first` and `dependents_first`); `maint_ha_groups` anti-affinity (`pve-01` vs `pve-02` never rebooted concurrently); cycle refusal; unknown dependency refusal; blast-radius reboot gate (`maint_allow_dependency_disruption`); skipping redundant guest reboot after hypervisor reboot; and downstream abort when an upstream dependency fails.
- Control-node self-awareness: auto-detection of the control node and its hosting hypervisor, final-wave ordering, `defer` skipping self-reboot with summary notice, `schedule` issuing detached delayed reboot without synchronous `ansible.builtin.reboot`, and `fail` aborting cleanly in preflight.
- Gitea runner skipped by default, mutable tag refusal, digest-pinned update + restart, drain failure abort, and zero secrets in task output.

## Acceptance criteria

The repository is complete when another operator can:

1. Add existing hosts across multiple distros (including Flatcar and optional macOS) into a gitignored `inventory/hosts.yml` using the provided examples.
2. Run `preflight.yml` fleet-wide or per-distro with zero state changes and clear OS/update/health reporting.
3. Safely patch traditional Linux distros (`apt`, `dnf`/`rpm`, `zypper`, `pacman`, `apk`) in security or full mode without unintended reboots or interactive hangs.
4. Stage immutable OS updates (Flatcar `update_engine_client`, plus CoreOS/MicroOS patterns) without rebooting.
5. Update user-declared non-OS packages (`npm`, `uv`, `pip`, `pipx`, `cargo`, `go`, etc.) via inventory/group variables.
6. Opt hosts into Homebrew maintenance and independently toggle Homebrew/Linuxbrew self-updates, formula upgrades, macOS cask upgrades, and cleanup without failing on non-Homebrew hosts.
7. Exempt specific packages from updates (`maint_os_exempt_packages`, `maint_homebrew_exempt_*`, `maint_extra_exempt_packages`) and flag or gate risky version upgrades (`maint_risky_packages`) before any mutation occurs.
8. Compose multi-source host, group, hypervisor, and optional live-discovered dependencies (`maint_depends_on`, `maint_group_dependencies`, `maint_hypervisor`, `maint_ha_groups`, `maint_discover_hypervisor_guests`) without group-var clobbering, validate against cycles, execute waves in dependency order, prevent concurrent HA/hypervisor reboots, avoid redundant guest double-reboots, halt downstream hosts if an upstream dependency fails, and gate reboots of core hosts with blast-radius awareness.
9. Handle stale services safely via `maint_service_restart_policy` (`report`, `allowlist`, `safe_only`), protect the control node (and its hosting hypervisor) from mid-run self-reboots via `maint_control_node_reboot_policy` (`defer`, `schedule`, `fail`), and reboot remote hosts one at a time (`serial: 1`, `max_fail_percentage: 0`) only after explicit opt-in, with optional drain/resume hooks and post-boot verification.
10. Maintain optional Gitea Actions runners only when explicitly opted in and using digest-pinned images.
11. Pass all CI and local quality gates (`validate-repo.py --require-nix`, `test-ci-guards.py`, `ansible-lint`, `yamllint`, and `gitleaks`) with zero secrets in Git or Ansible logs.

## Optional enhancements to consider (not required for v1)

These can be enabled in v1 or phased into v2 depending on your fleet needs:

- **Fleet summary report & notifications**: Export a per-run Markdown/JSON summary locally on the control node (host, distro, patches applied, pending reboot, drift files) and optional webhook notification (`ntfy`, Gotify, Discord, Slack) with `no_log: true`.
- **Hardware firmware checks (`fwupdmgr`)**: Optional `maint_fwupd_enabled: false` check/staging for bare-metal Linux servers (automatically skipped on VMs and LXC).
- **TLS certificate & timer health checks**: Preflight checks verifying `unattended-upgrades`/`dnf-automatic`/`update-engine` timer health and warning on expiring local TLS certificates.
- **Pre-maintenance backup/snapshot integrations**: Documented hook examples for triggering Proxmox snapshots or ZFS/Btrfs snapshots before `maint_apply_updates=true` without coupling the repo to Proxmox.
