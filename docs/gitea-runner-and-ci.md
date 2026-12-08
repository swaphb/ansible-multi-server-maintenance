# Gitea Actions runner maintenance and CI

## TL;DR

> Gitea Actions runner maintenance requires three explicit opt-in flags, rejects mutable container tags in favor of SHA-256 digests, enforces a drain command before restart, and never reads `/var/lib/gitea-runner/runner.env`. Repository CI runs inside a pinned Nix shell to validate YAML, Ansible lint, playbook syntax, security guards, static Gitleaks secret scanning, and automated SemVer releases on `main`.

---

## Gitea Actions runner maintenance

`roles/gitea_runner_maintenance` uses three nested opt-in toggles so a host can declare a runner without mutating it.

1. `maint_gitea_runner_enabled: true` declares that the host runs a Gitea Actions runner. Alone, it enables read-only service and container inspection during `playbooks/preflight.yml` and `playbooks/verify.yml`, and activates the reboot drain guard in `playbooks/reboot.yml`.
2. `maint_gitea_runner_maintenance: true` enables the `gitea_runner_maintenance` role during `playbooks/maintain.yml` and inspects the `maint_gitea_runner_service` systemd unit and `maint_gitea_runner_container` Docker container.
3. `maint_gitea_runner_update_image: true` pulls `maint_gitea_runner_image` and restarts `maint_gitea_runner_service`. Setting this flag fails immediately unless both `maint_gitea_runner_enabled` and `maint_gitea_runner_maintenance` are also `true`.

### Digest pinning, drain hooks, and secret protection

When `maint_gitea_runner_update_image: true`, the role enforces three invariants before running `docker pull` or restarting the unit:

- `maint_gitea_runner_image` must match `^[^@\s]+@sha256:[0-9a-fA-F]{64}$`. Mutable tags such as `:latest` are refused both at runtime and by CI guard tests.
- Either `maint_gitea_runner_drain_command` must be configured or `maint_gitea_runner_allow_undrained: true` must be set explicitly.
- After restarting `maint_gitea_runner_service`, the role polls `systemctl is-active` and `docker inspect --format {{.State.Status}}` up to 6 times at 5-second intervals and runs `maint_gitea_runner_resume_command` only after both checks pass.

> [!IMPORTANT]
> No task in `preflight`, `gitea_runner_maintenance`, or `reboot_and_verify` reads, prints, or inspects `/var/lib/gitea-runner/runner.env` or container environment variables. Both `maint_gitea_runner_drain_command` and `maint_gitea_runner_resume_command` execute with `no_log: true`.

For the full variable reference, see [roles/gitea_runner_maintenance/README.md](/roles/gitea_runner_maintenance/README.md).

## Secret hygiene and local hooks

Live inventories and host or group variables stay untracked by `.gitignore`:

- `inventory/hosts.yml`, `inventory/*.yml`, and `inventory/*.yaml` (only `*.example` templates are committed)
- `group_vars/*.yml`, `group_vars/*.yaml`, `host_vars/*.yml`, and `host_vars/*.yaml`
- `.vault_pass*` files

`.gitleaks.toml` extends the default Gitleaks ruleset with two repository-specific rules. The `yaml-unencrypted-secret` rule catches plaintext YAML values on keys matching `token`, `secret`, `password`, `passwd`, `api_key`, `webhook_url`, or `private_key`. The `unencrypted-private-key` rule catches PEM private key headers. Example files (`*.example`), `REPLACE_WITH_*` placeholders, Jinja expressions, and Ansible Vault blocks (`!vault` and `$ANSIBLE_VAULT;`) are allowlisted.

`.pre-commit-config.yaml` provides local `gitleaks` (staged changes) and `yamllint` hooks.

## Nix development shell

[flake.nix](/flake.nix) defines a reproducible development shell and `devshell-tools` check for three systems: `x86_64-linux`, `aarch64-linux`, and `aarch64-darwin`. The `x86_64-darwin` target is excluded intentionally and enforced by CI guards.

Entering `nix develop` provides:

- `ansible`
- `ansible-lint`
- `yamllint`
- `python3` with `pyyaml` and `jinja2`
- `gitleaks`
- `gnumake`

The flake also exposes `pkgs.nixfmt` as its formatter.

## Gitea CI workflows and scripts

Three workflows live under `.gitea/workflows/` and are paired with standard-library Python helper scripts under `scripts/`.

| Workflow | Triggers | What it runs |
| --- | --- | --- |
| `.gitea/workflows/validate.yml` | `push`, `pull_request` | Installs Nix in container-safe mode (`sandbox = false`, `filter-syscalls = false`, `build-users-group =`, downloading `/tmp/nix-install.sh` and verifying `test -s` without `curl \| sh`), compiles `scripts/*.py`, runs `python3 scripts/test-ci-guards.py`, and runs `nix develop --command python3 scripts/validate-repo.py --require-nix`. |
| `.gitea/workflows/gitleaks.yml` | `push`, `pull_request` | Downloads the pinned static Gitleaks `v8.24.2` Linux binary (`x64` or `arm64`) and scans full Git history via `gitleaks git --config .gitleaks.toml --redact --verbose .`. Never uses `docker run -v`. |
| `.gitea/workflows/release-on-main.yml` | `push` to `main` | Runs `python3 scripts/create-merged-release.py` against the Gitea REST API using `GITEA_TOKEN` or `GITHUB_TOKEN`. |

### Validation and guard scripts

- `scripts/validate-repo.py` parses every `.yml`, `.yaml`, `.yml.example`, and `.yaml.example` file with PyYAML, runs `yamllint`, checks syntax on `site.yml`, all four playbooks under `playbooks/`, and `tests/syntax.yml`, runs `ansible-lint`, runs `nix flake check --no-build --all-systems`, and executes `unittest` discovery under `tests/`. Pass `--require-nix` to require Nix and `--strict` to fail if optional linters are absent.
- `scripts/test-ci-guards.py` enforces ten static invariants: zero external Galaxy `requirements.yml` files and only `ansible.builtin.*` task FQCNs, static Gitleaks binary in `gitleaks.yml`, no `curl` or `wget` piped to shell in workflows, container-safe Nix settings in `validate.yml`, exact `flake.nix` system list, no `:latest` container tags in role defaults or example group vars, safe `false` or report/defer/fail defaults across every mutating variable, no tracked real inventories or secrets, no bare `brew upgrade` in `roles/homebrew_maintenance/tasks/`, and zero references to `runner.env` in `roles/gitea_runner_maintenance/tasks/`.

### Automated SemVer releases

`scripts/create-merged-release.py` inspects Git tags matching `vMAJOR.MINOR.PATCH` and commits since the latest tag. In default `--bump auto` mode, commits containing `BREAKING CHANGE:` or `type!:` trigger a `major` bump, `feat:` triggers a `minor` bump, and other commits trigger a `patch` bump. If a release for the computed tag already exists, the script exits `0` without recreating it.

Supported CLI flags include `--bump` (`auto`, `major`, `minor`, `patch`), `--tag`, `--target`, `--api-url`, `--repo`, and `--dry-run`.

```bash
python3 scripts/create-merged-release.py --dry-run
```
