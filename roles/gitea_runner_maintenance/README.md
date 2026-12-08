# Gitea runner maintenance role

## TL;DR

> `roles/gitea_runner_maintenance` inspects a managed Gitea Actions runner service and container, and optionally performs a drained, digest-pinned container image update followed by active service and container verification. It refuses mutable tags such as `:latest`, requires a drain command or explicit undrained acknowledgement, and never reads `/var/lib/gitea-runner/runner.env`.

---

## Execution flow

1. Fails immediately if `maint_gitea_runner_update_image: true` without both `maint_gitea_runner_enabled: true` and `maint_gitea_runner_maintenance: true`.
2. When both `maint_gitea_runner_enabled` and `maint_gitea_runner_maintenance` are `true`, inspects `systemctl is-active <maint_gitea_runner_service>` and `docker inspect --format "{{.Config.Image}} {{.State.Status}}" <maint_gitea_runner_container>`.
3. When `maint_gitea_runner_update_image: true`, asserts that `maint_gitea_runner_image` matches `^[^@\s]+@sha256:[0-9a-fA-F]{64}$` and that either `maint_gitea_runner_drain_command` is set or `maint_gitea_runner_allow_undrained: true`.
4. Outside `--check` mode, executes the drain hook (`no_log: true`), runs `docker pull <maint_gitea_runner_image>`, restarts `maint_gitea_runner_service`, retries `systemctl is-active` and `docker inspect` up to 6 times at 5-second intervals, and runs the resume hook (`no_log: true`) only after both checks pass.

For the full runner and CI workflow guide, see [gitea-runner-and-ci.md](/docs/gitea-runner-and-ci.md).

## Role variables

All defaults live in [roles/gitea_runner_maintenance/defaults/main.yml](/roles/gitea_runner_maintenance/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_gitea_runner_enabled` | `false` | Declares that the host runs a Gitea Actions runner. Alone performs no mutation. |
| `maint_gitea_runner_maintenance` | `false` | Enables runner inspection and maintenance tasks inside this role. |
| `maint_gitea_runner_image` | `""` | Digest-pinned image reference (`name@sha256:<64 hex>`). Required when updating. |
| `maint_gitea_runner_update_image` | `false` | Pulls `maint_gitea_runner_image` and restarts `maint_gitea_runner_service`. |
| `maint_gitea_runner_service` | `gitea-runner` | Managed systemd unit name for the runner. |
| `maint_gitea_runner_container` | `gitea-runner` | Docker container name for the runner. |
| `maint_gitea_runner_drain_command` | `""` | Operator drain hook (`argv` list or command string) run with `no_log: true` before restart. |
| `maint_gitea_runner_resume_command` | `""` | Operator resume hook (`argv` list or command string) run with `no_log: true` after verification passes. |
| `maint_gitea_runner_allow_undrained` | `false` | Explicit acknowledgement required to restart without `maint_gitea_runner_drain_command`. |

## Published facts

- `maint_gitea_runner_service_state` (`string`)
- `maint_gitea_runner_container_image` (`string`)
- `maint_gitea_runner_container_state` (`string`)
