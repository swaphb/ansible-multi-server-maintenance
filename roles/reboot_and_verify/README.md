# Reboot and verify role

## TL;DR

> `roles/reboot_and_verify` implements gated rolling reboots (`tasks/reboot.yml`) and read-only post-maintenance verification (`tasks/verify.yml`). Reboots require `maint_reboot: true`, re-check live OS reboot-required status, apply six safety guards including control-node protection, and run post-boot verification before resuming workloads.

---

## Task entrypoints

- `tasks/main.yml` dispatches to `tasks/reboot.yml` when `maint_reboot` is `true`, or to `tasks/verify.yml` when `maint_reboot` is `false`.
- `tasks/reboot.yml` runs inside `playbooks/reboot.yml` waves (`serial: maint_reboot_batch_size`, `max_fail_percentage: 0`). It checks upstream failures, refreshes live reboot status, applies all six reboot safety guards, runs drain hooks (`no_log: true`), reboots via `ansible.builtin.reboot`, invokes `tasks/verify.yml`, and runs resume hooks (`no_log: true`) only after verification succeeds.
- `tasks/verify.yml` runs standalone in `playbooks/verify.yml` or after rebooting. It verifies OS and kernel versions, immutable deployment status, failed `systemd` or OpenRC units, configuration drift files under `maint_verify_config_drift_paths`, required services in `maint_verify_services`, Docker or Podman health, optional Gitea runner health, and optional dependent reachability.

For the full wave, blast-radius, and control-node protection design, see [dependencies-reboots-and-self-awareness.md](/docs/dependencies-reboots-and-self-awareness.md).

## Role variables

All defaults live in [roles/reboot_and_verify/defaults/main.yml](/roles/reboot_and_verify/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_reboot` | `false` | Master opt-in switch required to execute `tasks/reboot.yml`. |
| `maint_reboot_timeout` | `900` | Seconds to wait for SSH readiness after `ansible.builtin.reboot`. |
| `maint_reboot_batch_size` | `1` | Serial batch size used by `playbooks/reboot.yml` waves. |
| `maint_require_reboot_needed` | `true` | Refuses to reboot hosts that do not report a reboot requirement unless overridden. |
| `maint_allow_unneeded_reboot` | `false` | Overrides `maint_require_reboot_needed` to reboot hosts without a pending reboot flag. |
| `maint_allow_lxc_reboot` | `false` | Permits rebooting detected LXC containers. Skipped by default because LXC shares the host kernel. |
| `maint_raw_mode` | `false` | Uses minimal `raw` checks for Python-less Flatcar or Alpine hosts. |
| `maint_require_dependency_ack` | `true` | Requires `maint_allow_dependency_disruption: true` before rebooting hosts with downstream dependents. |
| `maint_allow_dependency_disruption` | `false` | Explicit acknowledgement authorizing reboots of hosts with downstream dependents. |
| `maint_dependency_abort_on_failure` | `true` | Aborts rebooting a host when an upstream dependency failed in an earlier wave. |
| `maint_verify_dependents_after_reboot` | `false` | Waits for downstream dependents to respond via `wait_for_connection` during `verify.yml`. |
| `maint_dependent_verify_timeout` | `300` | Timeout in seconds for each dependent reachability check. |
| `maint_control_node_reboot_policy` | `defer` | Policy for the control node and its hosting hypervisor (`defer`, `schedule`, or `fail`). |
| `maint_control_node_reboot_delay_minutes` | `1` | Delay in minutes for `shutdown -r +<N>` when `maint_control_node_reboot_policy` is `schedule`. |
| `maint_drain_command` | `""` | Generic pre-reboot drain hook (`argv` list or command string) run with `no_log: true`. |
| `maint_resume_command` | `""` | Generic post-verification resume hook (`argv` list or command string) run with `no_log: true`. |
| `maint_verify_services` | `[]` | `systemd` or OpenRC service names asserted active during `verify.yml`. |
| `maint_verify_fail_on_failed_units` | `true` | Fails `verify.yml` if any failed `systemd` units or crashed OpenRC services are found. |
| `maint_verify_config_drift_paths` | `['/etc']` | Directories scanned recursively for `.dpkg-dist`, `.dpkg-old`, `.rpmnew`, `.rpmsave`, `.pacnew`, and `.pacsave` files. |
| `maint_gitea_runner_enabled` | `false` | Activates Gitea runner drain-guard checks before reboot and active/running assertions in `verify.yml`. |
| `maint_gitea_runner_service` | `gitea-runner` | Gitea runner systemd unit name verified in `verify.yml`. |
| `maint_gitea_runner_container` | `gitea-runner` | Gitea runner Docker container name verified in `verify.yml`. |
| `maint_gitea_runner_drain_command` | `""` | Runner-specific pre-reboot drain hook (`no_log: true`). |
| `maint_gitea_runner_resume_command` | `""` | Runner-specific post-verification resume hook (`no_log: true`). |
| `maint_gitea_runner_allow_undrained` | `false` | Explicit acknowledgement permitting reboot of a Gitea runner host without a drain command. |

## Published facts

- Reboot execution: `maint_wave_started`, `maint_wave_succeeded`, `maint_host_rebooted`, `maint_reboot_skipped`, `maint_reboot_skipped_reason`, `maint_reboot_deferred`, `maint_reboot_scheduled`
- Verification: `maint_verified_os`, `maint_verified_kernel`, `maint_verified_immutable_status`, `maint_verified_failed_units`, `maint_config_drift_files`, `maint_verified_container_runtime`
