#!/usr/bin/env python3
"""Create a SemVer Gitea release on merged main commits (stdlib only)."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Sequence

SEMVER_TAG_RE = re.compile(r"^v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$")
BREAKING_RE = re.compile(r"(?m)^(?:[a-z]+(?:\([^)]+\))?!:|BREAKING[ -]CHANGE:)")
FEAT_RE = re.compile(r"(?m)^feat(?:\([^)]+\))?:")


def run_git(args: Sequence[str]) -> str:
    """Run a git command and return stripped stdout."""
    proc = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def list_semver_tags() -> list[tuple[tuple[int, int, int], str]]:
    """Return sorted list of ((major, minor, patch), tag_name)."""
    raw = run_git(["tag", "--list", "v*"])
    parsed: list[tuple[tuple[int, int, int], str]] = []
    for line in raw.splitlines():
        tag = line.strip()
        match = SEMVER_TAG_RE.match(tag)
        if match:
            ver = (
                int(match.group("major")),
                int(match.group("minor")),
                int(match.group("patch")),
            )
            parsed.append((ver, tag))
    parsed.sort(key=lambda item: item[0])
    return parsed


def get_commits_since(prev_tag: str | None) -> list[str]:
    """Return commit subjects and bodies since prev_tag (or all reachable commits)."""
    rev_range = f"{prev_tag}..HEAD" if prev_tag else "HEAD"
    raw = run_git(["log", rev_range, "--format=%s%n%b%n---END---"])
    if not raw:
        return []
    return [chunk.strip() for chunk in raw.split("---END---") if chunk.strip()]


def get_commit_subjects(prev_tag: str | None) -> list[str]:
    """Return one-line commit summaries since prev_tag."""
    rev_range = f"{prev_tag}..HEAD" if prev_tag else "HEAD"
    raw = run_git(["log", rev_range, "--format=- %s (%h)"])
    return [line for line in raw.splitlines() if line.strip()]


def determine_bump(commits: Sequence[str], explicit_bump: str | None) -> str:
    """Determine SemVer bump level from explicit flag or Conventional Commits."""
    if explicit_bump and explicit_bump != "auto":
        return explicit_bump
    combined = "\n".join(commits)
    if BREAKING_RE.search(combined):
        return "major"
    if FEAT_RE.search(combined):
        return "minor"
    return "patch"


def bump_version(current: tuple[int, int, int], bump: str) -> str:
    """Compute next SemVer tag string."""
    major, minor, patch = current
    if bump == "major":
        return f"v{major + 1}.0.0"
    if bump == "minor":
        return f"v{major}.{minor + 1}.0"
    if bump == "patch":
        return f"v{major}.{minor}.{patch + 1}"
    raise ValueError(f"Unsupported bump type: {bump}")


def build_release_notes(tag: str, prev_tag: str | None, subjects: Sequence[str]) -> str:
    """Generate clean Markdown release notes."""
    header = f"## Release {tag}\n\n"
    if prev_tag:
        header += f"Changes since `{prev_tag}`:\n\n"
    else:
        header += "Initial release:\n\n"
    if not subjects:
        return header + "- Maintenance release\n"
    return header + "\n".join(subjects) + "\n"


def gitea_request(
    url: str,
    token: str,
    *,
    method: str = "GET",
    payload: dict[str, object] | None = None,
) -> tuple[int, dict[str, object] | list[object] | None]:
    """Perform an authenticated JSON request to the Gitea REST API."""
    data = None
    headers = {
        "Accept": "application/json",
        "Authorization": f"token {token}",
        "User-Agent": "ansible-server-maintenance-release-helper",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        if err.code == 404:
            return 404, None
        raise RuntimeError(f"Gitea API {method} {url} failed ({err.code}): {body}") from err


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute next SemVer release tag and optionally publish via Gitea API."
    )
    parser.add_argument(
        "--bump",
        choices=("auto", "major", "minor", "patch"),
        default="auto",
        help="SemVer bump mode (default: auto from Conventional Commits).",
    )
    parser.add_argument(
        "--tag",
        default="",
        help="Explicit release tag override (e.g. v1.2.3).",
    )
    parser.add_argument(
        "--target",
        default=os.environ.get("GITHUB_SHA") or "main",
        help="Target commitish or branch for the release.",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("GITEA_API_URL") or os.environ.get("GITHUB_API_URL") or "",
        help="Gitea API base URL (e.g. https://git.example.com/api/v1).",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITEA_REPOSITORY") or os.environ.get("GITHUB_REPOSITORY") or "",
        help="Repository slug in owner/name format.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute and print release metadata without creating a remote release.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    tags = list_semver_tags()
    if tags:
        prev_ver, prev_tag = tags[-1]
    else:
        prev_ver, prev_tag = (0, 0, 0), None

    commits = get_commits_since(prev_tag)
    subjects = get_commit_subjects(prev_tag)

    if not commits and not args.tag:
        print(f"No new commits since {prev_tag or 'start'}; skipping release.")
        return 0

    if args.tag:
        if not SEMVER_TAG_RE.match(args.tag):
            print(f"ERROR: --tag must match vMAJOR.MINOR.PATCH (got {args.tag!r}).", file=sys.stderr)
            return 1
        next_tag = args.tag
    else:
        bump = determine_bump(commits, args.bump)
        next_tag = bump_version(prev_ver, bump)

    notes = build_release_notes(next_tag, prev_tag, subjects)

    if args.dry_run:
        print(f"[DRY-RUN] Previous tag: {prev_tag or 'none'}")
        print(f"[DRY-RUN] Next tag:     {next_tag}")
        print(f"[DRY-RUN] Target:       {args.target}")
        print("[DRY-RUN] Release notes:")
        print(notes)
        return 0

    token = os.environ.get("GITEA_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        print("ERROR: GITEA_TOKEN or GITHUB_TOKEN must be set (or pass --dry-run).", file=sys.stderr)
        return 1
    if not args.api_url or not args.repo:
        print("ERROR: --api-url and --repo must be set (or pass --dry-run).", file=sys.stderr)
        return 1

    base = args.api_url.rstrip("/")
    check_url = f"{base}/repos/{args.repo}/releases/tags/{next_tag}"
    status, _ = gitea_request(check_url, token, method="GET")
    if status == 200:
        print(f"Release {next_tag} already exists; nothing to do.")
        return 0

    create_url = f"{base}/repos/{args.repo}/releases"
    payload = {
        "tag_name": next_tag,
        "target_commitish": args.target,
        "name": next_tag,
        "body": notes,
        "draft": False,
        "prerelease": False,
    }
    status, _ = gitea_request(create_url, token, method="POST", payload=payload)
    print(f"Created Gitea release {next_tag} (HTTP {status}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
