# Homebrew maintenance role

## TL;DR

> `roles/homebrew_maintenance` inspects and maintains Homebrew on macOS and Linuxbrew on Linux under a verified non-root user. Setting `maint_homebrew_enabled: true` alone runs read-only outdated checks (`brew outdated --json=v2`); every mutating action has its own toggle defaulting to `false`, and bare `brew upgrade` is never called.

---

## Execution flow

1. Probes `maint_homebrew_bin` or standard Homebrew paths (`/opt/homebrew/bin/brew`, `/usr/local/bin/brew`, `/home/linuxbrew/.linuxbrew/bin/brew`, and `<user_home>/.linuxbrew/bin/brew`).
2. Skips gracefully if `brew` is absent unless `maint_homebrew_fail_if_missing: true`.
3. Resolves a non-root user from `maint_homebrew_user`, the `brew` binary owner, or `ansible_user`, and fails if the resolved user is `root`.
4. Runs `brew update` only when `maint_homebrew_update_self: true`, `maint_homebrew_inspect_only` is `false`, and `--check` is inactive.
5. Queries `brew outdated --json=v2` with `HOMEBREW_NO_AUTO_UPDATE=1`, excludes pinned formulae, exemptions, and risky-skipped packages, and optionally filters by allowlists.
6. Runs opted-in `brew upgrade --formula <list>`, macOS-only `brew upgrade --cask <list>`, `brew cleanup --prune=<days>`, `brew autoremove`, and optional read-only `brew doctor`.

For detailed design rules and examples, see [extra-packages-and-homebrew.md](/docs/extra-packages-and-homebrew.md).

## Role variables

All defaults live in [roles/homebrew_maintenance/defaults/main.yml](/roles/homebrew_maintenance/defaults/main.yml).

| Variable | Default | Purpose |
| --- | --- | --- |
| `maint_homebrew_enabled` | `false` | Master opt-in switch. Alone performs read-only inspection only. |
| `maint_homebrew_update_self` | `false` | Runs `brew update` to refresh Homebrew and taps. |
| `maint_homebrew_upgrade_formulae` | `false` | Upgrades allowed outdated, unpinned formulae via `brew upgrade --formula`. |
| `maint_homebrew_upgrade_casks` | `false` | Upgrades allowed outdated casks on macOS (`Darwin`) via `brew upgrade --cask`. |
| `maint_homebrew_cleanup` | `false` | Runs `brew cleanup --prune=<maint_homebrew_prune_days>`. |
| `maint_homebrew_autoremove` | `false` | Runs `brew autoremove` to remove unused formula dependencies. |
| `maint_homebrew_prune_days` | `14` | Cache retention window in days passed to `brew cleanup --prune`. |
| `maint_homebrew_doctor_check` | `false` | Runs read-only `brew doctor` and prints a warning on non-zero exit. |
| `maint_homebrew_fail_if_missing` | `false` | Fails instead of skipping when no `brew` binary is detected. |
| `maint_homebrew_bin` | `""` | Explicit path to the `brew` binary. Auto-detected when empty. |
| `maint_homebrew_user` | `""` | Explicit non-root user for running `brew`. Auto-detected from binary owner when empty. |
| `maint_homebrew_formulae` | `[]` | Optional formula allowlist. Empty targets all outdated unpinned non-exempt formulae. |
| `maint_homebrew_casks` | `[]` | Optional cask allowlist. Empty targets all outdated non-exempt casks on macOS. |
| `maint_homebrew_exempt_formulae` | `[]` | Formulae excluded from upgrades. |
| `maint_homebrew_exempt_casks` | `[]` | Casks excluded from upgrades. |
| `maint_homebrew_cask_greedy` | `false` | Appends `--greedy` to `brew outdated --json=v2` and `brew upgrade --cask` on macOS. |
| `maint_homebrew_inspect_only` | `false` | Forces read-only inspection even if mutating toggles are enabled (`true` in `playbooks/preflight.yml`). |

## Published facts

- `maint_homebrew_available` (`bool`)
- `maint_effective_homebrew_user` (`string`, set when `brew` is available)
- `maint_homebrew_outdated_formulae` (`list`)
- `maint_homebrew_outdated_casks` (`list`)
