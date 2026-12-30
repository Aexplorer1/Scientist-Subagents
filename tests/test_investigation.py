from __future__ import annotations

import copy
import csv
import itertools
import json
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

PROFILES = pick_names.load_profiles()
METHODS = pick_names.methods(PROFILES)
EXAMPLE = json.loads((ROOT / "references/example-investigation.json").read_text(encoding="utf-8"))
CHECKS = EXAMPLE["investigation"]["checks"]


def plan(**updates):
    return plan_dispatch.plan_wave({**EXAMPLE, **updates}, PROFILES)


def resume(wave, **updates):
    return plan(reserved=wave["reserved"], review_state=wave["review_state"], **updates)


def finding(verdict, **kwargs):
    return {"verdict": verdict, "evidence": "fixture row 1", "challenge": "checked boundary", **kwargs}


def reviewed(wave, key, verdict):
    receipt = wave["review_state"]["checks"][key]
    return finding(verdict, worker=receipt["worker"], attempt=receipt["attempt"])


def run_cli(*args, data=None):
    return subprocess.run(
        [sys.executable, "-B", "-I", str(ROOT / "scripts/plan_dispatch.py"), *args],
        input=json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else b"",
        capture_output=True,
        check=False,
        cwd=ROOT.parent,
        timeout=10,
    )


class ProfileMethodTests(unittest.TestCase):
    def test_every_shipped_work_has_a_distinct_question_evidence_and_challenge(self):
        self.assertCountEqual(PROFILES, pick_names.NAMES)
        work = [w for p in PROFILES.values() for w in p["work"]]
        self.assertEqual(len(METHODS), len(work))
        for key in ("question", "evidence", "challenge"):
            self.assertEqual(len({m[key] for m in METHODS.values()}), len(work))
        for name, profile in PROFILES.items():
            for record in profile["work"]:
                key = record["check"]["id"]
                self.assertEqual(METHODS[key]["codename"], name)
                self.assertEqual(METHODS[key]["source"], record["source"])
                self.assertEqual(METHODS[key]["method"], record["method"])
                self.assertEqual([n for n, p in PROFILES.items() if key in p["specialties"]], [name])

    def test_reject_malformed_checks_and_ambiguous_method_ids_in_either_order(self):
        raw = json.loads(pick_names.PROFILE_FILE.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "profiles.json")
            for changes in (
                {"id": "unknown"},
                {"evidence": " "},
                {"challenge": 3},
                {"question": "x\n"},
                {"writes": ["src"]},
            ):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    data = copy.deepcopy(raw["curie"])
                    data["work"][0]["check"].update(changes)
                    path.write_text(json.dumps({"curie": data}), encoding="utf-8")
                    pick_names.load_profiles(path)
            raw["curie"]["work"][0]["tags"].append("state-trace")
            for codes in (("curie", "turing"), ("turing", "curie")):
                with self.subTest(order=codes), self.assertRaises(ValueError):
                    path.write_text(json.dumps({k: raw[k] for k in codes}), encoding="utf-8")
                    pick_names.load_profiles(path)

    def test_legacy_work_and_partial_profile_libraries_still_work(self):
        old = json.loads(pick_names.PROFILE_FILE.read_text(encoding="utf-8"))["curie"]
        for work in old["work"]:
            del work["check"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "profiles.json")
            path.write_text(json.dumps({"curie": old}), encoding="utf-8")
            profiles = pick_names.load_profiles(path)
            self.assertEqual(pick_names.assign_names(["testing"], profiles), ["curie"])
            self.assertEqual(pick_names.methods(profiles), {})
            with self.assertRaisesRegex(ValueError, "unknown check"):
                plan_dispatch.plan_wave(EXAMPLE, profiles)

    def test_regular_dispatch_only_injects_the_chosen_method_within_scope(self):
        ordinary = json.loads((ROOT / "references/example-plan.json").read_text(encoding="utf-8"))
        # Test the catalog defaults independently of the example's tailored instructions.
        for task in ordinary["tasks"]:
            task.pop("focus", None)
        # Give the untagged fallback a seat even when an exact match is queued.
        ordinary["free_slots"] = 3
        ordinary["tasks"][0]["specialty"] = "paired-records"
        ordinary["tasks"][1]["specialty"] = "unknown"
        jobs = {item["id"]: item for item in plan_dispatch.plan_wave(ordinary, PROFILES)["assignments"]}
        chosen, fallback = jobs["engine"]["spawn_agent"], jobs["cases"]["spawn_agent"]
        self.assertEqual(set(chosen), {"task_name", "message"})
        self.assertEqual(chosen["task_name"], "newton")
        self.assertIn("Edit only src/retry.py", chosen["message"])
        for field in ("question", "evidence", "challenge", "method"):
            self.assertIn(METHODS["paired-records"][field], chosen["message"])
        self.assertNotIn(METHODS["noise-floor"]["question"], chosen["message"])
        self.assertNotIn("Working style", fallback["message"])
        self.assertNotIn("Suggested method", fallback["message"])
        self.assertIsNone(jobs["cases"]["basis"])

    def test_discovery_is_read_only_and_does_not_require_a_snapshot(self):
        methods = json.loads(run_cli("--methods").stdout)
        self.assertEqual(methods, {k: v["question"] for k, v in METHODS.items()})
        self.assertEqual(set(json.loads(run_cli("--methods", "event-integrity").stdout)), set(CHECKS))
        profile = json.loads(run_cli("--profile", "yang").stdout)
        self.assertEqual(profile["name"], "Chen Ning Yang")
        self.assertEqual(profile["work"], PROFILES["yang"]["work"])
        for args in (("--profile", "missing"), ("--methods", "not-listed"), ("--catalog", "--profile", "gauss")):
            with self.subTest(args=args):
                result = run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"Traceback", result.stderr)


class InvestigationTests(unittest.TestCase):
    def test_same_claim_produces_complementary_read_only_assignments(self):
        original = copy.deepcopy(EXAMPLE)
        result = plan()
        self.assertEqual(result["action"], "dispatch")
        self.assertEqual(result["assessment"]["status"], "pending")
        self.assertEqual(result["assessment"]["pending"], CHECKS)
        self.assertEqual(result["assessment"]["warnings"], [])
        self.assertEqual(
            result["reserved"],
            {"newton": "paired-records", "turing": "state-trace", "heisenberg": "observation-gap"},
        )
        for job in result["assignments"]:
            payload = job["spawn_agent"]
            self.assertEqual(set(payload), {"task_name", "message"})
            self.assertIn("Read-only", payload["message"])
            self.assertIn(EXAMPLE["investigation"]["claim"], payload["message"])
            self.assertIn(EXAMPLE["constraints"], payload["message"])
            self.assertNotIn("Edit only", payload["message"])
            for key in CHECKS:
                self.assertEqual(payload["message"].count(METHODS[key]["question"]), int(key == job["id"]))
            self.assertEqual(payload["message"].count(METHODS[job["id"]]["method"]), 1)
        self.assertEqual(EXAMPLE, original)

    def test_fresh_context_and_partial_results_do_not_leak_prior_findings(self):
        request = dict(EXAMPLE["investigation"], fork_turns="none")
        first = plan(investigation=request, free_slots=1)
        self.assertEqual(first["assignments"][0]["spawn_agent"]["fork_turns"], "none")
        second = resume(
            first,
            investigation=request,
            verified={CHECKS[0]: finding("refutes", worker="newton", evidence="prior evidence")},
        )
        self.assertEqual(second["assessment"]["status"], "pending")
        self.assertEqual(second["assessment"]["refutes"], [CHECKS[0]])
        self.assertEqual(len(second["assignments"]), 2)
        for job in second["assignments"]:
            self.assertNotIn("prior evidence", job["spawn_agent"]["message"])
            self.assertEqual(job["spawn_agent"]["fork_turns"], "none")

    def test_named_specialist_unavailable_preserves_method_without_claiming_expertise(self):
        result = plan(agents=["/root/turing"])
        item = next(job for job in result["assignments"] if job["id"] == "state-trace")
        self.assertNotEqual(item["spawn_agent"]["task_name"], "turing")
        self.assertIsNone(item["matched_specialty"])
        self.assertIsNone(item["basis"])
        self.assertNotIn("Working style", item["spawn_agent"]["message"])
        self.assertIn(METHODS["state-trace"]["method"], item["spawn_agent"]["message"])
        self.assertEqual(result["assessment"]["checks"]["state-trace"]["method_origin"], "turing")

    def test_fallback_preserves_sole_specialists_for_checks_queued_by_capacity(self):
        with mock.patch.object(pick_names.secrets, "SystemRandom") as random:
            # Without lookahead this draw consumes Turing for a non-matching check.
            random.return_value.sample.side_effect = lambda pool, count: sorted(
                pool, key=lambda name: name not in {"turing", "heisenberg"}
            )[:count]
            first = plan(free_slots=1, agents=["/root/newton"])
            job = first["assignments"][0]
            self.assertEqual(job["id"], "paired-records")
            self.assertNotIn(job["spawn_agent"]["task_name"], {"turing", "heisenberg", "newton"})
            second = resume(first, verified={"paired-records": reviewed(first, "paired-records", "refutes")})
            self.assertEqual(second["reserved"]["turing"], "state-trace")
            self.assertEqual(second["reserved"]["heisenberg"], "observation-gap")
            # A soft preference must never deny an exact match or strand a free slot.
            only = set(pick_names.NAMES) - {"turing"}
            for tag in ("state-trace", None):
                result = pick_names.assign_names([tag], PROFILES, only, upcoming=["state-trace"])
                self.assertEqual(result, ["turing"])

    def test_one_remaining_check_goes_to_primary_with_the_original_question(self):
        first = plan(free_slots=2)
        result = resume(first, verified={key: reviewed(first, key, "supports") for key in CHECKS[:2]})
        self.assertEqual(result["action"], "primary")
        self.assertEqual(result["primary"], CHECKS[2])
        self.assertIn(METHODS[CHECKS[2]]["question"], result["primary_check"]["objective"])
        self.assertEqual(result["assessment"]["status"], "pending")

    def test_no_voting_across_all_three_check_verdict_combinations(self):
        first = plan()
        with mock.patch.object(pick_names, "assign_names") as draw:
            for votes in itertools.product(("supports", "refutes", "inconclusive"), repeat=3):
                with self.subTest(votes=votes):
                    verified = {key: reviewed(first, key, verdict) for key, verdict in zip(CHECKS, votes)}
                    result = resume(first, verified=verified)
                    self.assertEqual(result["action"], "complete")
                    self.assertFalse(result["assignments"])
                    if "refutes" in votes:
                        expected = "conflict" if "supports" in votes else "counterexample"
                    else:
                        expected = "inconclusive" if "inconclusive" in votes else "supported_in_scope"
                    self.assertEqual(result["assessment"]["status"], expected)
                    for key in CHECKS:
                        self.assertEqual(result["assessment"]["checks"][key]["finding"], verified[key])
            draw.assert_not_called()

    def test_every_method_pair_survives_review_and_unavailable_specialists(self):
        for pair in itertools.combinations(METHODS, 2):
            request = {
                "claim": "共同命题", "reads": [], "scope": "同一份材料", "checks": list(pair),
                "evidence_version": "fixture-v1",
            }
            for agents in ([], ["/root/" + METHODS[pair[0]]["codename"]]):
                with self.subTest(pair=pair, agents=agents):
                    snapshot = {"investigation": request, "agents": agents, "free_slots": 2}
                    first = plan(**snapshot)
                    reports = {}
                    for item in first["assignments"]:
                        key, payload = item["id"], item["spawn_agent"]
                        self.assertIn(METHODS[key]["question"], payload["message"])
                        self.assertNotIn("/root/" + payload["task_name"], agents)
                        if item["basis"] is not None:
                            self.assertEqual(payload["task_name"], METHODS[key]["codename"])
                        reports[key] = finding(
                            "supports" if key == pair[0] else "refutes", worker=payload["task_name"]
                        )
                    self.assertEqual(len({record["worker"] for record in reports.values()}), 2)
                    hold = resume(first, **snapshot)
                    self.assertEqual(hold["action"], "review")
                    final = resume(hold, **snapshot, verified=reports)
                    self.assertEqual(final["action"], "complete")
                    self.assertEqual(final["assessment"]["status"], "conflict")

    def test_unreviewed_check_neither_restarts_nor_contributes_a_verdict(self):
        first = plan()
        result = resume(first, verified={key: reviewed(first, key, "supports") for key in CHECKS[:2]})
        self.assertEqual(result["action"], "review")
        self.assertEqual(result["awaiting_review"], {"observation-gap": "heisenberg"})
        self.assertIsNone(result["assessment"]["checks"][CHECKS[2]]["finding"])
        self.assertEqual(result["assessment"]["status"], "pending")

    def test_malformed_or_mutating_inquiries_are_rejected(self):
        request = EXAMPLE["investigation"]
        for changes in (
            {"writes": ["a"]},
            {"claim": " "},
            {"checks": ["one"]},
            {"checks": ["a", "b"]},
            {"checks": CHECKS[:1] * 2},
            {"reads": ["../escape"]},
            {"fork_turns": "all"},
            {"task_name": "euler"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                plan(investigation={**request, **changes})
        for values in (
            {"tasks": []},
            {"verified": {"unselected": finding("supports")}},
            {"verified": {CHECKS[0]: "unchecked"}},
            {"verified": {CHECKS[0]: finding("ok")}},
            {"verified": {CHECKS[0]: finding("refutes", evidence=" ")}},
            {"verified": {CHECKS[0]: finding("supports", challenge="")}},
            {"verified": {CHECKS[0]: finding("refutes", worker="reviewer")}},
            {"verified": {key: finding("supports", worker="curie") for key in CHECKS}},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                plan(**values)

    def test_collision_keeps_attempted_names_but_recovers_an_unsent_specialist(self):
        first = plan()
        verified = {"paired-records": finding("refutes", worker="newton")}
        failed = resume(first, verified=verified, failed={"state-trace": "/root/turing"})
        self.assertEqual(failed["action"], "review")
        self.assertIsNone(failed["reserved"]["turing"])
        retry = resume(failed, verified=verified, unsent=["observation-gap"])
        self.assertEqual(retry["reserved"]["heisenberg"], "observation-gap")
        self.assertIsNone(retry["reserved"]["turing"])
        self.assertEqual({job["id"] for job in retry["assignments"]}, set(CHECKS[1:]))
        actual = next(n for n, key in retry["reserved"].items() if key == "state-trace")
        verified.update(
            {
                "state-trace": finding("refutes", worker=actual, attempt=2),
                "observation-gap": finding("refutes", worker="heisenberg"),
            }
        )
        final = resume(retry, verified=verified)
        check = final["assessment"]["checks"]["state-trace"]
        self.assertEqual(check["method_origin"], "turing")
        self.assertEqual(check["finding"]["worker"], actual)
        self.assertTrue(all(key is None for key in final["reserved"].values()))

    def test_unsafe_release_of_identity_is_rejected(self):
        first = plan()
        for kwargs in (
            {"running": {CHECKS[0]: "newton"}},
            {"failed": {CHECKS[0]: "newton"}},
            {"verified": {CHECKS[0]: reviewed(first, CHECKS[0], "refutes")}},
            {"agents": ["/root/newton"]},
            {"agents": [{"agent_name": "/root/newton", "agent_status": {"completed": "done"}}]},
            {"unsent": ["unknown"]},
            {"unsent": [CHECKS[0], CHECKS[0]]},
        ):
            snapshot = {"unsent": [CHECKS[0]]}
            with self.subTest(fields=kwargs), self.assertRaises(ValueError):
                resume(first, **{**snapshot, **kwargs})

    def test_eight_slots_fill_then_refill_without_reusing_a_worker(self):
        checks = [
            "scaling-curve",
            "noise-floor",
            "clock-order",
            "tail-cases",
            "phase-overlap",
            "holdout-forecast",
            "encoding-boundaries",
            "independent-estimates",
            "differential-replay",
        ]
        request = {**EXAMPLE["investigation"], "checks": checks}
        first = plan(investigation=request, free_slots=8)
        self.assertEqual(len(first["assignments"]), 8)
        self.assertEqual(len(first["reserved"]), 8)
        self.assertEqual(first["deferred"], {checks[-1]: {"reason": "capacity"}})
        running = {k: f"/root/{n}" for n, k in first["reserved"].items()}
        full = resume(first, investigation=request, running=running, free_slots=0)
        self.assertEqual(full["action"], "wait")
        running.pop(checks[0])
        next_wave = resume(full, investigation=request, running=running, free_slots=1)
        self.assertEqual(next_wave["awaiting_review"], {checks[0]: "galileo"})
        self.assertEqual([j["id"] for j in next_wave["assignments"]], [checks[-1]])
        self.assertNotIn(next_wave["assignments"][0]["spawn_agent"]["task_name"], first["reserved"])

    def test_sample_counts_hide_two_different_per_event_failures(self):
        fixture = ROOT / EXAMPLE["investigation"]["reads"][0]
        with fixture.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        accepted = {r["event_id"] for r in rows if r["kind"] == "accepted"}
        postings = {(r["event_id"], r["entry_id"]) for r in rows if r["kind"] == "ledger_commit"}
        counts = {key: sum(k == key for k, _ in postings) for key in accepted}
        self.assertEqual(len(postings), len(accepted))
        self.assertEqual(counts, {"evt-a": 1, "evt-b": 2, "evt-c": 0})
        self.assertEqual({r["event_id"] for r in rows if r["kind"] == "completed"}, accepted)
        result = run_cli(data=EXAMPLE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), plan())


if __name__ == "__main__":
    unittest.main()
