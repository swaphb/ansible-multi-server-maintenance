#!/usr/bin/env python3
"""Validate repository YAML, Ansible syntax, linting, Nix flake, and unit tests."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent

PLAYBOOKS_TO_CHECK = [
    "site.yml",
    "playbooks/preflight.yml",
    "playbooks/maintain.yml",
    "playbooks/reboot.yml",
    "playbooks/verify.yml",
    "tests/syntax.yml",
]

IGNORED_DIRS = {".git", ".venv", "venv", "__pycache__", "result", ".mypy_cache"}


def find_yaml_files(root: Path) -> list[Path]:
    """Return all YAML and example YAML files in the repository."""
    yaml_files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        for name in sorted(filenames):
            if (
                name.endswith(".yml")
                or name.endswith(".yaml")
                or name.endswith(".yml.example")
                or name.endswith(".yaml.example")
            ):
                yaml_files.append(Path(dirpath) / name)
    return yaml_files


def validate_yaml_files(root: Path) -> bool:
    """Parse every YAML file in the repo with PyYAML."""
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        print(
            "ERROR: PyYAML is required for YAML validation. "
            "Run inside 'nix develop' or install PyYAML.",
            file=sys.stderr,
        )
        return False

    yaml_files = find_yaml_files(root)
    if not yaml_files:
        print("ERROR: No YAML files found in repository.", file=sys.stderr)
        return False

    ok = True
    for path in yaml_files:
        rel = path.relative_to(root)
        try:
            with path.open("r", encoding="utf-8") as handle:
                list(yaml.safe_load_all(handle))
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: Invalid YAML in {rel}: {exc}", file=sys.stderr)
            ok = False

    if ok:
        print(f"OK: Parsed {len(yaml_files)} YAML files cleanly.")
    return ok


def run_step(
    label: str,
    cmd: Sequence[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
) -> bool:
    """Run a validation subprocess and stream errors clearly."""
    print(f"==> {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, env=env, check=False)
    if proc.returncode != 0:
        print(
            f"ERROR: {label} failed with exit code {proc.returncode}.",
            file=sys.stderr,
        )
        return False
    print(f"OK: {label}")
    return True


def run_yamllint(strict: bool) -> bool:
    """Run yamllint across the repository if installed."""
    binary = shutil.which("yamllint")
    if binary is None:
        if strict:
            print("ERROR: yamllint is not installed (--strict enabled).", file=sys.stderr)
            return False
        print("SKIP: yamllint not found on PATH.")
        return True
    return run_step("yamllint", [binary, "."])


def run_ansible_syntax_checks() -> bool:
    """Run ansible-playbook --syntax-check across all playbooks."""
    binary = shutil.which("ansible-playbook")
    if binary is None:
        print("ERROR: ansible-playbook not found on PATH.", file=sys.stderr)
        return False

    inventory = REPO_ROOT / "inventory" / "hosts.yml.example"
    if not inventory.is_file():
        print(f"ERROR: Missing example inventory: {inventory}", file=sys.stderr)
        return False

    env = os.environ.copy()
    env.setdefault("ANSIBLE_ROLES_PATH", str(REPO_ROOT / "roles"))
    env.setdefault("ANSIBLE_CONFIG", str(REPO_ROOT / "ansible.cfg"))

    ok = True
    for playbook in PLAYBOOKS_TO_CHECK:
        pb_path = REPO_ROOT / playbook
        if not pb_path.is_file():
            print(f"ERROR: Missing expected playbook: {playbook}", file=sys.stderr)
            ok = False
            continue
        step_ok = run_step(
            f"ansible-playbook --syntax-check ({playbook})",
            [binary, "--syntax-check", "-i", str(inventory), playbook],
            env=env,
        )
        ok = ok and step_ok
    return ok


def run_ansible_lint(strict: bool) -> bool:
    """Run ansible-lint if installed."""
    binary = shutil.which("ansible-lint")
    if binary is None:
        if strict:
            print("ERROR: ansible-lint is not installed (--strict enabled).", file=sys.stderr)
            return False
        print("SKIP: ansible-lint not found on PATH.")
        return True

    env = os.environ.copy()
    env.setdefault("ANSIBLE_ROLES_PATH", str(REPO_ROOT / "roles"))
    return run_step("ansible-lint", [binary], env=env)


def run_nix_flake_check(require_nix: bool) -> bool:
    """Run nix flake check --no-build --all-systems."""
    binary = shutil.which("nix")
    if binary is None:
        if require_nix:
            print(
                "ERROR: 'nix' is required (--require-nix) but was not found on PATH.",
                file=sys.stderr,
            )
            return False
        print("SKIP: nix not found on PATH (pass --require-nix to enforce).")
        return True

    if not (REPO_ROOT / "flake.nix").is_file():
        print("ERROR: flake.nix is missing from repository root.", file=sys.stderr)
        return False

    return run_step(
        "nix flake check",
        [binary, "flake", "check", "--no-build", "--all-systems"],
    )


def run_unit_tests() -> bool:
    """Run the Python unittest suite under tests/."""
    tests_dir = REPO_ROOT / "tests"
    if not tests_dir.is_dir():
        print("ERROR: Missing tests/ directory.", file=sys.stderr)
        return False
    return run_step(
        "unit tests",
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate YAML, Ansible playbooks, linting, Nix flake, and tests."
    )
    parser.add_argument(
        "--require-nix",
        action="store_true",
        help="Fail loudly if 'nix' is unavailable or 'nix flake check' fails.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if optional linters (yamllint, ansible-lint) are missing.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    checks = [
        validate_yaml_files(REPO_ROOT),
        run_yamllint(strict=args.strict),
        run_ansible_syntax_checks(),
        run_ansible_lint(strict=args.strict),
        run_nix_flake_check(require_nix=args.require_nix),
        run_unit_tests(),
    ]

    if all(checks):
        print("ALL REPOSITORY VALIDATION CHECKS PASSED.")
        return 0

    print("REPOSITORY VALIDATION FAILED.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
