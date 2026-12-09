# Distro profiles and patching

## TL;DR

> Nine operating system profiles share one safe-by-default workflow where OS patching, immutable image staging, stale service restarts, and disk cleanup all stay disabled until opted in. Preflight verifies OS identity before any package manager runs and evaluates pending candidates against package exemptions and risky-update guardrails.

---

## Supported distro profiles

Every host resolves to an effective profile in `maint_effective_distro` during [roles/preflight/README.md](/roles/preflight/README.md). Mutable Linux profiles patch only when `maint_apply_updates=true` and `maint_patch_mode` is not `check_only`. Immutable Linux profiles stage the next deployment without rebooting when either `maint_stage_update=true` or `maint_apply_updates=true`.

| Profile | Detected OS examples | Security mode (`maint_patch_mode: security`) | All mode (`maint_patch_mode: all`) | Exemption mechanism | Reboot-required signal |
| --- | --- | --- | --- | --- | --- |
| `debian` | Debian, Ubuntu, Raspbian, Armbian, Kali, Pop!_OS | Upgrades upgradable packages whose origin contains `-security` or `debian-security` with `force-confdef,force-confold` and `NEEDRESTART_MODE=l`. | Runs `apt` `upgrade: safe`, or `upgrade: dist` when `maint_apt_dist_upgrade=true`. | Places `dpkg` holds when `maint_apt_manage_holds=true`, or refuses upgrade if an exempt package is unheld. | `/var/run/reboot-required` or `needrestart -b` `NEEDRESTART-KSTA: 3` on non-LXC hosts. |
| `redhat` | RHEL, Rocky, AlmaLinux, CentOS, Fedora, Amazon Linux, Oracle Linux | Runs `dnf` with `name: "*"`, `state: latest`, and `security: true`. | Runs `dnf` with `name: "*"` and `state: latest`. | Passes `maint_effective_os_exempt_packages` directly to `dnf` `exclude`. | `needs-restarting -r` exits `1`. |
| `suse` | openSUSE Leap, Tumbleweed, SLES | Runs `zypper --non-interactive patch --category security`. | Runs `zypper update`, or `zypper dup` when `maint_suse_allow_dup=true`. Tumbleweed refuses `all` without `maint_suse_allow_dup=true`. | Adds `zypper addlock` entries when `maint_suse_manage_locks=true`, or fails if exempt packages are unlocked. | `zypper needs-rebooting` exits `102`. |
| `arch` | Arch Linux, EndeavourOS, Manjaro | Refused unless `maint_arch_allow_full_upgrade=true` because Arch does not support partial upgrades. | Runs `pacman -Syu --noconfirm` only when `maint_arch_allow_full_upgrade=true`. | Passes comma-separated patterns to `pacman --ignore`. | Missing `/usr/lib/modules/<kernel>` on non-LXC hosts. |
| `alpine` | Alpine Linux | Refused unless `maint_alpine_allow_full_upgrade=true` because APK lacks native security-only filtering. | Runs `apk upgrade --available`, or `apk add --upgrade` with non-exempt packages. | Filters exempt patterns out of `apk version -l "<"` and upgrades only remaining packages. | Missing `/lib/modules/<kernel>` on non-LXC hosts. |
| `flatcar` | Flatcar Container Linux | Stages next image with `update_engine_client -check_for_update` without rebooting. | Same staging command as `security`. | Not applicable to image-based updates. | `update_engine_client -status` contains `UPDATE_STATUS_UPDATED_NEED_REBOOT`. |
| `fedora_coreos` | Fedora CoreOS, Silverblue, Kinoite, IoT, Sericea, Onyx, or `/run/ostree-booted` | Stages next deployment with `rpm-ostree upgrade` without rebooting. | Same staging command as `security`. | Not applicable to image-based updates. | `rpm-ostree status --json` has more than one deployment and deployment `0` is not booted. |
| `microos` | openSUSE MicroOS, SLE Micro | Stages snapshot with `transactional-update --non-interactive patch` without rebooting. | Stages snapshot with `transactional-update --non-interactive up` without rebooting. | Not applicable to transactional snapshot commands. | `transactional-update status` output contains `reboot` or `pending`. |
| `macos` | macOS (`Darwin`) | Runs `softwareupdate --list` read-only. | Runs `softwareupdate --download --all` without rebooting only when `maint_macos_stage_updates=true`. | Primary package patching runs through [extra-packages-and-homebrew.md](/docs/extra-packages-and-homebrew.md). | `softwareupdate --list` reports `Restart: Recommended`. |

> [!NOTE]
> RedHat hosts also support optional read-only package integrity checks through `maint_dnf_rpm_verify=true`, which runs `rpm --verify --all --nomtime` after patching.

## OS identity guard, LXC detection, and raw mode

Preflight reads `/etc/os-release` on Linux and `sw_vers` on macOS, checks `/run/ostree-booted` to identify ostree variants, and verifies that the detected distro matches `maint_distro_profile` whenever `maint_distro_profile` is not `auto`. A misclassified host fails immediately before any package manager runs.

LXC containers are detected automatically from `ansible_facts.virtualization_type == 'lxc'` when `maint_is_lxc` is `auto`, or overridden by setting `maint_is_lxc` to `true` or `false`. Because LXC containers share the host kernel, LXC hosts skip `/boot` disk checks, skip kernel-mismatch reboot flags in `needrestart`, Arch, and Alpine, skip old kernel pruning, and require explicit opt-in to reboot as documented in [dependencies-reboots-and-self-awareness.md](/docs/dependencies-reboots-and-self-awareness.md).

Minimal Flatcar or Alpine hosts without Python can set `maint_raw_mode: true`. Raw mode uses `ansible.builtin.raw` to read `/etc/os-release`, `uname -r`, `df -P /`, and Flatcar `update_engine_client -status` or `-check_for_update`. Raw mode skips standard Python modules, stale service restarts, and system cleanup.

## Package exemptions and risky-update guardrails

Two complementary controls prevent unintended package upgrades across OS packages, Homebrew, and inspectable extra package managers (`npm` global packages and `pip` virtual environments).

Permanent exemptions belong in `maint_os_exempt_packages` for OS packages, `maint_homebrew_exempt_formulae` and `maint_homebrew_exempt_casks` for Homebrew, and `maint_extra_exempt_packages` for non-OS managers. Glob wildcards such as `*` and `?` are supported in OS exemptions and risky rules.

Risky-update rules live in `maint_risky_packages`. Each rule is either a package glob string or a mapping with `name`, optional `scope` (`os` by default, `homebrew`, a manager name like `npm` or `pip`, or `all`), optional `max_version`, optional `block_major_upgrade` boolean, and optional `reason`. Epochs like `1:` are stripped before version comparison. Already-exempt packages are ignored by risky-update matching.

```mermaid
flowchart TD
    A["Pending package candidates (OS, Homebrew, npm, pip)"] --> B{"Matches scope exemption list?"}
    B -->|Yes| C["Exempt from risky check and upgrade"]
    B -->|No| D{"Matches maint_risky_packages rule?"}
    D -->|No| E["Proceed with normal upgrade"]
    D -->|Yes| F{"Is maint_enforce_risky_gate true?"}
    F -->|No| G["Report flagged packages in preflight only"]
    F -->|Yes| H{"Is maint_allow_risky_updates true?"}
    H -->|Yes| I["Warn and proceed with upgrade"]
    H -->|No| J{"Check maint_risky_update_action"}
    J -->|fail| K["Fail host before mutating packages"]
    J -->|skip| L["Append package to maint_effective_*_exempt_* for this run"]
    J -->|warn| I
```

`playbooks/preflight.yml` sets `maint_enforce_risky_gate: false` so operators see every flagged upgrade without aborting inspection. `playbooks/maintain.yml` sets `maint_enforce_risky_gate: true` before any mutating role executes. By default `maint_risky_update_action` is `fail`.

```yaml
maint_os_exempt_packages:
  - "postgresql*"

maint_risky_packages:
  - name: "docker-ce"
    scope: os
    reason: "Engine upgrades restart running containers"
  - name: "nodejs"
    scope: all
    block_major_upgrade: true
    reason: "Applications are validated on the current Node LTS major"
```

## Disk capacity guards and pre-patch or post-patch hooks

Preflight inspects disk usage via `df -P` on `/` and `/var`, plus `/boot` on non-LXC, non-immutable Linux hosts. Usage at or above `maint_disk_warn_pct` (default `80`) prints a warning. Usage at or above `maint_disk_fail_pct` (default `90`) fails the host before updates or staging run when `maint_apply_updates=true` or `maint_stage_update=true`.

Operators can define `maint_pre_patch_hook` and `maint_post_patch_hook` as an `argv` list or command string. In `playbooks/maintain.yml`, the wave wrapper executes these hooks with `no_log: true` around the full maintenance sequence on each host, and skips them in `--check` mode. When `roles/os_maintenance` is invoked standalone, the role runs those hooks around the distro patching step when an OS action is active.

## Pre-patch and post-patch active-service guard

Package maintainer scripts on mutable Linux hosts can stop a daemon during an upgrade and leave it inactive. For example, Debian upgrades to `containerd` or `docker.io` can stop `containerd.service`, `docker.socket`, and `docker.service` without restarting them.

When `maint_post_patch_service_guard` is `true` (default), `roles/os_maintenance` probes every unit in `maint_post_patch_watched_services` (`containerd.service`, `docker.socket`, `docker.service`, `podman.socket`, `podman.service`) plus `maint_verify_services` before patching and records which units are active. On Alpine Linux (OpenRC), the watch list automatically drops systemd `.socket` units, strips trailing `.service` suffixes, and deduplicates names in order before calling `rc-service`.

Outside `--check` mode, the post-patch check runs in an `always` block even if the OS upgrade step fails, so a broken package script cannot leave watched daemons down without detection or recovery.

- When `maint_recover_stopped_services` is `false` (default), any previously active unit that is no longer active fails the host with the list of stopped units (alongside the original upgrade error if patching failed).
- When `maint_recover_stopped_services` is `true`, the role starts each stopped unit in watch-list order and retries health verification until every recovered unit reports active. If the OS upgrade step failed, the role re-raises the original upgrade error after recovery finishes and skips later maintenance tasks.

Units that were inactive or absent before patching are never started.

## Stale service restarts

After patching mutable Linux hosts, `os_maintenance` evaluates `maint_stale_services`, collected from `needrestart -b` on Debian, `needs-restarting -s` on RedHat, and `zypper ps -s` on SUSE.

- `maint_service_restart_policy: report` (default) prints stale services and restarts nothing.
- `maint_service_restart_policy: allowlist` restarts only services matching `maint_service_restart_allow`.
- `maint_service_restart_policy: safe_only` restarts stale services that do not match any glob in `maint_service_restart_exclude`.

The default exclusion list protects core infrastructure units including `dbus*`, `systemd-*`, `networking*`, `NetworkManager*`, `sshd*`, `ssh*`, `docker*`, `containerd*`, `podman*`, `postgresql*`, `mariadb*`, `mysql*`, `gitea-runner*`, and `tailscaled*`. Restarted units are verified immediately with `systemctl is-active` or `rc-service <name> status`. If both `maint_reboot=true` and `maint_reboot_required=true`, stale service restarts are skipped because the upcoming reboot will restart every process cleanly.

## System cleanup

All cleanup operations default to `false` and are skipped in raw mode.

- `maint_cleanup_pkg_autoremove` removes unused packages on `debian` (`apt autoremove`) and `redhat` (`dnf autoremove`).
- `maint_cleanup_pkg_cache` cleans package caches across `debian`, `redhat`, `suse`, `arch`, and `alpine`.
- `maint_journal_vacuum_enabled` runs `journalctl --vacuum-size` using `maint_journal_max_size` (default `500M`) and `journalctl --vacuum-time` using `maint_journal_max_age` (default `30d`) on systemd Linux hosts.
- `maint_cleanup_old_kernels` prunes old kernels on non-LXC, non-immutable hosts for `redhat` (retaining `maint_keep_kernels`, default `2`), `debian` (`apt autoremove --purge`), and `suse` (`zypper purge-kernels`).

Safe container image and build-cache pruning is handled separately by [roles/container_maintenance/README.md](/roles/container_maintenance/README.md).

## Role references

For complete variable tables and published facts, see [roles/preflight/README.md](/roles/preflight/README.md) and [roles/os_maintenance/README.md](/roles/os_maintenance/README.md).
