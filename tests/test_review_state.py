"""Regression cases from the eight-worker audit of dbcbdb7."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()
A, B, C = "paired-records", "state-trace", "observation-gap"


def snapshot(*checks):
    return {
        "agents": [],
        "free_slots": 3,
        "investigation": {
            "claim": "One posting per event",
            "scope": "closed batch A",
            "reads": ["events.csv"],
            "evidence_version": "batch-1",
            "checks": list(checks or (A, B)),
        },
    }


def plan(s):
    return plan_dispatch.plan_wave(s, PROFILES)


def carry(s, result, **updates):
    return dict(s, reserved=result["reserved"], review_state=result["review_state"], **updates)


def report(worker, **changes):
    return {
        "worker": worker,
        "verdict": "supports",
        "evidence": "seq 1 and 4",
        "challenge": "counted distinct IDs",
        **changes,
    }


def run_cli(s):
    return subprocess.run(
        [sys.executable, "-B", "-I", str(ROOT / "scripts/plan_dispatch.py"), "-"],
        input=json.dumps(s).encode(),
        capture_output=True,
        check=False,
        timeout=10,
    )


class ReviewStateTests(unittest.TestCase):
    def test_primary_cannot_claim_pending_worker_even_in_legacy_input(self):
        s = snapshot()
        del s["investigation"]["evidence_version"]
        initial = plan(s)
        s.update(reserved=initial["reserved"], verified={A: report("primary"), B: report("turing")})
        with self.assertRaisesRegex(ValueError, "primary"):
            plan(s)

    def test_stopped_worker_can_yield_to_a_recorded_primary_check(self):
        s = snapshot()
        initial = plan(s)
        s = carry(s, initial, failed={B: "/root/turing"}, verified={A: report("newton")})
        blocked = plan(s)
        self.assertEqual(blocked["action"], "blocked")
        s = carry(s, blocked, failed={})
        handoff = plan(s)
        self.assertEqual(handoff["primary"], B)
        self.assertEqual(handoff["review_state"]["checks"][B]["worker"], "primary")
        s = carry(s, handoff)
        self.assertEqual(plan(s)["action"], "review")
        s["verified"][B] = report("primary", attempt=2)
        self.assertEqual(plan(s)["assessment"]["status"], "supported_in_scope")

    def test_accepted_reports_and_owners_are_bound_across_waves(self):
        s = snapshot(A, B, C)
        s = carry(s, plan(s), verified={A: report("newton"), B: report("turing")})
        partial = plan(s)
        self.assertEqual(partial["action"], "review")
        self.assertIsNone(partial["reserved"]["newton"])
        s = carry(s, partial)
        s["verified"][C] = report("heisenberg")
        result = plan(s)
        self.assertEqual(result["action"], "complete")
        self.assertEqual(plan(carry(s, result)), result)
        for update in (
            {"worker": "curie"},
            {"verdict": "refutes"},
            {"challenge": "changed"},
            {"evidence": "other"},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                changed = copy.deepcopy(s)
                changed["verified"][A].update(update)
                plan(changed)
        for key in ("reserved", "review_state"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                plan({k: v for k, v in s.items() if k != key})
        for released in (partial, result):
            with self.subTest(released=released["action"]), self.assertRaises(ValueError):
                plan(
                    carry(
                        s, released, verified={A: report("turing"), B: report("newton"), C: report("heisenberg")}
                    )
                )
        with self.assertRaises(ValueError):
            plan(carry(s, result, verified={}))

    def test_no_unconfirmed_primary_or_spontaneous_verified_task(self):
        s = snapshot(A, B, C)
        s["free_slots"] = 2
        previous = plan(s)
        for owner in ("primary", "heisenberg"):
            with self.subTest(owner=owner), self.assertRaises(ValueError):
                plan(carry(s, previous, verified={C: report(owner)}))

    def test_cli_rejects_changed_material_or_claim_without_echo(self):
        s = snapshot()
        first = json.loads(run_cli(s).stdout)
        s = carry(s, first, verified={A: report("newton"), B: report("turing")})
        verified = json.loads(run_cli(s).stdout)
        self.assertEqual(verified["assessment"]["status"], "supported_in_scope")
        for baseline in (s, carry(s, verified)):
            for key, value in (
                ("scope", "secret-B"),
                ("claim", "secret-claim"),
                ("reads", ["secret.csv"]),
                ("evidence_version", "secret-version"),
                ("checks", [A, C]),
            ):
                with self.subTest(key=key):
                    changed = copy.deepcopy(baseline)
                    changed["investigation"][key] = value
                    result = run_cli(changed)
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertEqual(result.stdout, b"")
                    self.assertNotIn(b"secret", result.stderr)
                    self.assertNotIn(b"Traceback", result.stderr)
        new = snapshot()
        new["investigation"]["evidence_version"] = "batch-2"
        new["agents"] = ["/root/newton", "/root/turing"]
        result = plan(new)
        self.assertEqual(result["assessment"]["status"], "pending")
        self.assertNotEqual(first["review_state"]["context_id"], result["review_state"]["context_id"])

    def test_retry_attempts_and_worker_identity(self):
        s = snapshot(A, B, C)
        first = plan(s)
        failed = plan(
            carry(s, first, failed={A: "/root/newton"}, running={B: "/root/turing", C: "/root/heisenberg"})
        )
        s = carry(s, failed, running={B: "/root/turing", C: "/root/heisenberg"})
        retry = plan(s)
        receipt = retry["review_state"]["checks"][A]
        self.assertNotEqual(receipt["worker"], "newton")
        self.assertEqual(receipt["attempt"], 2)
        for worker, attempt in (("newton", 2), (receipt["worker"], 1), ("primary", 2)):
            with self.subTest(worker=worker, attempt=attempt), self.assertRaises(ValueError):
                plan(carry(s, retry, verified={A: report(worker, attempt=attempt)}))
        final = plan(carry(s, retry, verified={A: report(receipt["worker"], attempt=2)}))
        self.assertEqual(final["review_state"]["checks"][A]["phase"], "verified")

    def test_native_running_cannot_be_verified_and_prior_attempt_is_not_unsent(self):
        s = snapshot()
        s = carry(s, plan(s), running={A: "/root/newton"})
        active = plan(s)
        s = carry(s, active, running={}, agents=[{"agent_name": "/root/newton", "agent_status": "running"}])
        for key, data in (("verified", {A: report("newton")}), ("failed", {A: "/root/newton"})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                plan({**s, key: data})
        with self.assertRaises(ValueError):
            plan(dict(s, agents=[], unsent=[A]))
        finished = dict(s, agents=[{"agent_name": "/root/newton", "agent_status": {"completed": "reply"}}])
        self.assertEqual(plan(finished)["action"], "review")
        self.assertEqual(plan(dict(finished, verified={A: report("newton")}))["assessment"]["status"], "pending")

    def test_missing_state_never_upgrades_replayed_spent_names_to_support(self):
        s = snapshot()
        del s["investigation"]["evidence_version"]
        first = plan(s)
        s.update(reserved=first["reserved"], verified={A: report("newton"), B: report("turing")})
        result = plan(s)
        self.assertEqual(result["assessment"]["status"], "supported_in_scope")
        legacy = plan(dict(s, reserved=result["reserved"]))
        self.assertEqual(legacy["assessment"]["status"], "inconclusive")
        self.assertIn("unbound", str(legacy["assessment"]["warnings"]))

    def test_duplicate_evidence_is_a_warning_and_returned_values_are_snapshots(self):
        s = snapshot()
        s = carry(s, plan(s), verified={A: report("newton"), B: report("turing", evidence="  Seq   1 and 4 ")})
        result = plan(s)
        self.assertEqual(result["assessment"]["status"], "supported_in_scope")
        self.assertIn("duplicate_evidence", str(result["assessment"]["warnings"]))
        before = copy.deepcopy(result)
        s["verified"][A]["verdict"] = "refutes"
        s["investigation"]["reads"].append("later.csv")
        s["review_state"]["checks"][A].clear()
        self.assertEqual(result, before)

    def test_unseen_after_a_completed_native_status_cannot_revert_to_unsent(self):
        s = snapshot()
        before = plan(s)
        s = carry(s, before, agents=[{"agent_name": "/root/newton", "agent_status": {"completed": "reply"}}])
        returned = plan(s)
        self.assertEqual(returned["review_state"]["checks"][A]["phase"], "review")
        with self.assertRaises(ValueError):
            plan(carry(s, returned, agents=[], unsent=[A]))

    def test_same_worker_retry_still_requires_a_new_attempt_number(self):
        s = snapshot(A, B, C)
        s = carry(s, plan(s), failed={A: "newton"}, running={B: "turing", C: "heisenberg"})
        stopped = plan(s)
        s = carry(s, stopped, failed={}, running={A: "newton", B: "turing", C: "heisenberg"})
        resumed = plan(s)
        self.assertEqual(resumed["review_state"]["checks"][A]["attempt"], 2)
        s = carry(s, resumed, running={B: "turing", C: "heisenberg"}, verified={A: report("newton")})
        with self.assertRaisesRegex(ValueError, "attempt"):
            plan(s)
        s["verified"][A]["attempt"] = 2
        self.assertEqual(plan(s)["review_state"]["checks"][A]["phase"], "verified")

    def test_versioned_progress_requires_receipts_and_identity(self):
        s = snapshot()
        first = plan(s)
        with self.assertRaises(ValueError):
            plan(dict(s, reserved=first["reserved"]))
        anonymous = report("newton")
        del anonymous["worker"]
        with self.assertRaises(ValueError):
            plan(carry(s, first, verified={A: anonymous}))
        for key, value in (("path", "/root/team/newton"), ("phase", "unknown"), ("attempt", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = copy.deepcopy(carry(s, first))
                data["review_state"]["checks"][A][key] = value
                plan(data)

    def test_cli_round_trip_keeps_actual_workers_and_attempts(self):
        s = snapshot()
        first = json.loads(run_cli(s).stdout)
        s = carry(s, first, verified={A: report("newton"), B: report("turing", evidence="seq 4 only")})
        done = json.loads(run_cli(s).stdout)
        self.assertEqual(done["assessment"]["distinct_evidence_texts"], 2)
        self.assertEqual(json.loads(run_cli(carry(s, done)).stdout), done)
        swapped = carry(s, done, verified={A: report("turing"), B: report("newton")})
        self.assertEqual(run_cli(swapped).returncode, 2)
        self.assertEqual(
            run_cli(carry(s, done, verified={A: report("primary"), B: report("turing")})).returncode, 2
        )


class ChecklistTests(unittest.TestCase):
    def test_all_shipped_checks_have_independent_complements_and_scope_limits(self):
        methods = pick_names.methods(PROFILES)
        for key, method in methods.items():
            with self.subTest(check=key):
                self.assertTrue(method["limit"].strip())
                partner = methods[method["complement"]]
                self.assertNotEqual(method["codename"], partner["codename"])
                self.assertNotEqual(method["question"], partner["question"])

    def test_focus_is_isolated_and_cannot_change_permissions_or_origin(self):
        data = snapshot(A, B)
        focus = {
            "question": "Which key is duplicated?",
            "evidence": "Record A only",
            "method": "Count by keys",
            "challenge": "Recompute with unique keys",
        }
        data["investigation"]["focus"] = {A: focus}
        before = copy.deepcopy(data)
        first = plan(data)
        self.assertEqual(data, before)
        a, b = first["assignments"]
        for value in focus.values():
            self.assertIn(value, a["spawn_agent"]["message"])
            self.assertNotIn(value, b["spawn_agent"]["message"])
        self.assertIn("Read-only", a["spawn_agent"]["message"])
        self.assertEqual(a["basis"]["source"], pick_names.methods(PROFILES)[A]["source"])
        self.assertIn(pick_names.methods(PROFILES)[A]["limit"], a["spawn_agent"]["message"])
        changed = copy.deepcopy(data)
        changed["investigation"]["focus"][A]["question"] = "A different test"
        with self.assertRaises(ValueError):
            plan(carry(changed, first))
        for overrides in (
            {C: focus},
            {A: {"writes": ["src"]}},
            {A: {"worker": "turing"}},
            {A: {"source": "bad"}},
            {A: {"question": "one\ntwo"}},
            {A: {}},
        ):
            with self.subTest(focus=overrides), self.assertRaises(ValueError):
                plan(dict(data, investigation=dict(data["investigation"], focus=overrides)))

    def test_disputes_are_addressed_to_real_workers_after_review_only(self):
        s = dict(snapshot(A, B, C), agents=["/root/turing"])
        initial = plan(s)
        actual = {job["id"]: job["spawn_agent"]["task_name"] for job in initial["assignments"]}
        self.assertNotEqual(actual[B], "turing")
        partial = {A: report(actual[A]), B: report(actual[B], verdict="refutes")}
        midway = plan(carry(s, initial, verified=partial))
        self.assertEqual(midway["assessment"]["cross_review"], [])
        final = plan(carry(s, midway, verified=dict(partial, **{C: report(actual[C])})))
        self.assertEqual(final["assessment"]["status"], "conflict")
        self.assertFalse(final["assignments"])
        steps = final["assessment"]["cross_review"]
        self.assertEqual({step["check"] for step in steps}, {A, B})
        for step in steps:
            self.assertEqual(step["worker"], actual[step["check"]])
            self.assertNotEqual(step["check"], step["compare_with"])
            self.assertEqual(step["reason"], "conflict")

    def test_no_extra_agent_or_vote_for_duplicate_evidence(self):
        s = snapshot()
        first = plan(s)
        for other, expected in (("seq 1 and 4", 2), ("another record", 0)):
            final = plan(carry(s, first, verified={A: report("newton"), B: report("turing", evidence=other)}))
            self.assertEqual(len(final["assessment"]["cross_review"]), expected)
            self.assertEqual(final["assessment"]["status"], "supported_in_scope")
            self.assertEqual(final["assignments"], [])

    def test_example_engineering_review_assigns_three_distinct_questions(self):
        data = json.loads((ROOT / "references/example-dispatch-review.json").read_text(encoding="utf-8"))
        result = plan(data)
        self.assertEqual(result["action"], "dispatch")
        self.assertEqual(len(result["assignments"]), 3)
        for job in result["assignments"]:
            for key, focus in data["investigation"]["focus"].items():
                self.assertEqual(job["spawn_agent"]["message"].count(focus["question"]), int(job["id"] == key))
            self.assertIn("Read-only", job["spawn_agent"]["message"])


class RecoveryTests(unittest.TestCase):
    def test_other_branch_collision_keeps_name_but_releases_unsent_task(self):
        s = snapshot()
        rejected = plan(s)
        s = carry(
            s, rejected, failed={A: "/root/newton"}, agents=["/root/newton", "/root/other/turing"], unsent=[B]
        )
        result = plan(s)
        self.assertEqual(result["action"], "primary")
        self.assertEqual(result["primary"], B)
        self.assertIsNone(result["reserved"]["turing"])
        self.assertNotIn(B, result["awaiting_review"])
        for known in ("turing", "/root/turing", "/root/turing/child"):
            with self.subTest(path=known), self.assertRaises(ValueError):
                plan(dict(s, agents=[known]))

    def test_active_or_reviewing_work_cannot_overlap_a_failed_write(self):
        tasks = [
            {
                "id": k,
                "role": "editor",
                "objective": k,
                "reads": ["src/code"],
                "writes": ["src"] if k == "W" else [],
                "deliverable": "change",
                "verify": "check",
            }
            for k in ("W", "R")
        ]
        for state in ({"running": {"R": "euler"}}, {"reserved": {"euler": "R"}}):
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, "stopped worker"):
                plan({"tasks": tasks, "free_slots": 1, "agents": [], "failed": {"W": "bohr"}, **state})

    def test_failed_then_unsent_releases_task_but_does_not_release_other_branch_name(self):
        tasks = [
            {
                "id": k,
                "role": "dev",
                "objective": k,
                "deliverable": "patch",
                "verify": "check",
                "reads": ["src"],
                "specialty": tag,
                "needs": needs,
            }
            for k, tag, needs in (("A", A, []), ("B", B, []), ("C", C, ["A", "B"]))
        ]
        tasks[1]["writes"] = ["dst"]
        tasks[2]["reads"] = ["dst/f"]
        s = {"tasks": tasks, "free_slots": 2, "agents": []}
        s.update(
            reserved=plan(s)["reserved"],
            failed={"A": "newton"},
            unsent=["B"],
            agents=["/root/newton", "/root/other/turing"],
        )
        for key in ("B", "A", "C"):
            r = plan(s)
            self.assertEqual(r["primary"], key)
            self.assertIsNone(r["reserved"]["turing"])
            s.update(reserved=r["reserved"], failed={}, unsent=[])
            s.setdefault("verified", {})[key] = "verified"
        self.assertEqual(plan(s)["action"], "complete")

    def test_nested_parent_protects_its_own_worker(self):
        s = dict(snapshot(), parent_path="/root/team")
        first = plan(s)
        self.assertEqual(first["review_state"]["checks"][A]["path"], "/root/team/newton")
        with self.assertRaises(ValueError):
            plan(carry(s, first, unsent=[A], agents=["/root/team/newton"]))
        result = plan(carry(s, first, unsent=[A], agents=["/root/newton"]))
        self.assertIsNone(result["reserved"]["newton"])
        self.assertNotIn(A, result["awaiting_review"])


if __name__ == "__main__":
    unittest.main()
