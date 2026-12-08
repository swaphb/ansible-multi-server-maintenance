# Documentation

This directory holds topic guides for operating and extending the maintenance playbooks. Role-level variable tables live inside each role directory under `/roles/`.

## Topic guides

- [distros-and-patching.md](/docs/distros-and-patching.md) covers operating system profiles, patching modes, immutable update staging, risky-update guardrails, stale service restarts, and cleanup options.
- [extra-packages-and-homebrew.md](/docs/extra-packages-and-homebrew.md) covers opt-in user-space package managers, PEP 668 protection, custom `argv` updaters, and Homebrew or Linuxbrew maintenance.
- [dependencies-reboots-and-self-awareness.md](/docs/dependencies-reboots-and-self-awareness.md) covers host and hypervisor dependencies, wave scheduling, HA anti-affinity, control-node protection, rolling reboot guards, and verification.
- [gitea-runner-and-ci.md](/docs/gitea-runner-and-ci.md) covers digest-pinned Gitea Actions runner maintenance, secret hygiene, the Nix development shell, Gitea CI workflows, and automated SemVer releases.

## Role references

- [roles/preflight/README.md](/roles/preflight/README.md) documents control-node detection, dependency graph computation, the OS identity guard, read-only health checks, and risky-update evaluation.
- [roles/os_maintenance/README.md](/roles/os_maintenance/README.md) documents distro-specific patching, immutable update staging, pre-patch and post-patch hooks, stale service restarts, and system cleanup.
- [roles/extra_packages/README.md](/roles/extra_packages/README.md) documents global Node, Python, Rust, Go, Ruby, Flatpak, Snap, and custom `argv` package maintenance.
- [roles/homebrew_maintenance/README.md](/roles/homebrew_maintenance/README.md) documents non-root Homebrew and Linuxbrew inspection, formula and cask upgrades, cleanup, and diagnostics.
- [roles/container_maintenance/README.md](/roles/container_maintenance/README.md) documents Docker and Podman health checks, disk usage reporting, and safe dangling image and build-cache pruning.
- [roles/gitea_runner_maintenance/README.md](/roles/gitea_runner_maintenance/README.md) documents gated Gitea Actions runner inspection, the drain and resume workflow, and digest-pinned image updates.
- [roles/reboot_and_verify/README.md](/roles/reboot_and_verify/README.md) documents gated rolling reboots, the six pre-reboot safety checks, and read-only post-maintenance verification.
