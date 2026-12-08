# Preflight role

## TL;DR

> `roles/preflight` runs read-only control-node detection, dependency graph resolution, OS identity verification, host health and pending-update inspection, and risky-update evaluation. It publishes normalized host facts and dynamic wave groups (`maint_wave_0` through `maint_wave_7` and `maint_wave_control`) consumed by every downstream maintenance and reboot role.

---

## Task entrypoints

`playbooks/preflight.yml`, `playbooks/maintain.yml`, `playbooks/reboot.yml`, and `playbooks/verify.yml` invoke either the full role (`tasks/main.yml`) or individual task files via `tasks_from`:

- `tasks/control_node.yml` identifies the Ansible control node and sets `maint_detected_control_node`.
- `tasks/dependency_graph.yml` merges static, group, hypervisor, and discovered dependencies, validates against cycles and unknown references, and populates dynamic wave groups via `group_by`.
- `tasks/os_identity.yml` verifies OS identity against `maint_distro_profile` and detects immutable and LXC hosts.
- `tasks/health_checks.yml` checks upstream dependency reachability, filesystem capacity, failed units, time sync, pending OS updates, optional Homebrew and extra package candidates, and optional Gitea runner status.
- `tasks/risky_updates.yml` evaluates pending candidates against `maint_risky_packages` and enforces `maint_risky_update_action` when `maint_enforce_risky_gate` is `true`.

For architectural walkthroughs, see [distros-and-patching.md](/docs/distros-and-patching.md) and [dependencies-reboots-and-self-awareness.md](/docs/dependencies-reboots-and-self-awareness.md).

## Role variables

All defaults live in [roles/preflight/defaults/main.yml](/roles/preflight/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_distro_profile` | `auto` | Expected distro profile (`auto`, `debian`, `redhat`, `suse`, `arch`, `alpine`, `flatcar`, `fedora_coreos`, `microos`, `macos`). |
| `maint_is_lxc` | `auto` | LXC container override (`auto`, `true`, `false`). |
| `maint_raw_mode` | `false` | Enables minimal Python-less `raw` preflight for Flatcar or Alpine hosts. |
| `maint_is_control_node` | `auto` | Control-node detection mode (`auto`, `true`, `false`). |
| `maint_control_node_reboot_policy` | `defer` | Reboot policy for the control node and its hosting hypervisor (`defer`, `schedule`, `fail`). |
| `maint_control_node_reboot_delay_minutes` | `1` | Delay in minutes when `maint_control_node_reboot_policy` is `schedule`. |
| `maint_control_node_check_machine_id` | `true` | Compares target `/etc/machine-id` against `localhost` during `auto` control-node detection. |
| `maint_depends_on` | `[]` | Upstream inventory hostnames this host depends on. |
| `maint_depends_on_groups` | `[]` | Upstream inventory groups whose members this host depends on. |
| `maint_depends_on_any` | `[]` | Redundant upstream hosts where at least one must be reachable. |
| `maint_group_dependencies` | `{}` | Additive map of `group_name: [upstream_hosts]` merged across all groups a host belongs to. |
| `maint_hypervisor` | `""` | Static upstream hypervisor hostname for a VM or container guest. |
| `maint_hypervisor_type` | `""` | Hypervisor type (`proxmox` enables live guest discovery and marks control-node hypervisor ancestors). |
| `maint_vmid` | `""` | Numeric Proxmox VM or LXC ID used to match live guests to inventory hostnames. |
| `maint_discover_hypervisor_guests` | `false` | Enables read-only `qm list` and `pct list` discovery on `proxmox` hypervisors. |
| `maint_dependency_discovery_command` | `""` | Local command outputting JSON `{host: [upstream_hosts]}`. Runs with `no_log: true`. |
| `maint_ha_groups` | `[]` | Inventory groups whose non-control members receive distinct wave slots in reboot mode. |
| `maint_dependency_order` | `dependencies_first` | Wave ordering mode (`dependencies_first`, `dependents_first`, `ignore`). |
| `maint_dependency_mode` | `maintain` | Graph scheduling mode (`preflight`, `maintain`, `reboot`). |
| `maint_dependency_abort_on_failure` | `true` | Aborts downstream hosts when an upstream dependency failed in an earlier wave. |
| `maint_check_dependencies` | `true` | Pings upstream dependencies during preflight. |
| `maint_require_dependency_ack` | `true` | Requires `maint_allow_dependency_disruption=true` before rebooting hosts with dependents. |
| `maint_allow_dependency_disruption` | `false` | Explicit acknowledgement for rebooting hosts with downstream dependents. |
| `maint_disk_warn_pct` | `80` | Filesystem usage percentage that prints a warning. |
| `maint_disk_fail_pct` | `90` | Filesystem usage percentage that fails preflight when updates or staging are active. |
| `maint_apply_updates` | `false` | Global opt-in flag checked by disk and mutating guards. |
| `maint_stage_update` | `false` | Immutable OS update staging opt-in flag. |
| `maint_patch_mode` | `security` | Patching scope (`check_only`, `security`, `all`). |
| `maint_reboot` | `false` | Global reboot opt-in flag checked by the `fail` control-node policy. |
| `maint_risky_packages` | `[]` | List of risky package globs or rule mappings (`name`, `scope`, `max_version`, `block_major_upgrade`, `reason`). |
| `maint_risky_update_action` | `fail` | Action when risky updates match (`fail`, `skip`, `warn`). |
| `maint_allow_risky_updates` | `false` | Overrides a `fail` or `skip` risky-update gate with a warning. |
| `maint_enforce_risky_gate` | `false` | Enforces `maint_risky_update_action` (`false` in preflight, `true` in `maintain.yml`). |
| `maint_os_exempt_packages` | `[]` | OS package globs excluded from OS patching and risky-update checks. |
| `maint_extra_exempt_packages` | `{}` | Per-manager map of non-OS package exemptions. |
| `maint_homebrew_enabled` | `false` | Enables read-only Homebrew outdated inspection in preflight. |
| `maint_homebrew_bin` | `""` | Optional explicit path to `brew`. |
| `maint_homebrew_user` | `""` | Optional explicit non-root user for running `brew`. |
| `maint_homebrew_exempt_formulae` | `[]` | Homebrew formulae excluded from risky-update matching. |
| `maint_homebrew_exempt_casks` | `[]` | Homebrew casks excluded from risky-update matching. |
| `maint_homebrew_doctor_check` | `false` | Runs read-only `brew doctor` and warns on non-zero exit. |
| `maint_extra_packages_enabled` | `false` | Enables read-only preflight inspection of `npm` globals and `pip` virtual environments. |
| `maint_npm_packages` | `[]` | Triggers read-only `npm outdated -g --json` when non-empty. |
| `maint_npm_update_all_global` | `false` | Triggers read-only `npm outdated -g --json` when `true`. |
| `maint_pip_packages` | `[]` | Triggers read-only `pip list --outdated --format=json` on configured `venv` entries. |
| `maint_gitea_runner_enabled` | `false` | Enables read-only Gitea runner service and container status inspection. |
| `maint_gitea_runner_service` | `gitea-runner` | Systemd unit name inspected when `maint_gitea_runner_enabled` is `true`. |
| `maint_gitea_runner_container` | `gitea-runner` | Docker container name inspected when `maint_gitea_runner_enabled` is `true`. |

## Published facts

Downstream roles and playbooks read these facts set by `preflight`:

- Identity: `maint_effective_distro`, `maint_is_immutable`, `maint_effective_is_lxc`, `maint_os_version`, `maint_kernel_version`
- Control node and waves: `maint_detected_control_node`, `maint_is_control_node_ancestor`, `maint_resolved_depends_on`, `maint_resolved_dependents`, `maint_resolved_hypervisor`, `maint_wave_tier`, `maint_wave_group`
- Health and updates: `maint_disk_usage`, `maint_failed_units`, `maint_time_sync_status`, `maint_pending_updates`, `maint_all_pending_candidates`, `maint_reboot_required`, `maint_reboot_reason`, `maint_stale_services`, `maint_flagged_risky_updates`
- Effective exemptions: `maint_effective_os_exempt_packages`, `maint_effective_homebrew_exempt_formulae`, `maint_effective_homebrew_exempt_casks`, `maint_effective_extra_exempt_packages`
