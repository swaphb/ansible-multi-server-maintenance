# OS maintenance role

## TL;DR

> `roles/os_maintenance` dispatches distro-specific patching or immutable update staging for nine operating system profiles, applies policy-driven stale service restarts, and runs opt-in package, journal, and kernel cleanup. It requires `maint_effective_distro` from `roles/preflight` and performs no changes unless explicitly opted in.

---

## Execution flow

1. Validates `maint_patch_mode`, `maint_service_restart_policy`, and `maint_effective_distro`.
2. Runs optional `maint_pre_patch_hook` with `no_log: true` when an OS update or staging action is active (outside `--check` mode).
3. Includes `tasks/snapshot_services.yml` on mutable Linux hosts when `maint_post_patch_service_guard` is `true` to record which watched and verified services are active before patching.
4. Includes `tasks/distros/<maint_effective_distro>.yml` when updates or immutable staging are enabled and `maint_patch_mode` is not `check_only`.
5. Always runs `tasks/verify_services_post_patch.yml` outside `--check` mode (even when the distro patching step fails) to detect previously active services left stopped by package scripts, failing loudly or starting them back up in dependency order when `maint_recover_stopped_services` is `true` while preserving any original upgrade failure.
6. Includes `tasks/service_restarts.yml` on mutable Linux hosts outside raw mode.
7. Includes `tasks/cleanup.yml` outside raw mode when at least one cleanup toggle is `true`.
8. Runs optional `maint_post_patch_hook` with `no_log: true` when an OS action was active.

For per-distro patching semantics, exemption behavior, and stale-service policies, see [distros-and-patching.md](/docs/distros-and-patching.md).

## Role variables

All defaults live in [roles/os_maintenance/defaults/main.yml](/roles/os_maintenance/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_apply_updates` | `false` | Enables OS patching on mutable distros or update staging on immutable distros. |
| `maint_stage_update` | `false` | Enables update staging on immutable distros (`flatcar`, `fedora_coreos`, `microos`) without rebooting. |
| `maint_patch_mode` | `security` | Patching scope (`check_only`, `security`, `all`). |
| `maint_raw_mode` | `false` | Runs Flatcar staging via `ansible.builtin.raw` and skips service restarts and cleanup. |
| `maint_reboot` | `false` | When both `maint_reboot` and `maint_reboot_required` are `true`, skips redundant stale service restarts. |
| `maint_os_exempt_packages` | `[]` | Fallback list of exempt OS package patterns if `maint_effective_os_exempt_packages` is not already set. |
| `maint_apt_dist_upgrade` | `false` | Uses `apt` `upgrade: dist` instead of `upgrade: safe` when `maint_patch_mode` is `all`. |
| `maint_apt_manage_holds` | `true` | Places `dpkg` holds on upgradable exempt Debian packages. When `false`, fails if exempt packages are unheld. |
| `maint_apt_lock_timeout` | `300` | Seconds to wait for the APT lock. |
| `maint_dnf_retries` | `3` | Retry count for `dnf` patching tasks on RedHat-family hosts. |
| `maint_dnf_delay` | `10` | Delay in seconds between `dnf` retries. |
| `maint_dnf_rpm_verify` | `false` | Runs read-only `rpm --verify --all --nomtime` after RedHat patching. |
| `maint_suse_allow_dup` | `false` | Permits `zypper dup` on SUSE and unlocks `maint_patch_mode: all` on openSUSE Tumbleweed. |
| `maint_suse_manage_locks` | `true` | Adds `zypper addlock` entries for exempt SUSE packages. When `false`, fails if exempt packages are unlocked. |
| `maint_arch_allow_full_upgrade` | `false` | Required explicit opt-in to run `pacman -Syu --noconfirm` on Arch Linux. |
| `maint_alpine_allow_full_upgrade` | `false` | Allows `maint_patch_mode: security` to run APK upgrades on Alpine Linux. |
| `maint_macos_stage_updates` | `false` | Downloads macOS updates via `softwareupdate --download --all` without rebooting when `maint_patch_mode` is `all`. |
| `maint_pre_patch_hook` | `""` | Optional operator command (`argv` list or command string) run with `no_log: true` before patching. |
| `maint_post_patch_hook` | `""` | Optional operator command (`argv` list or command string) run with `no_log: true` after patching. |
| `maint_post_patch_service_guard` | `true` | Snapshots active watched and `maint_verify_services` units before OS patching and checks them afterward on mutable Linux hosts. |
| `maint_recover_stopped_services` | `false` | Starts previously active services left stopped by OS package scripts in dependency order and verifies they return active. When `false`, the host fails loudly instead. |
| `maint_post_patch_watched_services` | `containerd.service`, `docker.socket`, `docker.service`, `podman.socket`, `podman.service` | Ordered default unit list checked alongside `maint_verify_services` by the pre-patch and post-patch service guard. On Alpine (OpenRC), `.socket` entries are dropped and `.service` suffixes are stripped. |
| `maint_service_restart_policy` | `report` | Stale service restart mode (`report`, `allowlist`, `safe_only`). |
| `maint_service_restart_allow` | `[]` | Services permitted to restart when `maint_service_restart_policy` is `allowlist`. |
| `maint_service_restart_exclude` | 14 core globs | Protected unit globs (`dbus*`, `systemd-*`, `networking*`, `NetworkManager*`, `sshd*`, `ssh*`, `docker*`, `containerd*`, `podman*`, `postgresql*`, `mariadb*`, `mysql*`, `gitea-runner*`, `tailscaled*`) excluded under `safe_only`. |
| `maint_cleanup_pkg_autoremove` | `false` | Runs `apt autoremove` on Debian or `dnf autoremove` on RedHat. |
| `maint_cleanup_pkg_cache` | `false` | Cleans obsolete package caches across `debian`, `redhat`, `suse`, `arch`, and `alpine`. |
| `maint_journal_vacuum_enabled` | `false` | Vacuums `systemd` journal logs by size and age on systemd Linux hosts. |
| `maint_journal_max_size` | `"500M"` | Size ceiling passed to `journalctl --vacuum-size`. |
| `maint_journal_max_age` | `"30d"` | Age ceiling passed to `journalctl --vacuum-time`. |
| `maint_cleanup_old_kernels` | `false` | Prunes old kernels on non-LXC, non-immutable `redhat`, `debian`, and `suse` hosts. |
| `maint_keep_kernels` | `2` | Number of kernels retained by `dnf remove --oldinstallonly` on RedHat-family hosts. |
