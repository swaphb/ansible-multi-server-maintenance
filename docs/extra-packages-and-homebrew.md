# Extra package managers and Homebrew

## TL;DR

> Non-OS language package managers and Homebrew stay disabled by default and run as non-root user-space accounts wherever applicable. The `extra_packages` role enforces PEP 668 virtual environments for `pip` and `argv`-only execution for custom updaters, while `homebrew_maintenance` separates self-update, formula upgrades, cask upgrades, cleanup, and autoremove into independent toggles.

---

## Extra package managers

`roles/extra_packages` runs only when `maint_extra_packages_enabled: true`. It resolves the home directory of `maint_extra_pkg_user` (defaulting to `ansible_user`) and builds an expanded `PATH` covering `~/.local/bin`, `~/.cargo/bin`, `~/go/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, `/home/linuxbrew/.linuxbrew/bin`, `/usr/bin`, and `/bin`.

### Supported ecosystems

Each ecosystem activates only when its package list is non-empty or its dedicated opt-in toggle is enabled.

| Manager | Config variables | Behavior |
| --- | --- | --- |
| `npm` | `maint_npm_packages`, `maint_npm_update_all_global` | Installs or updates listed packages globally via `npm install -g`. When `maint_npm_update_all_global=true`, updates outdated global packages while skipping `maint_extra_exempt_packages.npm`. |
| `pnpm`, `yarn`, `bun` | `maint_pnpm_packages`, `maint_yarn_packages`, `maint_bun_packages` | Installs or updates listed global packages via `pnpm add -g`, `yarn global add`, or `bun add -g`. |
| `uv` | `maint_uv_tools`, `maint_uv_upgrade_all_tools`, `maint_uv_self_update` | Runs `uv self update` when opted in, upgrades listed tools via `uv tool upgrade` (or `uv tool install --force name==version` when pinned), and upgrades all non-exempt tools when `maint_uv_upgrade_all_tools=true`. |
| `pipx` | `maint_pipx_packages`, `maint_pipx_upgrade_all` | Upgrades listed tools via `pipx upgrade` and runs `pipx upgrade-all` or per-package upgrades respecting `maint_extra_exempt_packages.pipx`. |
| `pip` | `maint_pip_packages`, `maint_pip_allow_system_packages` | Enforces PEP 668 by requiring each entry to define a `venv` path unless `maint_pip_allow_system_packages=true`. Uses `ansible.builtin.pip`. |
| `cargo` | `maint_cargo_packages` | Uses `cargo install-update <pkg>` when `cargo-install-update` is present and unpinned, otherwise runs `cargo install`. |
| `go` | `maint_go_packages` | Runs `go install <module>@<version>` or `@latest` when no version is given. |
| `gem` | `maint_gem_packages` | Runs `gem update <name>` with optional `--version`. |
| `flatpak` | `maint_flatpak_enabled`, `maint_flatpak_packages` | Runs as root (`become: true`) via `flatpak update -y`, respecting `maint_extra_exempt_packages.flatpak`. |
| `snap` | `maint_snap_enabled`, `maint_snap_packages` | Runs as root (`become: true`) via `snap refresh`, respecting `maint_extra_exempt_packages.snap`. |
| Custom | `maint_custom_updaters` | Runs operator-defined `argv` lists with `no_log: true` and optional `check_bin` and `check_argv` fields. |

Package list items for `npm`, `pnpm`, `yarn`, `bun`, `uv`, `pipx`, `cargo`, `go`, and `gem` accept either a plain string or a mapping with `name`, optional `version`, optional `user`, and optional `become`.

### Missing binaries, exemptions, and custom updaters

When a configured package manager binary is absent from the expanded `PATH`, `maint_extra_pkg_missing_manager_action` controls the outcome. The default `warn` prints a warning and skips that manager. Setting it to `fail` aborts the host.

Exemptions for bulk upgrades live in `maint_extra_exempt_packages` keyed by manager name (`npm`, `uv`, `pipx`, `flatpak`, `snap`). Preflight also inspects outdated global `npm` packages and `pip` virtual environments so they participate in the risky-update gate described in [distros-and-patching.md](/docs/distros-and-patching.md).

> [!WARNING]
> Entries in `maint_custom_updaters` must provide `argv` as a YAML list, never a shell string. Both `argv` and optional `check_argv` run with `no_log: true` so private tokens or flags are not printed in Ansible output.

```yaml
maint_extra_packages_enabled: true
maint_extra_exempt_packages:
  npm:
    - "pm2"
  uv:
    - "ruff"
maint_pip_packages:
  - name: "httpie"
    venv: "/opt/venvs/tools"
maint_custom_updaters:
  - name: "Update GitHub CLI extensions"
    check_bin: gh
    argv: ["gh", "extension", "upgrade", "--all"]
    check_argv: ["gh", "extension", "list"]
```

## Homebrew and Linuxbrew

`roles/homebrew_maintenance` manages Homebrew on macOS and Linuxbrew on Linux. Enabling `maint_homebrew_enabled: true` by itself performs only read-only outdated inspection (`brew outdated --json=v2`). Every mutating step has its own toggle that defaults to `false`.

### Binary detection and non-root execution

When `maint_homebrew_bin` is empty, the role checks four standard paths in order:

1. `/opt/homebrew/bin/brew`
2. `/usr/local/bin/brew`
3. `/home/linuxbrew/.linuxbrew/bin/brew`
4. `<user_home>/.linuxbrew/bin/brew`

If no executable `brew` binary exists, the role skips quietly unless `maint_homebrew_fail_if_missing: true`. When found, the role selects `maint_homebrew_user` if set, otherwise the non-root file owner of the `brew` binary, otherwise `ansible_user`. If the resolved user is empty or `root`, the role fails before running `brew` because Homebrew refuses root execution.

### Independent action toggles and safety rules

All `brew` commands except `brew update` set `HOMEBREW_NO_AUTO_UPDATE=1` and `HOMEBREW_NO_ENV_HINTS=1` so read-only checks and upgrades never trigger silent self-updates.

- `maint_homebrew_update_self` runs `brew update`.
- `maint_homebrew_upgrade_formulae` upgrades allowed outdated, unpinned formulae via `brew upgrade --formula <list>`.
- `maint_homebrew_upgrade_casks` upgrades allowed outdated casks on macOS (`Darwin`) only via `brew upgrade --cask <list>`. Non-macOS hosts log a skip message.
- `maint_homebrew_cask_greedy` appends `--greedy` to `brew outdated --json=v2` and `brew upgrade --cask` on macOS.
- `maint_homebrew_cleanup` runs `brew cleanup --prune=<maint_homebrew_prune_days>` (default `14`).
- `maint_homebrew_autoremove` runs `brew autoremove`.
- `maint_homebrew_doctor_check` runs `brew doctor` read-only and prints a warning on non-zero exit without failing the play.

> [!IMPORTANT]
> The role never invokes bare `brew upgrade`. It always passes `--formula` or `--cask` with an explicit filtered package list. Pinned formulae, `maint_homebrew_exempt_formulae`, `maint_homebrew_exempt_casks`, and packages skipped by the risky-update gate are excluded automatically.

Optional allowlists `maint_homebrew_formulae` and `maint_homebrew_casks` restrict upgrades to specific packages when non-empty. Leaving them empty upgrades all outdated non-exempt packages when the corresponding upgrade toggle is enabled.

During `playbooks/preflight.yml`, `maint_homebrew_inspect_only: true` overrides all mutating toggles so preflight remains strictly read-only.

## Role references

For full variable tables and defaults, see [roles/extra_packages/README.md](/roles/extra_packages/README.md) and [roles/homebrew_maintenance/README.md](/roles/homebrew_maintenance/README.md).
