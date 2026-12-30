from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_environment
import pick_names


class SkillTests(unittest.TestCase):
    def test_explicit_invocation_only(self):
        metadata = (ROOT / "agents/openai.yaml").read_text(encoding="utf-8")
        policies = re.findall(r"^policy:\s*\n((?: +.*\n?)+)", metadata, re.MULTILINE)
        self.assertEqual(len(policies), 1)
        settings = re.findall(r"^  allow_implicit_invocation: *(\S+)", policies[0], re.MULTILINE)
        self.assertEqual(settings, ["false"])


class NameTests(unittest.TestCase):
    def test_pool_matches_tool_name_contract(self):
        # Keep the approved scientists independent of the implementation so
        # a syntactically valid role such as "reviewer" cannot enter the pool.
        approved = (
            "newton", "einstein", "maxwell", "galileo", "planck", "bohr", "dirac",
            "heisenberg", "schrodinger", "faraday", "rutherford", "fermi", "feynman",
            "yang", "cavendish", "lorentz", "curie", "leibniz", "euler", "gauss",
            "riemann", "tesla", "turing", "snow", "amdahl", "hopper", "zeller",
        )
        self.assertCountEqual(pick_names.NAMES, approved)
        for name in pick_names.NAMES:
            self.assertRegex(name, r"^[a-z]+$")

    def test_random_sample_receives_available_pool_and_controls_result(self):
        available = [name for name in pick_names.NAMES if name not in {"curie", "newton"}]
        with mock.patch.object(pick_names.secrets, "SystemRandom") as random:
            random.return_value.sample.return_value = ["turing", "bohr"]
            result = pick_names.pick_names(2, ["curie", "newton", "curie", "unknown"])
        random.assert_called_once_with()
        random.return_value.sample.assert_called_once_with(available, 2)
        self.assertEqual(result, ["turing", "bohr"])

    def test_reservations_across_waves_retry_and_exhaustion(self):
        occupied = ["curie"]
        first_wave = pick_names.pick_names(2, occupied)
        reserved = occupied + first_wave  # Keep both names even if one agent failed.
        replacement = pick_names.pick_names(1, reserved)
        reserved += replacement
        final_wave = pick_names.pick_names(len(pick_names.NAMES) - len(reserved), reserved)
        reserved += final_wave
        self.assertCountEqual(reserved, pick_names.NAMES)
        with self.assertRaisesRegex(ValueError, "only 0 names available"):
            pick_names.pick_names(1, reserved)

    def test_full_pool_unique(self):
        self.assertCountEqual(pick_names.pick_names(len(pick_names.NAMES)), pick_names.NAMES)

    def test_excluded_names_cannot_be_selected(self):
        excluded = pick_names.NAMES[:3]
        result = pick_names.pick_names(len(pick_names.NAMES) - 3, excluded)
        self.assertTrue(set(result).isdisjoint(excluded))
        self.assertEqual(len(result), len(set(result)))

    def test_repeated_and_unknown_exclusions(self):
        self.assertNotIn("curie", pick_names.pick_names(3, ["curie", "curie", "unknown"]))

    def test_invalid_counts_and_exhaustion(self):
        for count, exclusions in ((0, []), (-1, []), (len(pick_names.NAMES) + 1, []), (1, pick_names.NAMES)):
            with self.subTest(count=count), self.assertRaises(ValueError):
                pick_names.pick_names(count, exclusions)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/pick_names.py"), *args],
            check=False, text=True, capture_output=True,
        )

    def test_cli_json(self):
        result = self.cli("--count", "2", "--exclude", "curie", "--exclude", "newton")
        self.assertEqual(result.returncode, 0, result.stderr)
        names = json.loads(result.stdout)
        self.assertEqual(len(set(names)), 2)
        self.assertTrue(set(names).isdisjoint({"curie", "newton"}))
        self.assertEqual(result.stderr, "")

    def test_cli_bad_input(self):
        for args in (("--count", "0"), ("--count", "100"), ("--count", "bad"), ()):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("error", result.stderr)

    def test_fresh_copy_path_with_spaces_and_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / "new user" / "dispatch-scientist-subagents"
            install.mkdir(parents=True)
            for relative in ("SKILL.md", "agents", "scripts", "references", "README.md"):
                source = ROOT / relative
                if source.is_dir():
                    shutil.copytree(source, install / relative, ignore=shutil.ignore_patterns("__pycache__"))
                else:
                    shutil.copy2(source, install / relative)
            result = subprocess.run(
                [sys.executable, str(install / "scripts/pick_names.py"), "--count", "2"],
                cwd=directory, check=False, text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(set(json.loads(result.stdout))), 2)


@unittest.skipUnless(sys.version_info >= (3, 11), "Run environment tests with Python 3.11+")
class EnvironmentTests(unittest.TestCase):
    FLAGS = "multi_agent stable true\nmulti_agent_v2 stable true"

    def test_feature_output_supports_multiword_status(self):
        result = check_environment.inspect_features(
            "multi_agent stable true\nmulti_agent_v2 under development false\ninvalid\n"
        )
        self.assertEqual(result, {"multi_agent": True, "multi_agent_v2": False})

    def run_check(self, config="", features=FLAGS, *, args=(), executable="codex", version="codex-cli 0.180.0"):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory, "config.toml")
            if config is not None:
                config_path.write_text(config, encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"CODEX_HOME": directory}),
                mock.patch.object(shutil, "which", return_value=executable) as lookup,
                mock.patch.object(check_environment, "run_cli", side_effect=[version, features]) as cli,
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(output),
            ):
                result = check_environment.main(args)
            if args:
                lookup.assert_called_once_with(args[1])
            if config is None:
                self.assertFalse(config_path.exists())
            else:
                self.assertEqual(config_path.read_text(encoding="utf-8"), config)
            if result == 0:
                self.assertEqual(cli.call_args_list, [
                    mock.call(executable, "--version"),
                    mock.call(executable, "features", "list"),
                ])
            return result, output.getvalue()

    def test_feature_flags_are_diagnostic_only(self):
        for features, warning in (
            ("multi_agent deprecated true\nmulti_agent_v2 stable false", "multi_agent_v2 disabled"),
            ("multi_agent stable true", "multi_agent_v2 not listed"),
            ("multi_agent deprecated false\nmulti_agent_v2 stable true", "multi_agent disabled"),
            ("multi_agent_v2 stable true", "multi_agent not listed"),
            ("", "multi_agent_v2 not listed"),
        ):
            with self.subTest(features=features):
                code, output = self.run_check("", features)
                self.assertEqual(code, 0, output)
                self.assertIn(f"WARN: {warning}", output)
                self.assertNotIn("features enable", output)
                self.assertIn("spawn_agent", output)
                self.assertIn("task_name", output)

    def test_enabled_flags_and_valid_config_pass_static_checks(self):
        config = "[agents]\nenabled = true\nmax_concurrent_threads_per_session = 3\n"
        code, output = self.run_check(config)
        self.assertEqual(code, 0)
        self.assertIn("do not inspect live model tools", output)
        self.assertIn("task_name", output)
        self.assertNotIn("WARN:", output)

    def test_disabled_agents_and_insufficient_slots_fail(self):
        for setting in ("enabled=false", "max_concurrent_threads_per_session=1", "max_threads=1"):
            with self.subTest(setting=setting):
                code, output = self.run_check(f"[agents]\n{setting}")
                self.assertEqual(code, 1, output)
                self.assertIn("MISSING:", output)

    def test_conflicting_local_settings_need_runtime_verification(self):
        for override in ("[features]\nmulti_agent_v2=true", "[features.multi_agent_v2]\nenabled=true"):
            with self.subTest(override=override):
                code, output = self.run_check(f"[agents]\nenabled=false\n{override}", features="")
                self.assertEqual(code, 0, output)
                self.assertIn("WARN: conflicting", output)
                self.assertIn("task_name", output)

    def test_current_limit_takes_precedence_over_legacy_alias(self):
        for current, legacy, expected in ((2, 1, 0), (1, 3, 1)):
            with self.subTest(current=current):
                config = f"[agents]\nmax_threads={legacy}\nmax_concurrent_threads_per_session={current}"
                code, output = self.run_check(config)
                self.assertEqual(code, expected, output)

    def test_name_rules_do_not_depend_on_working_directory(self):
        with tempfile.TemporaryDirectory() as other:
            for cwd in (ROOT, other):
                for name, expected in (("other-skill", 0), ("dispatch-scientist-subagents", 1),
                                       (" dispatch-scientist-subagents ", 1)):
                    with self.subTest(cwd=cwd, name=name), contextlib.chdir(cwd):
                        config = f'[[skills.config]]\nname="{name}"\nenabled=false'
                        code, output = self.run_check(config)
                        self.assertEqual(code, expected, output)

    def test_last_matching_name_or_path_rule_wins(self):
        name = 'name="dispatch-scientist-subagents"'
        path = f'path={json.dumps(str(ROOT / "SKILL.md"))}'
        other = f'path={json.dumps(str(ROOT / "elsewhere" / "SKILL.md"))}'
        for first, last in ((name, path), (path, name)):
            for enabled, expected in ((True, 0), (False, 1)):
                with self.subTest(first=first, enabled=enabled):
                    config = "".join(
                        f"[[skills.config]]\n{selector}\nenabled={str(value).lower()}\n"
                        for selector, value in ((first, not enabled), (last, enabled), (other, not enabled))
                    )
                    code, output = self.run_check(config)
                    self.assertEqual(code, expected, output)

    def test_ignored_selectors_do_not_override_valid_rules(self):
        name = 'name="dispatch-scientist-subagents"'
        path = f'path={json.dumps(str(ROOT / "SKILL.md"))}'
        for selector in ("", 'name=" "', 'path=""', f"{name}\n{path}"):
            with self.subTest(selector=selector):
                config = f"[[skills.config]]\n{name}\nenabled=false\n[[skills.config]]\n{selector}\nenabled=true"
                code, output = self.run_check(config)
                self.assertEqual(code, 1, output)
                self.assertIn("WARN:", output)

    def test_relative_skill_path_uses_config_directory(self):
        rule = {"path": "skills/scientists/SKILL.md", "enabled": False}
        home = ROOT / "example-home"
        skill = (home / rule["path"]).resolve()
        self.assertFalse(check_environment.skill_enabled([rule], skill, home))
        self.assertTrue(check_environment.skill_enabled([rule], skill, ROOT))

    def test_invalid_config_is_sanitized_and_returns_two(self):
        for config in (
            'bad = "confidential',
            'agents = "confidential"',
            'features = "confidential"',
            '[features.multi_agent_v2]\nenabled = "confidential"',
            '[agents]\nenabled = "confidential"',
            '[agents]\nmax_threads = true',
            '[agents]\nmax_threads = 0',
            '[agents]\nmax_concurrent_threads_per_session = "confidential"',
            'skills = "confidential"',
            '[skills]\nconfig = "confidential"',
            '[skills]\nconfig = ["confidential"]',
            '[[skills.config]]\nname = 42\nenabled = false',
            '[[skills.config]]\npath = 42\nenabled = false',
            '[[skills.config]]\nname = "confidential"\nenabled = "false"',
            '[[skills.config]]\nname = "confidential"',
        ):
            with self.subTest(config=config):
                code, output = self.run_check(config)
                self.assertEqual(code, 2, output)
                self.assertIn("ERROR:", output)
                self.assertNotIn("confidential", output)
                self.assertNotIn("Traceback", output)

    def test_no_cli_is_incomplete_not_a_missing_capability(self):
        code, output = self.run_check(None, executable=None)
        self.assertEqual(code, 2, output)
        self.assertIn("INCOMPLETE:", output)
        self.assertIn("--codex-bin", output)
        self.assertIn("task_name", output)
        self.assertNotIn("MISSING:", output)

    def test_cli_override_with_spaces_takes_precedence(self):
        executable = str(ROOT / "test client" / "codex")
        code, output = self.run_check(None, args=["--codex-bin", executable], executable=executable)
        self.assertEqual(code, 0, output)

    def test_invalid_override_does_not_fall_back_to_path(self):
        code, output = self.run_check(None, args=["--codex-bin", "absent"], executable=None)
        self.assertEqual(code, 2, output)
        self.assertIn("INCOMPLETE:", output)

    def test_older_macos_python_forwards_cli_arguments_and_exit_code(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(Path, "home", return_value=Path(directory)),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(sys, "version_info", (3, 9, 6)),
            mock.patch.object(subprocess, "run") as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            python = Path(directory) / check_environment.MAC_PYTHON
            python.parent.mkdir(parents=True)
            python.touch(mode=0o700)
            args = ["--codex-bin", "test client/codex"]
            run.return_value.returncode = 2
            self.assertEqual(check_environment.main(args), 2)
            run.assert_called_once()
            command = run.call_args.args[0]
            self.assertEqual(command[0], str(python))
            self.assertEqual(command[-3:], [str(ROOT / "scripts/check_environment.py"), *args])

    def test_older_python_never_relaunches_itself(self):
        with (
            mock.patch.object(sys, "version_info", (3, 9, 6)),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(check_environment, "MAC_PYTHON", Path(sys.executable)),
            mock.patch.object(subprocess, "run") as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(check_environment.main(), 1)
            self.assertIn("Python 3.11+", output.getvalue())
            run.assert_not_called()

    def test_cli_failure_does_not_expose_diagnostics(self):
        code, output = self.run_check(version="")
        self.assertEqual(code, 2, output)
        self.assertIn("codex --version", output)
        for error in (OSError("confidential"), subprocess.TimeoutExpired("confidential", 30)):
            with self.subTest(error=type(error)):
                code, output = self.run_check(features=error)
                self.assertEqual(code, 2, output)
                self.assertIn("ERROR:", output)
                self.assertNotIn("confidential", output)
        failed = subprocess.CompletedProcess(["codex"], 1, "confidential", "confidential")
        with mock.patch.object(subprocess, "run", return_value=failed), self.assertRaises(RuntimeError) as caught:
            check_environment.run_cli("codex", "features", "list")
        self.assertNotIn("confidential", str(caught.exception))

    def test_successful_cli_does_not_echo_extra_output(self):
        version = "confidential\ncodex-cli 0.180.0-alpha.5.1\nconfidential"
        code, output = self.run_check(features="confidential stable true", version=version)
        self.assertEqual(code, 0, output)
        self.assertIn("codex-cli 0.180.0-alpha.5.1", output)
        self.assertNotIn("confidential", output)

    def test_incomplete_or_invalid_planning_package(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / "skill with spaces"
            required = ("scripts/pick_names.py", "scripts/plan_dispatch.py", "scripts/review_state.py", "references/scientists.json")
            for relative in ("SKILL.md", "README.md", "agents/openai.yaml", "scripts/check_environment.py", *required):
                (install / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, install / relative)

            def inspect():
                return subprocess.run(
                    [sys.executable, "-I", str(install / "scripts/check_environment.py")],
                    cwd=directory, env=dict(os.environ, CODEX_HOME=directory, PATH=""),
                    check=False, text=True, capture_output=True,
                )

            for missing in required:
                with self.subTest(missing=missing):
                    (install / missing).unlink()
                    result = inspect()
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(f"MISSING: {missing}", result.stdout)
                    self.assertEqual(result.stderr, "")
                    shutil.copy2(ROOT / missing, install / missing)
            (install / "references/scientists.json").write_text('{"curie": "confidential"}', encoding="utf-8")
            result = inspect()
            self.assertEqual(result.returncode, 2)
            self.assertIn("references/scientists.json", result.stderr)
            self.assertNotIn("confidential", result.stderr)
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
