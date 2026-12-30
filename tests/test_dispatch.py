from __future__ import annotations

import copy
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

CATALOG_PATH = ROOT / "references/scientists.json"
CATALOG = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
PROFILES = {k: v for k, v in pick_names.load_profiles().items() if k in {"turing", "curie", "feynman"}}


def task(key, **changes):
    return {
        "id": key,
        "role": "Reviewer",
        "objective": f"Review {key}",
        "reads": [f"inputs/{key}"],
        "deliverable": f"Findings for {key}",
        "verify": "Cite a reproducer.",
        **changes,
    }


def wave(*tasks, **fields):
    return plan_dispatch.plan_wave({"tasks": list(tasks), "agents": [], "free_slots": 2, **fields}, PROFILES)


def assignments(plan):
    return {item["id"]: item["spawn_agent"] for item in plan["assignments"]}


class ProfileTests(unittest.TestCase):
    def test_compatible_partial_profiles_and_neutral_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            path.write_text(json.dumps({"curie": CATALOG["curie"]}), encoding="utf-8")
            profiles = pick_names.load_profiles(path)
            pool = pick_names.assign_names(["unlisted"] * len(pick_names.NAMES), profiles)
            self.assertCountEqual(pool, pick_names.NAMES)

    def test_profiles_cannot_add_names_or_duplicate_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            for data in ("[]", '{"reviewer":{}}', '{"curie":{},"curie":{}}', '{"curie":false}'):
                with self.subTest(data=data), self.assertRaises(ValueError):
                    path.write_text(data, encoding="utf-8")
                    pick_names.load_profiles(path)

    def test_each_specialty_needs_a_complete_historical_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            for target, changes in (
                ("profile", {"name": ""}),
                ("profile", {"work": []}),
                ("profile", {"personality": 42}),
                ("profile", {"writes": ["src"]}),
                ("work", {"field": " "}),
                ("work", {"source": "not-a-link"}),
                ("work", {"achievement": ""}),
                ("work", {"method": ""}),
                ("work", {"tags": "testing"}),
                ("work", {"tags": ["bad tag"]}),
                ("work", {"tags": ["a", "a"]}),
            ):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    entry = copy.deepcopy(CATALOG["curie"])
                    (entry if target == "profile" else entry["work"][0]).update(changes)
                    path.write_text(json.dumps({"curie": entry}), encoding="utf-8")
                    pick_names.load_profiles(path)

    def test_each_tag_uses_its_own_evidence_and_method(self):
        for name, profile in pick_names.load_profiles().items():
            for tag, record in profile["specialties"].items():
                with self.subTest(name=name, tag=tag):
                    snapshot = {
                        "tasks": [task("test", specialty=tag), task("control")],
                        "free_slots": 2,
                        "agents": [],
                    }
                    plan = plan_dispatch.plan_wave(snapshot, {name: profile})
                    job = plan["assignments"][0]
                    self.assertEqual(job["spawn_agent"]["task_name"], name)
                    self.assertEqual(job["matched_specialty"], tag)
                    self.assertEqual(job["basis"]["scientist"], profile["name"])
                    self.assertEqual(job["basis"]["source"], record["source"])
                    self.assertEqual(job["basis"]["achievement"], record["achievement"])
                    self.assertIn(record["method"], job["spawn_agent"]["message"])
                    self.assertNotIn(record["source"], job["spawn_agent"]["message"])
        generic = wave(task("generic"), task("other"))["assignments"][0]
        self.assertIsNone(generic["basis"])
        self.assertNotIn("Suggested method", generic["spawn_agent"]["message"])

    def test_exact_specialty_wins_over_general_work_and_random_ties(self):
        names = ("newton", "curie", "feynman")
        with (
            mock.patch.object(pick_names, "NAMES", names),
            mock.patch.object(pick_names.secrets, "SystemRandom") as random,
        ):
            sample = random.return_value.sample
            sample.side_effect = [list(names), list(reversed(names)), ["curie", "feynman", "newton"]]
            self.assertEqual(pick_names.assign_names(["anomaly-analysis"], PROFILES), ["curie"])
            self.assertEqual(pick_names.assign_names(["anomaly-analysis"], PROFILES), ["feynman"])
            result = pick_names.assign_names([None, "anomaly-analysis", "testing"], PROFILES)
            self.assertEqual(result, ["newton", "feynman", "curie"])
            self.assertEqual(sample.call_args_list, [mock.call(list(names), 3)] * 3)

    def test_equally_qualified_requests_share_a_scarce_specialist(self):
        with mock.patch.object(pick_names.secrets, "SystemRandom") as random:
            sample = random.return_value.sample
            sample.side_effect = lambda pool, count: pool[:count]
            first = pick_names.assign_names(["testing", "testing"], PROFILES)
            random.return_value.shuffle.side_effect = lambda tasks: tasks.reverse()
            second = pick_names.assign_names(["testing", "testing"], PROFILES)
            self.assertEqual(first, ["curie", "newton"])
            self.assertEqual(second, ["newton", "curie"])

    def test_maximum_specialty_coverage_for_every_three_by_three_case(self):
        names = ("turing", "curie", "euler")
        tags = ("a", "b", "c")
        with mock.patch.object(pick_names, "NAMES", names):
            for mask in range(1 << 9):
                profiles = {
                    name: {"specialties": [tag for j, tag in enumerate(tags) if mask & (1 << (i * 3 + j))]}
                    for i, name in enumerate(names)
                }

                def score(order, entries=profiles):
                    return sum(tag in entries[name]["specialties"] for tag, name in zip(tags, order))

                result = pick_names.assign_names(tags, profiles)
                self.assertCountEqual(result, names)
                self.assertEqual(score(result), max(map(score, itertools.permutations(names))), mask)


class DispatchTests(unittest.TestCase):
    def test_native_payload_and_verified_handoffs(self):
        plan = wave(
            task("spec"),
            task("other"),
            task(
                "api",
                role="API designer",
                specialty="state-machines",
                needs=["spec"],
                writes=["src/api.py"],
                constraints="Keep the public API stable.",
            ),
            verified={"spec": "Accepted contract v2", "other": "Unrelated details"},
            running={},
            free_slots=2,
        )
        self.assertEqual(plan["action"], "primary")
        plan = wave(
            task("spec"),
            task("other"),
            task("audit"),
            task(
                "api",
                role="API designer",
                specialty="state-machines",
                needs=["spec"],
                writes=["src/api.py"],
                constraints="Keep the public API stable.",
            ),
            verified={"spec": "Accepted contract v2", "other": "Unrelated details"},
            constraints="Report to the parent.",
        )
        jobs = assignments(plan)
        self.assertEqual(set(jobs["api"]), {"task_name", "message"})
        self.assertEqual(jobs["api"]["task_name"], "turing")
        for part in (
            "Professional role: API designer",
            "Objective: Review api",
            "Scope:",
            "inputs/api",
            "Constraints:",
            "Edit only src/api.py",
            "Keep the public API stable.",
            "Report to the parent.",
            "Verified input (spec): Accepted contract v2",
            "Deliverable:",
            "Verification:",
            PROFILES["turing"]["personality"],
        ):
            self.assertIn(part, jobs["api"]["message"])
        self.assertNotIn("Unrelated details", jobs["api"]["message"])
        self.assertIn("Read-only", jobs["audit"]["message"])
        self.assertNotIn(PROFILES["turing"]["personality"], jobs["audit"]["message"])

    def test_reserve_existing_workers_even_before_first_wave(self):
        agents = [{"agent_name": "/root/curie/bohr", "agent_status": "running"}, "/root/turing"]
        with mock.patch.object(pick_names.secrets, "SystemRandom") as random:
            sample = random.return_value.sample
            sample.side_effect = lambda pool, count: pool[:count]
            plan = wave(task("a", specialty="state-machines"), task("b"), agents=agents, reserved={"euler": None})
            excluded = {"curie", "bohr", "turing", "euler"}
            pool = [name for name in pick_names.NAMES if name not in excluded]
            sample.assert_called_once_with(pool, len(pool))
            self.assertEqual(set(plan["reserved"]), excluded | set(pool[:2]))
            self.assertIsNone(plan["assignments"][0]["matched_specialty"])

    def test_capacity_is_remaining_slots_not_total_and_longer_chain_goes_first(self):
        tasks = [task("loose"), task("base"), task("client", needs=["base"]), task("docs", needs=["client"])]
        first = wave(*tasks, agents=["/root/euler"], free_slots=1)
        self.assertEqual(list(assignments(first)), ["base"])
        self.assertEqual(first["deferred"]["loose"]["reason"], "capacity")
        self.assertEqual(first["deferred"]["client"]["tasks"], ["base"])
        self.assertEqual(first["deferred"]["docs"]["tasks"], ["client"])

    def test_refresh_with_running_worker_fills_a_newly_available_slot(self):
        tasks = [task("api"), task("guide"), task("tests", needs=["api"])]
        first = wave(*tasks)
        issued = assignments(first)
        self.assertEqual(set(issued), {"api", "guide"})
        second = wave(
            *tasks,
            free_slots=1,
            running={"guide": "/root/" + issued["guide"]["task_name"]},
            reserved=first["reserved"],
            verified={"api": "New input is optional."},
        )
        self.assertEqual(list(assignments(second)), ["tests"])
        self.assertNotIn(assignments(second)["tests"]["task_name"], first["reserved"])
        self.assertIn("New input is optional.", assignments(second)["tests"]["message"])

    def test_returned_work_cannot_be_reissued_or_unlock_its_dependents_before_review(self):
        tasks = [task("a"), task("b"), task("downstream", needs=["a"]), task("extra")]
        first = wave(*tasks)
        issued = assignments(first)
        a = issued["a"]["task_name"]
        b = issued["b"]["task_name"]
        native = [{"agent_name": f"/root/{a}", "agent_status": {"completed": "not checked"}}, f"/root/{b}"]
        second = wave(*tasks, reserved=first["reserved"], running={"b": b}, agents=native, free_slots=1)
        self.assertEqual(list(assignments(second)), ["extra"])
        self.assertEqual(second["awaiting_review"], {"a": a})
        self.assertEqual(second["deferred"]["downstream"]["reason"], "dependencies")
        third = wave(*tasks, reserved=second["reserved"], verified={"b": "ok", "extra": "ok"})
        self.assertEqual(third["action"], "review")
        self.assertEqual(third["assignments"], [])
        self.assertEqual(third["awaiting_review"], {"a": a})
        approved = wave(*tasks, reserved=third["reserved"], verified={"a": "ok", "b": "ok", "extra": "ok"})
        self.assertEqual(approved["primary"], "downstream")
        self.assertIsNone(approved["reserved"][a])
        self.assertFalse(approved["awaiting_review"])

    def test_unverified_writer_retains_its_output_even_if_worker_disappears(self):
        tasks = [task("a", writes=["src"]), task("b"), task("c", reads=["src/new.py"])]
        first = wave(*tasks)
        review = wave(*tasks, reserved=first["reserved"], verified={"b": "done"})
        self.assertEqual(review["action"], "review")
        self.assertEqual(review["deferred"]["c"], {"reason": "ownership", "tasks": ["a"]})

    def test_stopped_worker_releases_its_reads_but_keeps_possible_writes(self):
        tasks = [
            task("scan", reads=["."], writes=["draft"]),
            task("edit", writes=["src/main.py"]),
            task("docs", writes=["docs"]),
            task("inspect", reads=["draft"]),
        ]
        stopped = wave(*tasks, failed={"scan": "/root/bohr"})
        self.assertEqual(set(assignments(stopped)), {"edit", "docs"})
        self.assertEqual(stopped["deferred"]["inspect"]["reason"], "ownership")
        self.assertIsNone(stopped["reserved"]["bohr"])
        active = wave(*tasks, running={"scan": "/root/bohr"})
        self.assertEqual(active["action"], "wait")
        self.assertEqual(active["assignments"], [])

    def test_serial_gate_then_parallel_then_primary_integration(self):
        tasks = [
            task("gate"),
            task("api", needs=["gate"]),
            task("ui", needs=["gate"]),
            task("smoke", needs=["api", "ui"]),
        ]
        self.assertEqual(wave(*tasks)["primary"], "gate")
        verified = {"gate": "API frozen"}
        self.assertEqual(set(assignments(wave(*tasks, verified=verified))), {"api", "ui"})
        verified.update(api="API tested", ui="UI tested")
        self.assertEqual(wave(*tasks, verified=verified)["primary"], "smoke")
        verified["smoke"] = "Combined test passed"
        self.assertEqual(wave(*tasks, verified=verified)["action"], "complete")

    def test_no_sampling_for_wait_or_serial_work(self):
        with mock.patch.object(pick_names, "assign_names") as draw:
            self.assertEqual(wave(task("a"), task("b"), free_slots=0)["action"], "wait")
            self.assertEqual(wave(task("a"), free_slots=0)["primary"], "a")
            self.assertEqual(wave(task("a"), task("b", needs=["a"]))["action"], "primary")
            pending = wave(task("a"), task("b", needs=["a"]), running={"a": "/root/curie"})
            self.assertEqual(pending["action"], "wait")
            self.assertEqual(pending["reserved"], {"curie": "a"})
            draw.assert_not_called()

    def test_directory_overlap_and_shared_read_access(self):
        for writing, reading in (
            ("src", "src/component/file.py"),
            ("src/module.py", "src"),
            ("a/b", "A\\B"),
            ("./src//a.py", "src/a.py"),
            (".", "file"),
            ("caf\u00e9", "cafe\u0301/notes"),
        ):
            with self.subTest(writing=writing, reading=reading):
                result = wave(task("writer", writes=[writing]), task("reader", reads=[reading]))
                self.assertEqual(result["action"], "primary")
                self.assertEqual(next(iter(result["deferred"].values()))["reason"], "ownership")
        self.assertEqual(wave(task("a", writes=["src"]), task("b", writes=["src/app"]))["action"], "primary")
        self.assertEqual(wave(task("a", writes=["src"]), task("b", writes=["src2"]))["action"], "dispatch")
        self.assertEqual(wave(task("a", reads=["."]), task("b", reads=["."]))["action"], "dispatch")

    def test_broad_reader_cannot_serialize_two_independent_writers(self):
        plan = wave(task("all", reads=["."]), task("a", writes=["one"]), task("b", writes=["two"]))
        self.assertEqual(set(assignments(plan)), {"a", "b"})
        self.assertCountEqual(plan["deferred"]["all"]["tasks"], ["a", "b"])

    def test_active_and_failed_work_hold_ownership_until_resolved(self):
        tasks = [task("edit", writes=["src"]), task("check", reads=["src/f"]), task("help")]
        for state in ("running", "failed"):
            with self.subTest(state=state):
                plan = wave(*tasks, **{state: {"edit": "/root/turing"}})
                self.assertEqual(plan["deferred"]["check"], {"reason": "ownership", "tasks": ["edit"]})
                self.assertIn("turing", plan["reserved"])

    def test_failed_attempt_is_not_retried_until_requeued_with_fresh_name(self):
        tasks = [task("a", specialty="state-machines"), task("b", needs=["a"])]
        failed = wave(*tasks, failed={"a": "/root/turing"})
        self.assertEqual(failed["action"], "blocked")
        self.assertEqual(failed["assignments"], [])
        self.assertEqual(failed["deferred"]["b"]["tasks"], ["a"])
        retried = wave(*tasks, task("unrelated"), reserved=failed["reserved"])
        self.assertNotEqual(assignments(retried)["a"]["task_name"], "turing")
        self.assertIn("turing", retried["reserved"])
        self.assertNotIn("b", assignments(retried))

    def test_exhaustion_returns_no_partial_assignments(self):
        with self.assertRaisesRegex(ValueError, "only 1 names available"):
            wave(task("a"), task("b"), reserved=dict.fromkeys(pick_names.NAMES[:-1]))

    def test_bad_helper_output_cannot_be_dispatched(self):
        for names in (["curie"], ["curie", "curie"], ["reviewer", "curie"], ["euler", "curie"]):
            with (
                self.subTest(names=names),
                mock.patch.object(pick_names, "assign_names", return_value=names),
                self.assertRaisesRegex(ValueError, "name helper"),
            ):
                wave(task("first"), task("second"), reserved={"euler": None})

    def test_invalid_dependency_graph_or_state_is_rejected(self):
        for tasks, state in (
            ([task("a"), task("a")], {}),
            ([task("a", needs=["missing"])], {}),
            ([task("a", needs=["a"])], {}),
            ([task("a", needs=["b"]), task("b", needs=["a"])], {}),
            ([task("a")], {"verified": {"absent": "ok"}}),
            ([task("a")], {"running": {"a": "turing"}, "verified": {"a": "ok"}}),
            ([task("a"), task("b", needs=["a"])], {"running": {"b": "tesla"}}),
            ([task("a"), task("b")], {"running": {"a": "tesla", "b": "tesla"}}),
            ([task("a"), task("b")], {"running": {"a": "tesla", "b": "/root/tesla"}}),
            ([task("a")], {"failed": {"a": "error"}}),
            ([task("a")], {"reserved": ["reviewer"]}),
            ([task("a")], {"reserved": {"turing": "absent"}}),
            ([task("a")], {"reserved": {"turing": "a", "curie": "a"}}),
            ([task("a")], {"reserved": {"turing": "a"}, "running": {"a": "/root/curie"}}),
            ([task("a", writes=["src"]), task("b", reads=["src"])], {"running": {"a": "tesla", "b": "bohr"}}),
        ):
            with self.subTest(tasks=tasks, state=state), self.assertRaises(ValueError):
                wave(*tasks, **state)

    def test_unsafe_or_incomplete_inputs_are_rejected(self):
        for changes in (
            {"writes": ["../secrets"]},
            {"writes": ["C:\\code"]},
            {"reads": ["/src"]},
            {"writes": ["src/**"]},
            {"writes": "src"},
            {"write": ["src"]},
            {"reads": []},
            {"objective": " "},
            {"verify": None},
            {"role": ""},
            {"task_name": "reviewer"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                wave(task("a", **changes), task("b"))
        for changes in ({"free_slots": -1}, {"free_slots": True}, {"agents": [{}]}, {"unknown": []}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                wave(task("a"), task("b"), **changes)
        with self.assertRaises(ValueError):
            plan_dispatch.plan_wave({"free_slots": 1, "tasks": [task("a")]}, PROFILES)
        plan = wave(task("a", reads=[], scope="Compare the provided text"), task("b"))
        self.assertIn("Compare the provided text", assignments(plan)["a"]["message"])


class PlannerCliTests(unittest.TestCase):
    def cli(self, root, *args, data=b""):
        return subprocess.run(
            [sys.executable, "-I", str(root / "scripts/plan_dispatch.py"), *args],
            input=data,
            cwd=root.parent,
            capture_output=True,
            check=False,
            timeout=10,
        )

    def test_catalog_lists_eligible_tags_without_assigning_agents(self):
        result = self.cli(ROOT, "--catalog")
        self.assertEqual(result.returncode, 0, result.stderr)
        catalog = json.loads(result.stdout)
        self.assertEqual(catalog, {k: sorted(v["specialties"]) for k, v in pick_names.load_profiles().items()})

    def test_utf8_stdin_and_packaged_example_from_an_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "skill with spaces"
            for subdir in ("scripts", "references"):
                shutil.copytree(ROOT / subdir, root / subdir, ignore=shutil.ignore_patterns("__pycache__"))
            source = root / "references/example-plan.json"
            snapshot = json.loads(source.read_text(encoding="utf-8"))
            original = copy.deepcopy(snapshot)
            plan_dispatch.plan_wave(snapshot, pick_names.load_profiles())
            self.assertEqual(snapshot, original)
            example = self.cli(root, str(source))
            self.assertEqual(example.returncode, 0, example.stderr)
            first = json.loads(example.stdout)
            self.assertEqual(set(assignments(first)), {"engine", "cases"})
            self.assertEqual(first["deferred"]["guide"]["reason"], "capacity")
            self.assertEqual(first["deferred"]["integration"]["reason"], "dependencies")
            snapshot.update(
                reserved=first["reserved"],
                free_slots=1,
                verified={"engine": "已确认状态机"},
                running={"cases": "/root/" + assignments(first)["cases"]["task_name"]},
            )
            result = self.cli(root, data=json.dumps(snapshot, ensure_ascii=False).encode("utf-8-sig"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(assignments(json.loads(result.stdout))), ["guide"])
            self.assertFalse((root / "scripts/__pycache__").exists())
            (root / "scripts/pick_names.py").unlink()
            missing = self.cli(root, str(source))
            self.assertEqual(missing.returncode, 2)
            self.assertIn(b"pick_names.py", missing.stderr)
            self.assertNotIn(b"Traceback", missing.stderr)

    def test_cli_failure_is_atomic_and_does_not_echo_input(self):
        for data in (b'{"secret":"confidential"', b'{"a":1,"a":2}', b'{"secret":"confidential"}', b"\xff"):
            with self.subTest(data=data):
                result = self.cli(ROOT, data=data)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"error:", result.stderr)
                self.assertNotIn(b"confidential", result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)

    def test_escaped_surrogates_cannot_break_utf8_output(self):
        data = {"tasks": [task("a", objective="分析 🧪"), task("b")], "free_slots": 2, "agents": []}
        valid = self.cli(ROOT, data=json.dumps(data).encode())
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn("分析 🧪", valid.stdout.decode("utf-8"))
        data["tasks"][0]["objective"] = "confidential\ud800"
        invalid = self.cli(ROOT, data=json.dumps(data).encode())
        self.assertEqual(invalid.returncode, 2)
        self.assertFalse(invalid.stdout)
        self.assertNotIn(b"confidential", invalid.stderr)
        self.assertNotIn(b"Traceback", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
