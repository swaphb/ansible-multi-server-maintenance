# Container maintenance role

## TL;DR

> `roles/container_maintenance` detects Docker or Podman, checks daemon health and disk usage (`system df`), and optionally prunes only dangling images and build cache older than `maint_container_prune_until`. Volumes, running containers, and tagged images are never pruned.

---

## Execution flow

1. Validates `maint_container_runtime` (`auto`, `docker`, `podman`, or `none`).
2. When `maint_container_runtime` is not `none`, probes `docker` and `podman` on `PATH` (`auto` prefers `docker` when both exist) and skips quietly if neither is installed.
3. Runs `docker info --format {{.ServerVersion}}` or `podman info --format {{.Version.Version}}` to check runtime health. If unhealthy, prints a warning when pruning is disabled or fails the host when `maint_container_prune_enabled: true`.
4. Queries `<runtime> system df` and publishes disk usage facts.
5. When `maint_container_prune_enabled: true` outside `--check` mode, runs `<runtime> image prune -f --filter until=<maint_container_prune_until>` and, if supported by the runtime, `<runtime> builder prune -f --filter until=<maint_container_prune_until>`.

> [!NOTE]
> `playbooks/preflight.yml` runs this role read-only when `maint_container_check_enabled: true`, and `playbooks/maintain.yml` runs it when `maint_container_prune_enabled: true`.

## Role variables

All defaults live in [roles/container_maintenance/defaults/main.yml](/roles/container_maintenance/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_container_runtime` | `auto` | Runtime selection (`auto`, `docker`, `podman`, or `none`). |
| `maint_container_prune_enabled` | `false` | Opt-in toggle for dangling image and build-cache pruning. Never prunes volumes. |
| `maint_container_prune_until` | `"168h"` | Minimum age filter passed to `--filter until=...` for image and builder pruning. |

## Published facts

- `maint_detected_container_runtime` (`docker`, `podman`, or empty string)
- `maint_container_runtime_healthy` (`bool`)
- `maint_container_runtime_version` (`string`)
- `maint_container_disk_usage` (`string`, stdout of `<runtime> system df`)
