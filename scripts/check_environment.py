#!/usr/bin/env python3
"""Read-only checks for installing Scientist Subagents in local Codex."""
from __future__ import annotations

import argparse
import os
import re
import runpy
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

SKILL_NAME = "dispatch-scientist-subagents"
MAC_PYTHON = Path(".cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3")


class CheckError(RuntimeError):
    """Safe to display. Never include configuration values or subprocess output."""


def run_cli(executable: str, *args: str) -> str:
    result = subprocess.run(
        [executable, *args], check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=30,
    )
    if result.returncode:
        # Do not echo arbitrary configuration diagnostics, which can contain secrets.
        raise CheckError(f"codex {' '.join(args)} failed (exit {result.returncode})")
    return result.stdout.strip()


def inspect_features(output: str) -> dict[str, bool]:
    features = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[-1] in ("true", "false"):
            features[parts[0]] = parts[-1] == "true"
    return features


def check_package(root: Path) -> bool:
    missing = False
    for relative in (
        "SKILL.md", "agents/openai.yaml", "scripts/pick_names.py", "scripts/plan_dispatch.py", "scripts/review_state.py",
        "references/scientists.json", "README.md",
    ):
        exists = (root / relative).is_file()
        print(f"{'OK' if exists else 'MISSING'}: {relative}")
        missing |= not exists
    if missing:
        return False

    # Load the exact helper next to this checker, even in an isolated interpreter.
    helper = runpy.run_path(str(root / "scripts/pick_names.py"))
    pool = helper["NAMES"]
    names = helper["pick_names"](len(pool))
    if (
        not names or len(names) != len(pool) or len(set(names)) != len(pool)
        or set(names) != set(pool)
        or not all(isinstance(n, str) and re.fullmatch("[a-z]+", n) for n in names)
    ):
        raise CheckError("name helper returned an invalid pool")
    print(f"OK: Python {sys.version.split()[0]}, name helper ({len(names)} unique names)")
    try:
        profiles = helper["load_profiles"]()
    except ValueError:
        raise CheckError("invalid scientist profiles in references/scientists.json") from None
    print(f"OK: {len(profiles)}/{len(pool)} scientist profiles, {len(helper['methods'](profiles))} evidence checks")
    return True


def skill_enabled(rules: list, skill_path: Path, config_dir: Path) -> bool:
    enabled = True
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("enabled"), bool):
            raise CheckError("each [[skills.config]] entry must include a boolean enabled field")
        selectors = [rule[key] for key in ("name", "path") if key in rule]
        if any(not isinstance(value, str) for value in selectors):
            raise CheckError("skill selectors must be strings")
        if len(selectors) != 1 or not selectors[0].strip():
            print("WARN: ignoring a [[skills.config]] rule without exactly one nonempty name or path")
            continue
        if "name" in rule:
            matches = rule["name"].strip() == SKILL_NAME
        else:
            # Relative paths are resolved from config.toml, never the caller's cwd.
            path = config_dir / Path(rule["path"]).expanduser()
            matches = path.resolve() == skill_path
        if matches:
            enabled = rule["enabled"]  # Last matching name or path wins.
    return enabled


def check_config(root: Path) -> bool:
    import tomllib

    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    try:
        config = tomllib.loads((home / "config.toml").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return True

    agents = config.get("agents", {})
    skills = config.get("skills", {})
    features = config.get("features", {})
    if not all(isinstance(table, dict) for table in (agents, skills, features)):
        raise CheckError("agents, skills and features must be TOML tables")
    enabled = agents.get("enabled", True)
    limit = agents.get("max_concurrent_threads_per_session", agents.get("max_threads"))
    rules = skills.get("config", [])
    if not isinstance(enabled, bool):
        raise CheckError("agents.enabled must be a boolean")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise CheckError("agent concurrency must be a positive integer")
    if not isinstance(rules, list):
        raise CheckError("skills.config must be an array of tables")

    # A local V2 opt-in can override agents.enabled in Codex 0.180.0.
    # Never infer this override from a different CLI's feature listing.
    v2 = features.get("multi_agent_v2")
    v2_enabled = v2.get("enabled") if isinstance(v2, dict) else v2
    if v2_enabled is not None and not isinstance(v2_enabled, bool):
        raise CheckError("the multi_agent_v2 enabled setting must be a boolean")
    missing = False
    if not enabled and v2_enabled is True:
        print("WARN: conflicting agents.enabled and multi_agent_v2 settings. Check the current session.")
    elif not enabled:
        print("MISSING: [agents] enabled = false in config.toml")
        missing = True
    if limit == 1:
        print("MISSING: agent concurrency is below two. Independent parallel work needs two slots.")
        missing = True
    if not skill_enabled(rules, (root / "SKILL.md").resolve(), home):
        print("MISSING: this skill is disabled in [[skills.config]]")
        missing = True
    return not missing


def check_cli(codex_bin: str | None) -> bool:
    if codex_bin is not None:
        executable = shutil.which(os.path.expanduser(codex_bin))
    else:
        executable = shutil.which("codex.cmd") if os.name == "nt" else None
        executable = executable or shutil.which("codex")
    if not executable:
        print("INCOMPLETE: cannot find the Codex CLI. Supply --codex-bin PATH to check it.")
        return False

    version = run_cli(executable, "--version")
    if not version:
        raise CheckError("codex --version returned no output")
    # A wrapper may mix diagnostic output into stdout, even on success.
    match = re.search(r"(?m)^codex(?:-cli)? v?\d+\.\d+\.\d+(?:[.+-][a-zA-Z0-9]+)*$", version)
    print(f"OK: {match[0] if match else 'Codex CLI responded to --version'}")
    # A separate CLI cannot tell us which tools the current session exposes.
    features = inspect_features(run_cli(executable, "features", "list"))
    for name in ("multi_agent", "multi_agent_v2"):
        if features.get(name):
            print(f"OK: {name} enabled")
        elif name in features:
            print(f"WARN: {name} disabled in this CLI")
        else:
            print(f"WARN: {name} not listed by this CLI")
    return True


def retry_with_newer_python(arguments: Sequence[str]) -> int:
    if sys.platform == "darwin":
        python = Path.home() / MAC_PYTHON
        if python.is_file() and os.access(python, os.X_OK) and not python.samefile(sys.executable):
            print("INFO: system Python is older than 3.11. Using the Codex runtime on macOS.", flush=True)
            return subprocess.run(
                [str(python), "-I", "-B", str(Path(__file__).resolve()), *arguments],
                check=False, timeout=75,
            ).returncode
    print("MISSING: run this checker with Python 3.11+ for TOML support. See README.md.")
    print("Planning and name selection support Python 3.10+.")
    return 1


def main(arguments: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-bin", metavar="PATH", help="use this Codex CLI instead of PATH discovery")
    args = parser.parse_args(arguments)
    stage = "Python runtime"
    try:
        if sys.version_info < (3, 11):
            return retry_with_newer_python(arguments)
        stage = "skill installation"
        root = Path(__file__).resolve().parent.parent
        if not check_package(root):
            return 1
        stage = "config.toml"
        if not check_config(root):
            return 1
        stage = "Codex CLI"
        complete = check_cli(args.codex_bin)
    except (
        OSError, ImportError, SyntaxError, LookupError, AttributeError, NameError,
        TypeError, ValueError, RuntimeError, subprocess.SubprocessError,
    ) as error:
        # At the CLI boundary, keep arbitrary parser and helper exceptions private.
        reason = str(error) if isinstance(error, CheckError) else type(error).__name__
        print(f"ERROR: could not check {stage} ({reason}).", file=sys.stderr)
        return 2

    print("NEXT: Before dispatch, verify the current session provides spawn_agent with task_name and message")
    print("and native tools to list, message, wait for and stop or interrupt agents. See README.md.")
    print("These checks do not inspect live model tools or prove desktop sidebar behavior.")
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
