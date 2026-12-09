#!/usr/bin/env python3
"""Enforce repository, security, and Gitea CI guardrails (stdlib only)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# FQCN task key pattern: e.g. "  community.general.homebrew:" or "- ansible.posix.sysctl:"
FQCN_KEY_RE = re.compile(
    r"^(?P<indent>\s*)(?:-\s+)?(?P<fqcn>[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_.]*)\s*:"
)

CURL_PIPE_SH_RE = re.compile(
    r"\b(?:curl|wget)\b[^\n]*\|\s*(?:env\s+)?(?:sudo\s+)?(?:/(?:usr/)?bin/)?(?:ba|da|z|k)?sh\b"
)

DOCKER_RUN_VOL_RE = re.compile(r"\bdocker\s+run\b[^\n]*(?:\s-v\b|\s--volume\b)")

MUTABLE_LATEST_TAG_RE = re.compile(r"[^\s:\"']+:latest\b")

REQUIRED_FALSE_DEFAULTS = {
    "maint_apply_updates",
    "maint_stage_update",
    "maint_reboot",
    "maint_allow_unneeded_reboot",
    "maint_allow_lxc_reboot",
    "maint_allow_risky_updates",
    "maint_allow_dependency_disruption",
    "maint_extra_packages_enabled",
    "maint_homebrew_enabled",
    "maint_homebrew_update_self",
    "maint_homebrew_upgrade_formulae",
    "maint_homebrew_upgrade_casks",
    "maint_homebrew_cleanup",
    "maint_homebrew_autoremove",
    "maint_container_prune_enabled",
    "maint_gitea_runner_enabled",
    "maint_gitea_runner_maintenance",
    "maint_gitea_runner_update_image",
    "maint_gitea_runner_allow_undrained",
    "maint_cleanup_pkg_autoremove",
    "maint_cleanup_pkg_cache",
    "maint_cleanup_old_kernels",
    "maint_journal_vacuum_enabled",
    "maint_discover_hypervisor_guests",
    "maint_arch_allow_full_upgrade",
    "maint_alpine_allow_full_upgrade",
    "maint_pip_allow_system_packages",
    "maint_npm_update_all_global",
    "maint_uv_upgrade_all_tools",
    "maint_uv_self_update",
    "maint_pipx_upgrade_all",
    "maint_flatpak_enabled",
    "maint_snap_enabled",
    "maint_apt_dist_upgrade",
    "maint_suse_allow_dup",
    "maint_macos_softwareupdate_install",
    "maint_macos_stage_updates",
    "maint_recover_stopped_services",
}

REQUIRED_POLICY_DEFAULTS = {
    "maint_service_restart_policy": "report",
    "maint_control_node_reboot_policy": "defer",
    "maint_risky_update_action": "fail",
}


def strip_comment(line: str) -> str:
    """Return the portion of a YAML/shell line before an unquoted # comment."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx]
    return line


def iter_non_block_scalar_lines(text: str) -> list[tuple[int, str]]:
    """Return (lineno, line) excluding YAML multiline block scalar bodies."""
    result: list[tuple[int, str]] = []
    in_block_scalar = False
    block_indent = -1

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if in_block_scalar:
            if not stripped:
                continue
            if indent > block_indent:
                continue
            in_block_scalar = False
            block_indent = -1

        code = strip_comment(raw_line).rstrip()
        if not code.strip():
            continue

        result.append((lineno, code))

        # Detect start of a YAML block scalar (|, |-, |+, >, >-, >+)
        if re.search(r":\s*[|>][+-]?\d*\s*$", code):
            in_block_scalar = True
            block_indent = indent

    return result


def check_zero_external_galaxy_deps(errors: list[str]) -> None:
    """Ensure only ansible.builtin.* modules are used and no requirements.yml exists."""
    req_candidates = [
        REPO_ROOT / "requirements.yml",
        REPO_ROOT / "requirements.yaml",
        REPO_ROOT / "collections" / "requirements.yml",
        REPO_ROOT / "collections" / "requirements.yaml",
        REPO_ROOT / "roles" / "requirements.yml",
    ]
    for req in req_candidates:
        if req.exists():
            errors.append(
                f"External Galaxy requirements file is forbidden: {req.relative_to(REPO_ROOT)}"
            )

    scan_paths: list[Path] = []
    for subdir in ("roles", "playbooks"):
        base = REPO_ROOT / subdir
        if base.is_dir():
            scan_paths.extend(sorted(base.rglob("*.yml")))
            scan_paths.extend(sorted(base.rglob("*.yaml")))
    for extra in (REPO_ROOT / "site.yml", REPO_ROOT / "tests" / "syntax.yml"):
        if extra.is_file():
            scan_paths.append(extra)

    for path in scan_paths:
        rel = path.relative_to(REPO_ROOT)
        text = path.read_text(encoding="utf-8")
        for lineno, line in iter_non_block_scalar_lines(text):
            match = FQCN_KEY_RE.match(line)
            if not match:
                continue
            fqcn = match.group("fqcn")
            if fqcn.startswith("ansible.builtin."):
                continue
            # Ignore dotted domain/host/file keys inside nested dicts only if not a task key,
            # but flag any 3-part Ansible collection FQCN (namespace.collection.module).
            errors.append(
                f"Non-builtin module FQCN '{fqcn}' in {rel}:{lineno} "
                "(only ansible.builtin.* is permitted)."
            )


def check_gitleaks_workflow(errors: list[str]) -> None:
    """Ensure .gitea/workflows/gitleaks.yml uses a static binary, never docker run -v."""
    wf = REPO_ROOT / ".gitea" / "workflows" / "gitleaks.yml"
    if not wf.is_file():
        errors.append("Missing required workflow: .gitea/workflows/gitleaks.yml")
        return

    text = wf.read_text(encoding="utf-8")
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        code = strip_comment(raw_line)
        if DOCKER_RUN_VOL_RE.search(code):
            errors.append(
                f"Forbidden 'docker run -v' found in .gitea/workflows/gitleaks.yml:{lineno}. "
                "Download the static gitleaks binary instead."
            )

    if "github.com/gitleaks/gitleaks/releases/download" not in text:
        errors.append(
            ".gitea/workflows/gitleaks.yml must download the pinned static gitleaks release binary."
        )
    if "gitleaks " not in text:
        errors.append(".gitea/workflows/gitleaks.yml must invoke the gitleaks binary.")


def check_no_curl_pipe_sh(errors: list[str]) -> None:
    """Ensure no workflow in .gitea/workflows/ pipes curl/wget into a shell."""
    wf_dir = REPO_ROOT / ".gitea" / "workflows"
    if not wf_dir.is_dir():
        errors.append("Missing required directory: .gitea/workflows/")
        return

    for wf in sorted(wf_dir.glob("*.y*ml")):
        rel = wf.relative_to(REPO_ROOT)
        text = wf.read_text(encoding="utf-8")
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            code = strip_comment(raw_line)
            if CURL_PIPE_SH_RE.search(code):
                errors.append(f"Forbidden 'curl/wget | sh' pattern in {rel}:{lineno}.")


def check_validate_workflow_nix_invariants(errors: list[str]) -> None:
    """Enforce container-safe Nix install and --require-nix in validate.yml."""
    wf = REPO_ROOT / ".gitea" / "workflows" / "validate.yml"
    if not wf.is_file():
        errors.append("Missing required workflow: .gitea/workflows/validate.yml")
        return

    text = wf.read_text(encoding="utf-8")
    required_snippets = [
        "sandbox = false",
        "filter-syscalls = false",
        "build-users-group =",
        "/tmp/nix-install.sh",
        "test -s",
        "--require-nix",
    ]
    for snippet in required_snippets:
        if snippet not in text:
            errors.append(
                f".gitea/workflows/validate.yml is missing required container-safe Nix invariant: "
                f"{snippet!r}"
            )


def check_flake_systems(errors: list[str]) -> None:
    """Ensure flake.nix targets x86_64-linux, aarch64-linux, aarch64-darwin (not x86_64-darwin)."""
    flake = REPO_ROOT / "flake.nix"
    if not flake.is_file():
        errors.append("Missing required file: flake.nix")
        return

    text = flake.read_text(encoding="utf-8")
    non_comment = "\n".join(strip_comment(line) for line in text.splitlines())

    if "x86_64-darwin" in non_comment:
        errors.append("flake.nix must NOT include x86_64-darwin.")

    for required_system in ("x86_64-linux", "aarch64-linux", "aarch64-darwin"):
        if required_system not in non_comment:
            errors.append(f"flake.nix is missing required system: {required_system}")


def check_no_mutable_container_tags(errors: list[str]) -> None:
    """Ensure no :latest container image tags exist in role defaults or example group_vars."""
    targets: list[Path] = []
    targets.extend(sorted(REPO_ROOT.glob("roles/*/defaults/main.yml")))
    targets.extend(sorted(REPO_ROOT.glob("group_vars/*.yml.example")))

    for path in targets:
        rel = path.relative_to(REPO_ROOT)
        for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = strip_comment(raw_line)
            if MUTABLE_LATEST_TAG_RE.search(code):
                errors.append(f"Mutable ':latest' container tag found in {rel}:{lineno}.")


def check_safe_mutating_defaults(errors: list[str]) -> None:
    """Ensure all mutating maint_* action defaults are false and policies are safe."""
    defaults_files = sorted(REPO_ROOT.glob("roles/*/defaults/main.yml"))
    if not defaults_files:
        errors.append("No roles/*/defaults/main.yml files found.")
        return

    top_level_kv = re.compile(r"^(maint_[a-z0-9_]+)\s*:\s*(.+?)\s*$")

    for path in defaults_files:
        rel = path.relative_to(REPO_ROOT)
        for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = strip_comment(raw_line).rstrip()
            if not code or code[0].isspace():
                continue
            match = top_level_kv.match(code)
            if not match:
                continue
            key, val = match.group(1), match.group(2).strip().strip("'\"")
            val_lower = val.lower()

            if key in REQUIRED_FALSE_DEFAULTS and val_lower != "false":
                errors.append(
                    f"Mutating default '{key}' must be false in {rel}:{lineno} (found {val!r})."
                )
            if key in REQUIRED_POLICY_DEFAULTS and val_lower != REQUIRED_POLICY_DEFAULTS[key]:
                expected = REQUIRED_POLICY_DEFAULTS[key]
                errors.append(
                    f"Policy default '{key}' must be '{expected}' in {rel}:{lineno} "
                    f"(found {val!r})."
                )


def check_no_tracked_real_inventory_or_secrets(errors: list[str]) -> None:
    """Ensure real inventory/hosts.yml and secret/live var files are not tracked."""
    gitignore = REPO_ROOT / ".gitignore"
    if gitignore.is_file():
        gi_text = gitignore.read_text(encoding="utf-8")
        for expected in ("inventory/hosts.yml", "group_vars/*.yml", "host_vars/*.yml"):
            if expected not in gi_text:
                errors.append(f".gitignore is missing required ignore pattern: {expected}")
    else:
        errors.append("Missing required .gitignore file.")

    # Check git-tracked files when running inside a git worktree
    tracked: list[str] = []
    if (REPO_ROOT / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            tracked = [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    forbidden_exact = {"inventory/hosts.yml", "inventory/hosts.yaml"}
    for item in tracked:
        if item in forbidden_exact:
            errors.append(f"Real inventory file must not be tracked in Git: {item}")
        if item.startswith("group_vars/") and (item.endswith(".yml") or item.endswith(".yaml")):
            errors.append(f"Real group_vars file must not be tracked in Git: {item}")
        if item.startswith("host_vars/") and (item.endswith(".yml") or item.endswith(".yaml")):
            errors.append(f"Real host_vars file must not be tracked in Git: {item}")
        if item.endswith((".pem", ".key", ".p12", ".pfx", ".env")) or "/secrets/" in f"/{item}":
            errors.append(f"Potential secret file must not be tracked in Git: {item}")

    # Also catch an untracked real inventory/hosts.yml only if tracked check wasn't available
    if not tracked and (REPO_ROOT / "inventory" / "hosts.yml").exists():
        errors.append("Real inventory/hosts.yml should not be committed in the repository.")


def check_homebrew_no_bare_upgrade(errors: list[str]) -> None:
    """Ensure roles/homebrew_maintenance/ never calls bare 'brew upgrade' without --formula/--cask."""
    hb_dir = REPO_ROOT / "roles" / "homebrew_maintenance" / "tasks"
    if not hb_dir.is_dir():
        errors.append("Missing directory: roles/homebrew_maintenance/tasks")
        return

    bare_cmd_re = re.compile(r"\bbrew\s+upgrade\b(?![^\n]*--(?:formula|cask)\b)")
    for path in sorted(hb_dir.rglob("*.y*ml")):
        rel = path.relative_to(REPO_ROOT)
        text = path.read_text(encoding="utf-8")

        # 1. Check inline string invocations
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            code = strip_comment(raw_line)
            if bare_cmd_re.search(code):
                errors.append(
                    f"Bare 'brew upgrade' without --formula or --cask in {rel}:{lineno}."
                )

        # 2. Check task blocks using argv lists with 'upgrade'
        task_blocks = re.split(r"(?m)^(?=\s*-\s+name:)", text)
        for block in task_blocks:
            non_comment_lines = [
                strip_comment(line) for line in block.splitlines() if strip_comment(line).strip()
            ]
            joined = "\n".join(non_comment_lines)
            if "argv:" not in joined:
                continue
            has_upgrade_arg = bool(re.search(r"['\"]upgrade['\"]|\bupgrade\b", joined))
            is_brew_cmd = "maint_homebrew" in joined or "brew" in joined
            # Only check argv segments specifically
            argv_sections = re.findall(
                r"argv:\s*(?:\[[^\]]*\]|(?:\n\s+-\s+[^\n]+)+|[^\n]+(?:\n\s+[^\n]+)*)",
                joined,
            )
            for argv_text in argv_sections:
                if is_brew_cmd and has_upgrade_arg and re.search(r"['\"]upgrade['\"]", argv_text):
                    if "--formula" not in argv_text and "--cask" not in argv_text:
                        errors.append(
                            f"Homebrew argv invokes 'upgrade' without '--formula' or '--cask' "
                            f"in {rel}."
                        )


def check_gitea_runner_no_runner_env_access(errors: list[str]) -> None:
    """Ensure roles/gitea_runner_maintenance/ never accesses /var/lib/gitea-runner/runner.env."""
    gr_dir = REPO_ROOT / "roles" / "gitea_runner_maintenance" / "tasks"
    if not gr_dir.is_dir():
        errors.append("Missing directory: roles/gitea_runner_maintenance/tasks")
        return

    for path in sorted(gr_dir.rglob("*.y*ml")):
        rel = path.relative_to(REPO_ROOT)
        for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = strip_comment(raw_line)
            if "runner.env" in code:
                errors.append(
                    f"Forbidden reference to runner.env in {rel}:{lineno}. "
                    "Never read or log /var/lib/gitea-runner/runner.env."
                )


def main() -> int:
    errors: list[str] = []

    check_zero_external_galaxy_deps(errors)
    check_gitleaks_workflow(errors)
    check_no_curl_pipe_sh(errors)
    check_validate_workflow_nix_invariants(errors)
    check_flake_systems(errors)
    check_no_mutable_container_tags(errors)
    check_safe_mutating_defaults(errors)
    check_no_tracked_real_inventory_or_secrets(errors)
    check_homebrew_no_bare_upgrade(errors)
    check_gitea_runner_no_runner_env_access(errors)

    if errors:
        print("CI GUARD CHECKS FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("OK: All CI and repository security guards passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
