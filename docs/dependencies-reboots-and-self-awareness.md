# Dependencies, rolling reboots, and control-node protection

## TL;DR

> Preflight resolves an additive dependency graph across host declarations, groups, hypervisors, and optional live discovery, then schedules hosts into ordered waves `maint_wave_0` through `maint_wave_7` with the Ansible control node and its hosting hypervisor placed last in `maint_wave_control`. Rolling reboots run serially with `max_fail_percentage: 0`, HA anti-affinity spacing, and six safety guards that prevent duplicate guest reboots, accidental LXC or unneeded reboots, unacknowledged blast radius, and control-node self-disconnection.

---

## Declaring dependencies and hypervisors

Dependencies are merged additively across every source for each host in `groups['all']`, so assigning a host to multiple groups never overwrites another group's dependencies.

| Variable | Scope | Purpose |
| --- | --- | --- |
| `maint_depends_on` | Host or group | List of upstream inventory hostnames this host depends on. |
| `maint_depends_on_groups` | Host or group | List of inventory group names whose members are all upstream dependencies of this host. |
| `maint_depends_on_any` | Host or group | Redundant upstream hosts where at least one member must respond to `ansible.builtin.ping` during preflight. |
| `maint_group_dependencies` | Inventory (`all`) | Mapping of `group_name: [upstream_hosts]` merged across all groups a host belongs to. |
| `maint_hypervisor` | Host | Static upstream hypervisor hostname. Added as an upstream dependency and tracked for guest reboot deduplication and control-node ancestor detection. |
| `maint_hypervisor_type` | Hypervisor host | Set to `proxmox` on Proxmox nodes to enable optional live guest discovery and mark hypervisor ancestors. |
| `maint_vmid` | Guest host | Numeric VM or LXC ID used to match live Proxmox guests to inventory hostnames. |
| `maint_discover_hypervisor_guests` | Global or hypervisor | When `true` on hosts with `maint_hypervisor_type: proxmox`, runs read-only `qm list` and `pct list` to match live guests to inventory hosts by hostname or `maint_vmid`. |
| `maint_dependency_discovery_command` | Global | Optional local command (`argv` list or command string, run once on `localhost` with `no_log: true`) that prints a JSON object mapping inventory hostnames to lists of upstream dependencies. |

Preflight fails fast if any dependency references an unknown host or group, or if the combined graph contains a cycle.

## Wave scheduling, HA anti-affinity, and failure propagation

After topological sorting, hosts are placed into dynamic wave groups via `ansible.builtin.group_by`:

- `maint_dependency_order: dependencies_first` (default) assigns upstream dependencies to lower wave numbers (`maint_wave_0` first) and downstream dependents to higher wave numbers.
- `maint_dependency_order: dependents_first` reverses wave slots so downstream guests run before their upstream dependencies.
- `maint_dependency_order: ignore` places all non-control hosts into `maint_wave_0`.

In reboot mode (`playbooks/reboot.yml` or `maint_reboot=true`), any group listed in `maint_ha_groups` receives distinct wave slots for its non-control members so no two members of an HA cluster reboot in the same wave. Wave slots are clamped at `maint_wave_7`, and the Ansible control node plus any hosting hypervisor ancestor move to `maint_wave_control` so they always run last.

```mermaid
flowchart TD
    A["Detect control node (control_node.yml)"] --> B["Merge static, group, hypervisor, and discovered dependencies"]
    B --> C{"Unknown refs or cycle?"}
    C -->|Yes| D["Fail fast in preflight"]
    C -->|No| E["Compute topological tiers and reverse blast radius"]
    E --> F["Apply maint_ha_groups wave spacing in reboot mode"]
    F --> G["Assign maint_wave_0..7 and maint_wave_control"]
    G --> H["Execute waves sequentially (maintain.yml or reboot.yml)"]
    H --> I{"Upstream dependency failed in earlier wave?"}
    I -->|Yes| J["Abort downstream host when maint_dependency_abort_on_failure is true"]
    I -->|No| K["Run wave tasks or reboot safety guards"]
    K --> L{"Host in maint_wave_control during reboot?"}
    L -->|Yes| M["Apply maint_control_node_reboot_policy (defer, schedule, or fail)"]
    L -->|No| N["Drain, reboot, verify, and resume"]
    N --> O["Post-maintenance verification (verify.yml)"]
    M --> O
```

Both `playbooks/tasks/maintain_wave.yml` and `playbooks/tasks/reboot_wave.yml` record failed hosts in `maint_wave_failed_hosts` on `localhost`. When `maint_dependency_abort_on_failure: true` (default), any downstream host whose upstream dependency failed in an earlier wave aborts before making changes.

Preflight also verifies upstream reachability with `ansible.builtin.ping` when `maint_check_dependencies: true` (default). All hosts in `maint_resolved_depends_on` must be reachable, and at least one host in `maint_depends_on_any` must be reachable.

## Control-node self-awareness

If Ansible reboots the machine executing `ansible-playbook` or the hypervisor hosting that machine, the SSH control session terminates mid-run and leaves the remaining fleet half-maintained. `roles/preflight/tasks/control_node.yml` prevents that outcome automatically.

When `maint_is_control_node` is `auto` (default), a target host is identified as the control node if any of these checks match:

- `ansible_connection` is `local`, `inventory_hostname` is `localhost`, or `ansible_host` is `127.0.0.1`, `::1`, or `localhost`.
- Target `/etc/machine-id` matches `localhost` `/etc/machine-id` (controlled by `maint_control_node_check_machine_id`, default `true`).
- Target `inventory_hostname`, `ansible_host`, `fqdn`, `hostname`, or `nodename` matches the control node's hostnames.
- Target non-loopback, non-link-local IPv4 or IPv6 addresses intersect the control node's addresses.

You can override automatic detection per host by setting `maint_is_control_node` to `true` or `false`.

The dependency graph also walks upstream hypervisor edges from every detected control node and marks hosting hypervisors as `maint_is_control_node_ancestor: true`. Both control nodes and their hosting hypervisor ancestors move into `maint_wave_control` and never execute a synchronous `ansible.builtin.reboot`.

`maint_control_node_reboot_policy` governs reboot behavior for protected hosts:

- `defer` (default) skips the reboot, marks `maint_reboot_deferred: true`, and prints manual reboot instructions after every other host finishes.
- `schedule` runs `maint_drain_command` if configured, schedules `shutdown -r +<maint_control_node_reboot_delay_minutes>` (default `1` minute), marks `maint_reboot_scheduled: true`, and lets Ansible exit cleanly before the reboot starts.
- `fail` aborts in preflight and reboot whenever `maint_reboot=true` targets a control node or its hosting hypervisor.

## Rolling reboot safety guards

`playbooks/reboot.yml` runs every wave with `serial: "{{ maint_reboot_batch_size | default(1) }}"` and `max_fail_percentage: 0` so any reboot or post-boot verification failure halts the remaining hosts in that wave.

Standalone runs of `playbooks/reboot.yml` refuse to proceed unless `-e maint_reboot=true` is passed. Inside `roles/reboot_and_verify/tasks/reboot.yml`, each host re-checks its live OS reboot-required state and passes through six ordered guards before rebooting:

1. Hypervisor reboot deduplication skips a guest reboot when its `maint_resolved_hypervisor` already rebooted earlier in the same run, the guest no longer reports `maint_reboot_required`, and `maint_allow_unneeded_reboot` is `false`. Post-boot verification still runs on that guest.
2. Reboot-needed gate fails if `maint_require_reboot_needed: true` (default) and the OS does not report a reboot requirement, unless `-e maint_allow_unneeded_reboot=true` is passed.
3. LXC container guard skips rebooting detected LXC hosts unless `-e maint_allow_lxc_reboot=true` is passed.
4. Blast-radius acknowledgement fails if `maint_require_dependency_ack: true` (default) and `maint_resolved_dependents` is non-empty, unless `-e maint_allow_dependency_disruption=true` is passed.
5. Gitea runner drain guard fails on hosts with `maint_gitea_runner_enabled: true` unless `maint_gitea_runner_drain_command` or `maint_drain_command` is set or `-e maint_gitea_runner_allow_undrained=true` is passed.
6. Control-node protection applies `maint_control_node_reboot_policy` (`defer`, `schedule`, or `fail`) for the control node and its hosting hypervisor ancestors.

Hosts that clear all guards execute `maint_drain_command` and `maint_gitea_runner_drain_command` if defined (both with `no_log: true`), run `ansible.builtin.reboot` with `maint_reboot_timeout` (default `900` seconds), run `verify.yml`, and then run `maint_gitea_runner_resume_command` and `maint_resume_command` only after verification succeeds.

> [!CAUTION]
> Passing `-e maint_allow_dependency_disruption=true` authorizes rebooting hypervisors and shared upstream gateways that have downstream dependents. Always review the `dependents` list from `make preflight` first.

## Post-maintenance verification

`playbooks/verify.yml` (and the post-reboot step of `reboot.yml`) runs read-only checks that work in `--check` mode:

- Records verified OS version, running kernel, and immutable deployment status (`update-engine` on Flatcar, `rpm-ostree status --json` on Fedora CoreOS, `transactional-update status` on MicroOS).
- Checks failed `systemd` units or crashed OpenRC services and fails the host when `maint_verify_fail_on_failed_units: true` (default).
- Scans `maint_verify_config_drift_paths` (default `['/etc']`) on Linux hosts for `*.dpkg-dist`, `*.dpkg-old`, `*.rpmnew`, `*.rpmsave`, `*.pacnew`, and `*.pacsave` files and prints any matches.
- Asserts every unit in `maint_verify_services` is active (`systemctl is-active` or `rc-service <name> status`).
- Checks Docker and Podman daemon health when those binaries are present, and asserts Gitea runner systemd and container health when `maint_gitea_runner_enabled: true`.
- Waits for downstream dependents to respond via `wait_for_connection` up to `maint_dependent_verify_timeout` (default `300` seconds) when `maint_verify_dependents_after_reboot: true`.

## Role references

For full variable tables and published facts, see [roles/preflight/README.md](/roles/preflight/README.md) and [roles/reboot_and_verify/README.md](/roles/reboot_and_verify/README.md).
