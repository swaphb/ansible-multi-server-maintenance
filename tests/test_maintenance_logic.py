"""Automated unit and mocked Ansible logic tests for ansible-server-maintenance."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ANSIBLE_PLAYBOOK = shutil.which("ansible-playbook")


def load_yaml_file(path: Path) -> Any:
    """Parse a YAML file using PyYAML (with fallback to Ansible's Python if needed)."""
    try:
        import yaml  # type: ignore[import-not-found]

        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except ImportError:
        ansible_bin = shutil.which("ansible-playbook")
        if not ansible_bin:
            raise
        first_line = Path(ansible_bin).read_text(encoding="utf-8").splitlines()[0]
        if first_line.startswith("#!"):
            py_cmd = first_line[2:].strip().split()
            proc = subprocess.run(
                [
                    *py_cmd,
                    "-c",
                    "import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))",
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(proc.stdout)
        raise


def dump_yaml_json(data: Any) -> str:
    """Serialize Python structures as valid YAML (JSON is a strict YAML 1.2 subset)."""
    return json.dumps(data, indent=2) + "\n"


def run_local_playbook(
    plays: list[dict[str, Any]],
    inventory: dict[str, Any],
    *,
    extra_vars: dict[str, Any] | None = None,
    check_mode: bool = False,
    env_overrides: dict[str, str] | None = None,
    tmpdir: Path | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run an ephemeral Ansible playbook on localhost against a temporary inventory."""
    if not ANSIBLE_PLAYBOOK:
        raise unittest.SkipTest("ansible-playbook not installed on PATH")

    work_dir = tmpdir if tmpdir is not None else Path(tempfile.mkdtemp(prefix="maint_test_"))
    inv_path = work_dir / "inventory.yml"
    pb_path = work_dir / "playbook.yml"

    inv_path.write_text(dump_yaml_json(inventory), encoding="utf-8")
    pb_path.write_text(dump_yaml_json(plays), encoding="utf-8")

    cmd = [
        ANSIBLE_PLAYBOOK,
        "-i",
        str(inv_path),
        "--connection=local",
        str(pb_path),
    ]
    if check_mode:
        cmd.append("--check")
    if extra_vars:
        cmd.extend(["-e", json.dumps(extra_vars)])

    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(REPO_ROOT / "roles")
    env["ANSIBLE_CONFIG"] = str(REPO_ROOT / "ansible.cfg")
    env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
    env["ANSIBLE_RETRY_FILES_ENABLED"] = "False"
    env["ANSIBLE_LOCAL_TEMP"] = str(work_dir / ".ansible_tmp")
    if env_overrides:
        env.update(env_overrides)

    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc, work_dir


class TestInventoryAndGroupVars(unittest.TestCase):
    """Validate example inventory and group_vars templates."""

    def test_example_inventory_structure(self) -> None:
        inv_path = REPO_ROOT / "inventory" / "hosts.yml.example"
        self.assertTrue(inv_path.is_file(), f"Missing {inv_path}")

        data = load_yaml_file(inv_path)
        self.assertIsInstance(data, dict)
        self.assertIn("all", data)

        all_vars = data["all"].get("vars", {})
        group_deps = all_vars.get("maint_group_dependencies", {})
        self.assertIn("pve_01_guests", group_deps)
        self.assertIn("pve_02_guests", group_deps)
        self.assertIn("pangolin_dependents", group_deps)
        self.assertIn("proxmox_nodes", all_vars.get("maint_ha_groups", []))

        children = data["all"].get("children", {})
        expected_groups = {
            "debian",
            "redhat",
            "suse",
            "arch",
            "alpine",
            "flatcar",
            "fedora_coreos",
            "microos",
            "macos",
            "proxmox_nodes",
            "pve_01_guests",
            "pve_02_guests",
            "pangolin_dependents",
            "homebrew_hosts",
            "gitea_runners",
        }
        self.assertTrue(
            expected_groups.issubset(set(children.keys())),
            f"Missing groups: {expected_groups - set(children.keys())}",
        )
        self.assertFalse(children["macos"]["vars"].get("ansible_become", True))
        self.assertTrue(children["macos"]["vars"].get("maint_homebrew_enabled", False))

    def test_group_vars_examples_parse_and_safe_defaults(self) -> None:
        gv_dir = REPO_ROOT / "group_vars"
        example_files = sorted(gv_dir.glob("*.yml.example"))
        self.assertGreaterEqual(len(example_files), 10)

        latest_tag_re = re.compile(r"[^\s:\"']+:latest\b")
        for path in example_files:
            content = path.read_text(encoding="utf-8")
            for line in content.splitlines():
                stripped = line.split("#", 1)[0]
                self.assertIsNone(
                    latest_tag_re.search(stripped),
                    f"Mutable :latest container tag in {path.name}: {line}",
                )
            parsed = load_yaml_file(path)
            self.assertIsInstance(parsed, dict, f"{path.name} must parse to a YAML mapping")

        all_gv = load_yaml_file(gv_dir / "all.yml.example")
        for false_key in (
            "maint_apply_updates",
            "maint_stage_update",
            "maint_reboot",
            "maint_extra_packages_enabled",
            "maint_homebrew_enabled",
            "maint_homebrew_update_self",
            "maint_homebrew_upgrade_formulae",
            "maint_homebrew_upgrade_casks",
            "maint_homebrew_cleanup",
            "maint_container_prune_enabled",
            "maint_gitea_runner_enabled",
            "maint_gitea_runner_maintenance",
            "maint_gitea_runner_update_image",
        ):
            self.assertIs(
                all_gv.get(false_key),
                False,
                f"group_vars/all.yml.example must default {false_key} to false",
            )
        self.assertEqual(all_gv.get("maint_service_restart_policy"), "report")
        self.assertEqual(all_gv.get("maint_control_node_reboot_policy"), "defer")
        self.assertEqual(all_gv.get("maint_risky_update_action"), "fail")


class TestDependencyGraphLogic(unittest.TestCase):
    """Test additive dependencies, cycle detection, HA separation, and control-node placement."""

    def _base_inventory(self, *, ctrl_on_pve1: bool = False) -> dict[str, Any]:
        return {
            "all": {
                "vars": {
                    "ansible_connection": "local",
                    "ansible_become": False,
                    "maint_is_control_node": False,
                    "maint_group_dependencies": {
                        "pve_01_guests": ["pve-01"],
                        "pve_02_guests": ["pve-02"],
                        "pangolin_dependents": ["pangolin-01"],
                    },
                    "maint_ha_groups": ["proxmox_nodes"],
                },
                "children": {
                    "proxmox_nodes": {
                        "hosts": {
                            "pve-01": {"maint_hypervisor_type": "proxmox"},
                            "pve-02": {"maint_hypervisor_type": "proxmox"},
                        }
                    },
                    "gateways": {
                        "hosts": {
                            "pangolin-01": {},
                        }
                    },
                    "pve_01_guests": {
                        "hosts": {
                            "app-01": {},
                            **(
                                {
                                    "ctrl-01": {
                                        "maint_is_control_node": True,
                                        "maint_hypervisor": "pve-01",
                                    }
                                }
                                if ctrl_on_pve1
                                else {}
                            ),
                        }
                    },
                    "pve_02_guests": {
                        "hosts": {
                            "utility-01": {},
                        }
                    },
                    "pangolin_dependents": {
                        "hosts": {
                            "app-01": {},
                            "web-01": {"maint_hypervisor": "pve-02"},
                        }
                    },
                },
            }
        }

    def test_additive_union_multi_group_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_file = tmp_path / "graph.json"
            plays = [
                {
                    "name": "Resolve dependency graph",
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Control node detection",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "control_node.yml",
                            },
                        },
                        {
                            "name": "Dependency graph",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "dependency_graph.yml",
                            },
                            "vars": {
                                "maint_dependency_mode": "maintain",
                                "maint_graph_mode": "maintain",
                            },
                        },
                        {
                            "name": "Dump resolved graph",
                            "ansible.builtin.copy": {
                                "dest": str(out_file),
                                "content": (
                                    "{{ dict(groups['all'] | map('extract', hostvars) "
                                    "| map(attribute='inventory_hostname') "
                                    "| zip(groups['all'] | map('extract', hostvars) | list)) "
                                    "| to_json }}"
                                ),
                            },
                            "run_once": True,
                            "delegate_to": "localhost",
                            "check_mode": False,
                        },
                    ],
                }
            ]
            proc, _ = run_local_playbook(plays, self._base_inventory(), tmpdir=tmp_path)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            hv = json.loads(out_file.read_text(encoding="utf-8"))

            # app-01 belongs to BOTH pve_01_guests and pangolin_dependents -> additive union!
            self.assertEqual(
                sorted(hv["app-01"]["maint_resolved_depends_on"]),
                ["pangolin-01", "pve-01"],
            )
            # web-01 has maint_hypervisor: pve-02 AND group pangolin_dependents -> additive union!
            self.assertEqual(
                sorted(hv["web-01"]["maint_resolved_depends_on"]),
                ["pangolin-01", "pve-02"],
            )
            # Reverse dependents populated on pve-01 and pangolin-01
            self.assertIn("app-01", hv["pve-01"]["maint_resolved_dependents"])
            self.assertIn("app-01", hv["pangolin-01"]["maint_resolved_dependents"])
            self.assertIn("web-01", hv["pangolin-01"]["maint_resolved_dependents"])

    def test_cycle_detection_refusal(self) -> None:
        inv = {
            "all": {
                "vars": {
                    "ansible_connection": "local",
                    "ansible_become": False,
                    "maint_is_control_node": False,
                },
                "hosts": {
                    "node-a": {"maint_depends_on": ["node-b"]},
                    "node-b": {"maint_depends_on": ["node-a"]},
                },
            }
        }
        plays = [
            {
                "name": "Cycle check",
                "hosts": "all",
                "gather_facts": False,
                "tasks": [
                    {
                        "name": "Build graph",
                        "ansible.builtin.include_role": {
                            "name": "preflight",
                            "tasks_from": "dependency_graph.yml",
                        },
                    }
                ],
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            proc, _ = run_local_playbook(plays, inv, tmpdir=Path(tmp))
            self.assertNotEqual(proc.returncode, 0, "Expected cycle detection to fail fast")
            self.assertIn("Circular dependency", proc.stdout + proc.stderr)

    def test_unknown_host_refusal(self) -> None:
        inv = {
            "all": {
                "vars": {
                    "ansible_connection": "local",
                    "ansible_become": False,
                    "maint_is_control_node": False,
                },
                "hosts": {
                    "node-a": {"maint_depends_on": ["does-not-exist"]},
                },
            }
        }
        plays = [
            {
                "name": "Unknown host check",
                "hosts": "all",
                "gather_facts": False,
                "tasks": [
                    {
                        "name": "Build graph",
                        "ansible.builtin.include_role": {
                            "name": "preflight",
                            "tasks_from": "dependency_graph.yml",
                        },
                    }
                ],
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            proc, _ = run_local_playbook(plays, inv, tmpdir=Path(tmp))
            self.assertNotEqual(proc.returncode, 0, "Expected unknown dependency host to fail fast")
            self.assertIn("does-not-exist", proc.stdout + proc.stderr)

    def test_ha_anti_affinity_separation_in_reboot_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_file = tmp_path / "waves.json"
            plays = [
                {
                    "name": "Reboot wave planning",
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Dependency graph in reboot mode",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "dependency_graph.yml",
                            },
                            "vars": {
                                "maint_dependency_mode": "reboot",
                                "maint_graph_mode": "reboot",
                            },
                        },
                        {
                            "name": "Dump waves",
                            "ansible.builtin.copy": {
                                "dest": str(out_file),
                                "content": (
                                    "{% set res = {} %}"
                                    "{% for h in groups['all'] %}"
                                    "{% set _ = res.update({h: hostvars[h]['maint_wave_group']}) %}"
                                    "{% endfor %}"
                                    "{{ res | to_json }}"
                                ),
                            },
                            "run_once": True,
                            "delegate_to": "localhost",
                            "check_mode": False,
                        },
                    ],
                }
            ]
            proc, _ = run_local_playbook(plays, self._base_inventory(), tmpdir=tmp_path)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            waves = json.loads(out_file.read_text(encoding="utf-8"))

            self.assertNotEqual(
                waves["pve-01"],
                waves["pve-02"],
                f"HA pair pve-01 and pve-02 must be in different reboot waves: {waves}",
            )
            # Guests must be placed after their hypervisors
            pve1_tier = int(waves["pve-01"].rsplit("_", 1)[1])
            pve2_tier = int(waves["pve-02"].rsplit("_", 1)[1])
            app1_tier = int(waves["app-01"].rsplit("_", 1)[1])
            util1_tier = int(waves["utility-01"].rsplit("_", 1)[1])
            self.assertGreater(app1_tier, pve1_tier)
            self.assertGreater(util1_tier, pve2_tier)

    def test_control_node_and_hosting_hypervisor_final_wave(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_file = tmp_path / "ctrl_waves.json"
            plays = [
                {
                    "name": "Control node wave planning",
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Control node detection",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "control_node.yml",
                            },
                        },
                        {
                            "name": "Dependency graph",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "dependency_graph.yml",
                            },
                            "vars": {
                                "maint_dependency_mode": "reboot",
                                "maint_graph_mode": "reboot",
                            },
                        },
                        {
                            "name": "Dump control wave assignments",
                            "ansible.builtin.copy": {
                                "dest": str(out_file),
                                "content": (
                                    "{% set res = {} %}"
                                    "{% for h in groups['all'] %}"
                                    "{% set _ = res.update({h: {"
                                    "'wave': hostvars[h]['maint_wave_group'],"
                                    "'ctrl': hostvars[h]['maint_detected_control_node'],"
                                    "'ancestor': hostvars[h]['maint_is_control_node_ancestor']"
                                    "}}) %}"
                                    "{% endfor %}"
                                    "{{ res | to_json }}"
                                ),
                            },
                            "run_once": True,
                            "delegate_to": "localhost",
                            "check_mode": False,
                        },
                    ],
                }
            ]
            proc, _ = run_local_playbook(
                plays,
                self._base_inventory(ctrl_on_pve1=True),
                tmpdir=tmp_path,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(out_file.read_text(encoding="utf-8"))

            self.assertTrue(data["ctrl-01"]["ctrl"])
            self.assertEqual(data["ctrl-01"]["wave"], "maint_wave_control")
            self.assertTrue(data["pve-01"]["ancestor"])
            self.assertEqual(data["pve-01"]["wave"], "maint_wave_control")
            self.assertNotEqual(data["pve-02"]["wave"], "maint_wave_control")

    def test_control_node_delegation_no_become_and_no_fact_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inv = {
                "all": {
                    "vars": {"ansible_become": True},
                    "children": {
                        "flatcar": {
                            "vars": {
                                "maint_distro_profile": "flatcar",
                                "ansible_user": "core",
                            },
                            "hosts": {
                                "fake-flatcar": {"ansible_host": "192.0.2.40"},
                            },
                        }
                    },
                }
            }
            plays = [
                {
                    "name": "Verify control_node.yml ignores all.vars.ansible_become and delegates facts",
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Run control_node detection",
                            "ansible.builtin.include_role": {
                                "name": "preflight",
                                "tasks_from": "control_node.yml",
                            },
                        },
                        {
                            "name": "Assert localhost facts did not leak onto remote target host",
                            "ansible.builtin.assert": {
                                "that": [
                                    "(ansible_facts | default({})).get('system') is none",
                                    "(ansible_facts | default({})).get('os_family') is none",
                                    "not (maint_detected_control_node | bool)",
                                ]
                            },
                        },
                    ],
                }
            ]
            inv_path = tmp_path / "hosts.yml"
            pb_path = tmp_path / "playbook.yml"
            inv_path.write_text(json.dumps(inv, indent=2), encoding="utf-8")
            pb_path.write_text(json.dumps(plays, indent=2), encoding="utf-8")
            proc = subprocess.run(
                ["ansible-playbook", "-i", str(inv_path), str(pb_path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class TestHomebrewStrictOptIn(unittest.TestCase):
    """Test Homebrew opt-in safety, HOMEBREW_NO_AUTO_UPDATE, --formula/--cask, and missing brew."""

    def _create_mock_brew(self, tmp_path: Path) -> tuple[Path, Path]:
        log_file = tmp_path / "brew_invocations.jsonl"
        mock_brew = tmp_path / "mock-brew"
        script = f"""#!/usr/bin/env python3
import json, os, sys
log_path = {str(log_file)!r}
with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{
        "argv": sys.argv[1:],
        "HOMEBREW_NO_AUTO_UPDATE": os.environ.get("HOMEBREW_NO_AUTO_UPDATE"),
    }}) + "\\n")

args = sys.argv[1:]
if args[:2] == ["outdated", "--json=v2"]:
    print(json.dumps({{
        "formulae": [
            {{"name": "jq", "installed_versions": ["1.7"], "current_version": "1.7.1", "pinned": False}},
            {{"name": "ripgrep", "installed_versions": ["14.0"], "current_version": "14.1", "pinned": False}},
        ],
        "casks": [
            {{"name": "firefox", "installed_versions": ["130.0"], "current_version": "131.0"}},
        ],
    }}))
elif args and args[0] == "upgrade":
    print("Upgraded " + " ".join(args[1:]))
elif args and args[0] == "update":
    print("Already up-to-date.")
else:
    print("ok")
"""
        mock_brew.write_text(script, encoding="utf-8")
        mock_brew.chmod(mock_brew.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return mock_brew, log_file

    def _run_homebrew_role(
        self,
        tmp_path: Path,
        role_vars: dict[str, Any],
        *,
        os_family: str = "Darwin",
        check_mode: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        inv = {
            "all": {
                "hosts": {
                    "hb-host": {
                        "ansible_connection": "local",
                        "ansible_become": False,
                    }
                }
            }
        }
        plays = [
            {
                "name": "Test Homebrew maintenance",
                "hosts": "hb-host",
                "gather_facts": False,
                "vars": {
                    "ansible_facts": {
                        "os_family": os_family,
                        "system": "Darwin" if os_family == "Darwin" else "Linux",
                        "python": {"executable": sys.executable},
                    },
                    "ansible_user": os.environ.get("USER", "nobody"),
                },
                "tasks": [
                    {
                        "name": "Run homebrew_maintenance",
                        "ansible.builtin.include_role": {"name": "homebrew_maintenance"},
                        "vars": role_vars,
                    }
                ],
            }
        ]
        proc, _ = run_local_playbook(plays, inv, check_mode=check_mode, tmpdir=tmp_path)
        return proc

    def test_master_on_all_actions_false_zero_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_brew, log_file = self._create_mock_brew(tmp_path)
            proc = self._run_homebrew_role(
                tmp_path,
                {
                    "maint_homebrew_enabled": True,
                    "maint_homebrew_bin": str(mock_brew),
                    "maint_homebrew_update_self": False,
                    "maint_homebrew_upgrade_formulae": False,
                    "maint_homebrew_upgrade_casks": False,
                    "maint_homebrew_cleanup": False,
                },
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("changed=0", proc.stdout)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["argv"], ["outdated", "--json=v2"])
            self.assertEqual(calls[0]["HOMEBREW_NO_AUTO_UPDATE"], "1")

    def test_no_auto_update_and_formula_exemption_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_brew, log_file = self._create_mock_brew(tmp_path)
            proc = self._run_homebrew_role(
                tmp_path,
                {
                    "maint_homebrew_enabled": True,
                    "maint_homebrew_bin": str(mock_brew),
                    "maint_homebrew_update_self": False,
                    "maint_homebrew_upgrade_formulae": True,
                    "maint_homebrew_upgrade_casks": False,
                    "maint_homebrew_exempt_formulae": ["ripgrep"],
                },
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            upgrade_calls = [c for c in calls if c["argv"] and c["argv"][0] == "upgrade"]
            self.assertEqual(len(upgrade_calls), 1)
            self.assertEqual(upgrade_calls[0]["argv"], ["upgrade", "--formula", "jq"])
            self.assertEqual(upgrade_calls[0]["HOMEBREW_NO_AUTO_UPDATE"], "1")
            # Ensure 'update' was never called and no '--cask' was called
            self.assertFalse(any(c["argv"][0] == "update" for c in calls))
            self.assertFalse(any("--cask" in c["argv"] for c in calls))

    def test_cask_upgrade_macos_vs_linux_skip(self) -> None:
        # On Darwin, --cask runs cleanly
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_brew, log_file = self._create_mock_brew(tmp_path)
            proc = self._run_homebrew_role(
                tmp_path,
                {
                    "maint_homebrew_enabled": True,
                    "maint_homebrew_bin": str(mock_brew),
                    "maint_homebrew_upgrade_formulae": False,
                    "maint_homebrew_upgrade_casks": True,
                },
                os_family="Darwin",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            upgrade_calls = [c for c in calls if c["argv"] and c["argv"][0] == "upgrade"]
            self.assertEqual(len(upgrade_calls), 1)
            self.assertEqual(upgrade_calls[0]["argv"], ["upgrade", "--cask", "firefox"])

        # On Linux (Debian/Linuxbrew), casks must be skipped
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_brew, log_file = self._create_mock_brew(tmp_path)
            proc = self._run_homebrew_role(
                tmp_path,
                {
                    "maint_homebrew_enabled": True,
                    "maint_homebrew_bin": str(mock_brew),
                    "maint_homebrew_upgrade_formulae": False,
                    "maint_homebrew_upgrade_casks": True,
                },
                os_family="Debian",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertFalse(
                any(c["argv"] and c["argv"][0] == "upgrade" for c in calls),
                f"Expected cask upgrades to be skipped on Linux, got calls={calls}",
            )

    def test_missing_brew_graceful_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proc = self._run_homebrew_role(
                tmp_path,
                {
                    "maint_homebrew_enabled": True,
                    "maint_homebrew_bin": str(tmp_path / "nonexistent-brew"),
                    "maint_homebrew_fail_if_missing": False,
                    "maint_homebrew_upgrade_formulae": True,
                },
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("changed=0", proc.stdout)


class TestRiskyUpdatesLogic(unittest.TestCase):
    """Test risky update matching (bare name, max_version, block_major_upgrade) and actions."""

    def _run_risky_eval(
        self,
        tmp_path: Path,
        *,
        candidates: list[dict[str, Any]],
        rules: list[dict[str, Any]],
        action: str = "fail",
        enforce: bool = True,
        allow_override: bool = False,
        os_exempt: list[str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
        out_file = tmp_path / "risky_out.json"
        inv = {
            "all": {
                "hosts": {
                    "app-01": {
                        "ansible_connection": "local",
                        "ansible_become": False,
                    }
                }
            }
        }
        plays = [
            {
                "name": "Evaluate risky updates",
                "hosts": "app-01",
                "gather_facts": False,
                "vars": {
                    "maint_all_pending_candidates": candidates,
                    "maint_risky_packages": rules,
                    "maint_risky_update_action": action,
                    "maint_enforce_risky_gate": enforce,
                    "maint_allow_risky_updates": allow_override,
                    "maint_os_exempt_packages": os_exempt or [],
                },
                "tasks": [
                    {
                        "name": "Run risky_updates evaluation",
                        "ansible.builtin.include_role": {
                            "name": "preflight",
                            "tasks_from": "risky_updates.yml",
                        },
                    },
                    {
                        "name": "Write risky evaluation facts",
                        "ansible.builtin.copy": {
                            "dest": str(out_file),
                            "content": (
                                "{{ {"
                                "'flagged': maint_flagged_risky_updates,"
                                "'effective_os_exempt': maint_effective_os_exempt_packages"
                                "} | to_json }}"
                            ),
                        },
                        "check_mode": False,
                    },
                ],
            }
        ]
        proc, _ = run_local_playbook(plays, inv, tmpdir=tmp_path)
        result = json.loads(out_file.read_text(encoding="utf-8")) if out_file.is_file() else None
        return proc, result

    def test_bare_name_max_version_and_block_major_upgrade(self) -> None:
        candidates = [
            {
                "name": "docker-ce",
                "scope": "os",
                "installed_version": "27.0.1",
                "candidate_version": "27.1.0",
            },
            {
                "name": "nodejs",
                "scope": "os",
                "installed_version": "22.10.0",
                "candidate_version": "22.15.0",
            },
            {
                "name": "nodejs-next",
                "scope": "os",
                "installed_version": "22.10.0",
                "candidate_version": "24.0.0",
            },
            {
                "name": "postgresql-16",
                "scope": "os",
                "installed_version": "16.4",
                "candidate_version": "17.0",
            },
            {
                "name": "redis",
                "scope": "os",
                "installed_version": "7.2.1",
                "candidate_version": "7.4.0",
            },
        ]
        rules = [
            {"name": "docker-ce", "scope": "os", "reason": "Restarts containers"},
            {
                "name": "nodejs*",
                "scope": "os",
                "max_version": "22.99.99",
                "reason": "Pinned to Node 22 LTS",
            },
            {
                "name": "postgresql*",
                "scope": "os",
                "block_major_upgrade": True,
                "reason": "Major PG upgrade requires migration",
            },
            {
                "name": "redis",
                "scope": "os",
                "block_major_upgrade": True,
                "reason": "Major Redis upgrade check",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            proc, result = self._run_risky_eval(
                Path(tmp),
                candidates=candidates,
                rules=rules,
                action="warn",
                enforce=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            assert result is not None
            flagged_names = {item["name"] for item in result["flagged"]}
            self.assertEqual(flagged_names, {"docker-ce", "nodejs-next", "postgresql-16"})

    def test_fail_skip_warn_and_allow_override(self) -> None:
        candidates = [
            {
                "name": "docker-ce",
                "scope": "os",
                "installed_version": "27.0.1",
                "candidate_version": "27.1.0",
            }
        ]
        rules = [{"name": "docker-ce", "scope": "os", "reason": "Restarts containers"}]

        # action=fail blocks when enforce=True and override=False
        with tempfile.TemporaryDirectory() as tmp:
            proc, _ = self._run_risky_eval(
                Path(tmp),
                candidates=candidates,
                rules=rules,
                action="fail",
                enforce=True,
                allow_override=False,
            )
            self.assertNotEqual(proc.returncode, 0, "Expected risky gate action=fail to abort")
            self.assertIn("Risky update gate blocked", proc.stdout + proc.stderr)

        # maint_allow_risky_updates=True overrides action=fail
        with tempfile.TemporaryDirectory() as tmp:
            proc, result = self._run_risky_eval(
                Path(tmp),
                candidates=candidates,
                rules=rules,
                action="fail",
                enforce=True,
                allow_override=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            assert result is not None
            self.assertEqual(len(result["flagged"]), 1)

        # action=skip dynamically exempts matched package without failing
        with tempfile.TemporaryDirectory() as tmp:
            proc, result = self._run_risky_eval(
                Path(tmp),
                candidates=candidates,
                rules=rules,
                action="skip",
                enforce=True,
                allow_override=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            assert result is not None
            self.assertIn("docker-ce", result["effective_os_exempt"])

        # action=warn succeeds without failing or exempting
        with tempfile.TemporaryDirectory() as tmp:
            proc, result = self._run_risky_eval(
                Path(tmp),
                candidates=candidates,
                rules=rules,
                action="warn",
                enforce=True,
                allow_override=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            assert result is not None
            self.assertNotIn("docker-ce", result["effective_os_exempt"])


class TestGiteaRunnerLogic(unittest.TestCase):
    """Test Gitea runner safe-by-default skip, mutable tag refusal, and digest acceptance."""

    def _run_gitea_role(
        self,
        tmp_path: Path,
        role_vars: dict[str, Any],
        *,
        check_mode: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        inv = {
            "all": {
                "hosts": {
                    "ci-runner-01": {
                        "ansible_connection": "local",
                        "ansible_become": False,
                    }
                }
            }
        }
        plays = [
            {
                "name": "Test Gitea runner maintenance",
                "hosts": "ci-runner-01",
                "gather_facts": False,
                "tasks": [
                    {
                        "name": "Run gitea_runner_maintenance",
                        "ansible.builtin.include_role": {"name": "gitea_runner_maintenance"},
                        "vars": role_vars,
                    }
                ],
            }
        ]
        proc, _ = run_local_playbook(plays, inv, check_mode=check_mode, tmpdir=tmp_path)
        return proc

    def test_skipped_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_gitea_role(Path(tmp), {})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("changed=0", proc.stdout)

    def test_mutable_tag_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_gitea_role(
                Path(tmp),
                {
                    "maint_gitea_runner_enabled": True,
                    "maint_gitea_runner_maintenance": True,
                    "maint_gitea_runner_update_image": True,
                    "maint_gitea_runner_image": "docker.io/gitea/act_runner:latest",
                    "maint_gitea_runner_allow_undrained": True,
                },
                check_mode=True,
            )
            self.assertNotEqual(proc.returncode, 0, "Expected mutable :latest tag to be refused")
            self.assertIn("digest-pinned", proc.stdout + proc.stderr)

    def test_digest_pinned_image_accepted_in_check_mode(self) -> None:
        digest = "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_gitea_role(
                Path(tmp),
                {
                    "maint_gitea_runner_enabled": True,
                    "maint_gitea_runner_maintenance": True,
                    "maint_gitea_runner_update_image": True,
                    "maint_gitea_runner_image": f"docker.io/gitea/act_runner@sha256:{digest}",
                    "maint_gitea_runner_allow_undrained": True,
                },
                check_mode=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("[check mode] Skipping Gitea runner", proc.stdout)


class TestFlatcarLogic(unittest.TestCase):
    """Test Flatcar staging in --check mode and reboot refusal when no update is staged."""

    def _create_mock_update_engine(
        self,
        tmp_path: Path,
        *,
        status_op: str = "UPDATE_STATUS_IDLE",
    ) -> tuple[Path, Path]:
        bin_dir = tmp_path / "mock_bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        log_file = tmp_path / "update_engine_calls.jsonl"
        mock_bin = bin_dir / "update_engine_client"
        script = f"""#!/usr/bin/env python3
import json, sys
with open({str(log_file)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
if "-status" in sys.argv[1:]:
    print("LAST_CHECKED_TIME=0")
    print("PROGRESS=0.000000")
    print("CURRENT_OP={status_op}")
    print("NEW_VERSION=0.0.0")
    print("NEW_SIZE=0")
"""
        mock_bin.write_text(script, encoding="utf-8")
        mock_bin.chmod(mock_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return bin_dir, log_file

    def test_flatcar_staging_skipped_in_check_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir, log_file = self._create_mock_update_engine(
                tmp_path, status_op="UPDATE_STATUS_IDLE"
            )
            inv = {
                "all": {
                    "hosts": {
                        "flatcar-01": {
                            "ansible_connection": "local",
                            "ansible_become": False,
                        }
                    }
                }
            }
            plays = [
                {
                    "name": "Flatcar check-mode staging test",
                    "hosts": "flatcar-01",
                    "gather_facts": False,
                    "vars": {
                        "maint_effective_distro": "flatcar",
                        "maint_is_immutable": True,
                        "maint_stage_update": True,
                        "maint_apply_updates": False,
                        "maint_raw_mode": False,
                    },
                    "tasks": [
                        {
                            "name": "Run flatcar maintenance tasks",
                            "ansible.builtin.include_role": {
                                "name": "os_maintenance",
                                "tasks_from": "distros/flatcar.yml",
                            },
                        }
                    ],
                }
            ]
            proc, _ = run_local_playbook(
                plays,
                inv,
                check_mode=True,
                env_overrides={"PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"},
                tmpdir=tmp_path,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any("-status" in c for c in calls), f"Expected -status call: {calls}")
            self.assertFalse(
                any("-check_for_update" in c for c in calls),
                f"Expected -check_for_update to be skipped in --check mode, got: {calls}",
            )

    def test_flatcar_reboot_refused_when_no_update_staged(self) -> None:
        reboot_task_file = REPO_ROOT / "roles" / "reboot_and_verify" / "tasks" / "reboot.yml"
        self.assertTrue(
            reboot_task_file.is_file(),
            f"Missing required role task file: {reboot_task_file}",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inv = {
                "all": {
                    "hosts": {
                        "flatcar-01": {
                            "ansible_connection": "local",
                            "ansible_become": False,
                        }
                    }
                }
            }
            plays = [
                {
                    "name": "Flatcar unneeded reboot refusal test",
                    "hosts": "flatcar-01",
                    "gather_facts": False,
                    "vars": {
                        "maint_effective_distro": "flatcar",
                        "maint_is_immutable": True,
                        "maint_effective_is_lxc": False,
                        "maint_detected_control_node": False,
                        "maint_is_control_node_ancestor": False,
                        "maint_resolved_dependents": [],
                        "maint_reboot": True,
                        "maint_require_reboot_needed": True,
                        "maint_allow_unneeded_reboot": False,
                        "maint_reboot_required": False,
                        "maint_flatcar_status_raw": "CURRENT_OP=UPDATE_STATUS_IDLE",
                    },
                    "tasks": [
                        {
                            "name": "Run reboot_and_verify reboot tasks",
                            "ansible.builtin.include_role": {
                                "name": "reboot_and_verify",
                                "tasks_from": "reboot.yml",
                            },
                        }
                    ],
                }
            ]
            proc, _ = run_local_playbook(plays, inv, check_mode=True, tmpdir=tmp_path)
            self.assertNotEqual(
                proc.returncode,
                0,
                "Expected Flatcar reboot to be refused when no update is staged",
            )


class TestRebootPlaybookOptInGate(unittest.TestCase):
    """Ensure playbooks/reboot.yml fails fast when maint_reboot=true is omitted."""

    def test_reboot_playbook_refuses_without_opt_in_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inv_path = tmp_path / "hosts.yml"
            inv_path.write_text(
                dump_yaml_json(
                    {
                        "all": {
                            "hosts": {
                                "web-01": {
                                    "ansible_connection": "local",
                                    "ansible_become": False,
                                }
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["ANSIBLE_ROLES_PATH"] = str(REPO_ROOT / "roles")
            env["ANSIBLE_CONFIG"] = str(REPO_ROOT / "ansible.cfg")
            env["ANSIBLE_LOCAL_TEMP"] = str(tmp_path / ".ansible_tmp")
            proc = subprocess.run(
                [
                    ANSIBLE_PLAYBOOK or "ansible-playbook",
                    "-i",
                    str(inv_path),
                    "--connection=local",
                    "playbooks/reboot.yml",
                ],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0, "playbooks/reboot.yml must fail without maint_reboot=true")
            self.assertIn("maint_reboot=true", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
