# Extra packages role

## TL;DR

> `roles/extra_packages` maintains opt-in non-OS package managers (`npm`, `pnpm`, `yarn`, `bun`, `uv`, `pipx`, `pip`, `cargo`, `go`, `gem`, `flatpak`, `snap`) and safe `argv`-only custom updaters. Everything stays disabled until `maint_extra_packages_enabled: true` is set, user-space tools run without root by default, and `pip` enforces PEP 668 virtual environments.

---

## Manager task layout

When `maint_extra_packages_enabled: true`, `tasks/main.yml` resolves the home directory of `maint_extra_pkg_user`, expands `maint_extra_pkg_path`, and includes only the manager task files that have configured packages or enabled toggles:

- `tasks/managers/node.yml` handles `npm`, `pnpm`, `yarn`, and `bun`.
- `tasks/managers/python.yml` handles `uv`, `pipx`, and `pip`.
- `tasks/managers/cargo.yml`, `go.yml`, and `gem.yml` handle Rust, Go, and Ruby user-space packages.
- `tasks/managers/flatpak.yml` and `snap.yml` handle system-wide Flatpak and Snap packages with `become: true`.
- `tasks/managers/custom.yml` validates and runs `maint_custom_updaters` using `argv` lists only and `no_log: true`.

For usage examples and ecosystem behavior details, see [extra-packages-and-homebrew.md](/docs/extra-packages-and-homebrew.md).

## Role variables

All defaults live in [roles/extra_packages/defaults/main.yml](/roles/extra_packages/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_extra_packages_enabled` | `false` | Master opt-in switch for the entire role. |
| `maint_extra_pkg_missing_manager_action` | `warn` | Behavior when a required manager binary or `check_bin` is missing (`warn` or `fail`). |
| `maint_extra_pkg_user` | `{{ ansible_user \| default(ansible_user_id) }}` | Default non-root account for user-space package managers. |
| `maint_extra_pkg_path` | 8 standard user and Homebrew paths | Colon-separated `PATH` (`~/.local/bin`, `~/.cargo/bin`, `~/go/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, `/home/linuxbrew/.linuxbrew/bin`, `/usr/bin`, `/bin`) expanded against `maint_extra_pkg_user`. |
| `maint_extra_exempt_packages` | `{}` | Per-manager map of packages skipped during bulk updates (`npm`, `uv`, `pipx`, `flatpak`, `snap`). |
| `maint_npm_packages` | `[]` | Global `npm` packages to install or update (string or `{name, version, user, become}`). |
| `maint_npm_update_all_global` | `false` | Updates all non-exempt outdated global `npm` packages. |
| `maint_pnpm_packages` | `[]` | Global `pnpm` packages to install or update. |
| `maint_yarn_packages` | `[]` | Global `yarn` packages to install or update. |
| `maint_bun_packages` | `[]` | Global `bun` packages to install or update. |
| `maint_uv_tools` | `[]` | `uv` tools to upgrade or pin (`name` or `{name, version, user, become}`). |
| `maint_uv_upgrade_all_tools` | `false` | Upgrades all non-exempt installed `uv` tools. |
| `maint_uv_self_update` | `false` | Runs `uv self update`. |
| `maint_pipx_packages` | `[]` | `pipx` packages to upgrade. |
| `maint_pipx_upgrade_all` | `false` | Runs `pipx upgrade-all` (or per-package upgrades when exemptions apply). |
| `maint_pip_packages` | `[]` | `pip` entries (`{name, venv, version, extra_args, user, become}`). Requires `venv` unless `maint_pip_allow_system_packages=true`. |
| `maint_pip_allow_system_packages` | `false` | Explicit opt-in to bypass the PEP 668 `venv` requirement for `maint_pip_packages`. |
| `maint_cargo_packages` | `[]` | Cargo crates updated via `cargo install-update` (when available and unpinned) or `cargo install`. |
| `maint_go_packages` | `[]` | Go modules installed or updated via `go install`. |
| `maint_gem_packages` | `[]` | Ruby gems updated via `gem update`. |
| `maint_flatpak_enabled` | `false` | Enables Flatpak maintenance. |
| `maint_flatpak_packages` | `[]` | Optional Flatpak app IDs to update. Empty updates all non-exempt pending apps. |
| `maint_snap_enabled` | `false` | Enables Snap maintenance. |
| `maint_snap_packages` | `[]` | Optional Snap names to refresh. Empty refreshes all non-exempt pending snaps. |
| `maint_custom_updaters` | `[]` | Safe `argv`-list updaters (`{name, argv, check_bin, check_argv, user, become}`). Rejects string `argv`. |
