"""Keep a disagreement about one fact distinct from a failing acceptance criterion."""

from __future__ import annotations

import copy
import csv
import itertools
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()
EXAMPLE = json.loads((ROOT / "references/example-criteria.json").read_text(encoding="utf-8"))
PARTS = EXAMPLE["investigation"]["criteria"]
A, B = PARTS[0]["checks"]
C, D = PARTS[1]["checks"]


def plan(snapshot):
    return plan_dispatch.plan_wave(snapshot, PROFILES)


def resume(snapshot, wave, **updates):
    return dict(snapshot, reserved=wave["reserved"], review_state=wave["review_state"], **updates)


def report(wave, key, verdict, **changes):
    receipt = wave["review_state"]["checks"][key]
    return {
        "worker": receipt["worker"],
        "attempt": receipt["attempt"],
        "verdict": verdict,
        "evidence": f"observation for {key}",
        "challenge": f"limit for {key}",
        **changes,
    }


class CriteriaTests(unittest.TestCase):
    def test_fixture_exposes_a_real_failure_in_one_of_two_requirements(self):
        with (ROOT / EXAMPLE["investigation"]["reads"][0]).open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        accepted = {r["event_id"]: int(r["seq"]) for r in rows if r["kind"] == "accepted"}
        completed = {
            r["event_id"] for r in rows if r["kind"] == "completed" and int(r["seq"]) > accepted[r["event_id"]]
        }
        posts = {
            key: {r["entry_id"] for r in rows if r["kind"] == "ledger_commit" and r["event_id"] == key}
            for key in accepted
        }
        self.assertEqual(set(accepted), completed)
        self.assertEqual({key: len(ids) for key, ids in posts.items()}, {"evt-a": 1, "evt-b": 2, "evt-c": 0})
        baseline = copy.deepcopy(EXAMPLE)
        first = plan(EXAMPLE)
        self.assertEqual(EXAMPLE, baseline)
        self.assertEqual([a["id"] for a in first["assignments"]], [A, C])
        self.assertEqual(set(first["deferred"]), {B, D})
        for assignment in first["assignments"]:
            message = assignment["spawn_agent"]["message"]
            self.assertIn("Read-only", message)
            for part in PARTS:
                self.assertEqual(part["claim"] in message, assignment["id"] in part["checks"])

        reports = {
            A: report(first, A, "supports", evidence="seq 5, 8, 11", evidence_refs=["seq:5", "seq:8", "seq:11"]),
            C: report(first, C, "refutes", evidence="evt-b L502 and L503", evidence_refs=["seq:6", "seq:10"]),
        }
        second = plan(resume(EXAMPLE, first, verified=reports))
        self.assertEqual([a["id"] for a in second["assignments"]], [B, D])
        self.assertEqual(second["assessment"]["status"], "pending")
        self.assertEqual(second["assessment"]["cross_review"], [])
        self.assertFalse(set(first["reserved"]) & {a["spawn_agent"]["task_name"] for a in second["assignments"]})
        for assignment in second["assignments"]:
            self.assertNotIn("L502", assignment["spawn_agent"]["message"])
        reports[B] = report(second, B, "supports", evidence="all accepted IDs removed", evidence_refs=["seq:1", "seq:11"])
        reports[D] = report(second, D, "refutes", evidence="retry committed at 10", evidence_refs=["seq:9", "seq:10"])
        last = plan(resume(EXAMPLE, second, verified=reports))
        self.assertEqual(last["action"], "complete")
        result = last["assessment"]
        self.assertEqual(result["criteria"]["completion"]["status"], "supported_in_scope")
        self.assertEqual(result["criteria"]["posting"]["status"], "counterexample")
        self.assertEqual(result["status"], "counterexample")
        self.assertFalse(result["cross_review"])

    def test_all_four_report_combinations_against_independent_truth_table(self):
        yes, no, unknown = "supports", "refutes", "inconclusive"
        truth = {
            (yes, yes): "supported_in_scope",
            (yes, no): "conflict",
            (yes, unknown): "inconclusive",
            (no, no): "counterexample",
            (no, unknown): "counterexample",
            (unknown, unknown): "inconclusive",
        }
        order = ["supported_in_scope", "inconclusive", "conflict", "counterexample"]
        snapshot = dict(EXAMPLE, free_slots=4)
        first = plan(snapshot)
        for values in itertools.product((yes, no, unknown), repeat=4):
            with self.subTest(values=values):
                findings = {key: report(first, key, value) for key, value in zip((A, B, C, D), values)}
                result = plan(resume(snapshot, first, verified=findings))["assessment"]
                outcomes = [truth.get(pair) or truth[pair[::-1]] for pair in (values[:2], values[2:])]
                self.assertEqual(result["status"], max(outcomes, key=order.index))
                self.assertEqual([v["status"] for v in result["criteria"].values()], outcomes)
                disputed = {part["id"] for part, status in zip(PARTS, outcomes) if status == "conflict"}
                self.assertCountEqual([step["criterion"] for step in result["cross_review"]], list(disputed) * 2)
                for step in result["cross_review"]:
                    self.assertEqual(result["checks"][step["compare_with"]]["criterion"], step["criterion"])
                    self.assertEqual(result["checks"][step["check"]]["criterion"], step["criterion"])

    def test_four_separate_reviews_address_the_right_workers_and_put_conflicts_first(self):
        keys = list(pick_names.methods(PROFILES))[:8]
        parts = [
            {"id": f"c{i}", "claim": f"Claim {i}", "checks": keys[i * 2:i * 2 + 2]}
            for i in range(4)
        ]
        request = dict(EXAMPLE["investigation"], criteria=parts)
        del request["focus"]
        s = dict(EXAMPLE, free_slots=8, requested_workers=8, investigation=request)
        first = plan(s)
        findings = {k: report(first, k, "supports") for k in keys}
        # Identical prose, an ordinary dispute, shared observations and a dispute on the same row.
        for i in (0, 1):
            findings[keys[i]]["evidence"] = "same prose"
        for i in (4, 5, 6, 7):
            findings[keys[i]]["evidence_refs"] = ["row:42"]
        for i in (3, 6):
            findings[keys[i]]["verdict"] = "refutes"

        partial = plan(resume(s, first, verified={k: findings[k] for k in keys[:-1]}))
        self.assertEqual(partial["assessment"]["cross_review"], [])
        final = plan(resume(s, partial, verified=findings))
        self.assertEqual(final["assignments"], [])
        self.assertEqual(final["action"], "complete")
        steps = final["assessment"]["cross_review"]
        self.assertEqual([step["criterion"] for step in steps], ["c3", "c3", "c1", "c1", "c2", "c2", "c0", "c0"])
        self.assertEqual([step["reason"] for step in steps[::2]],
                         ["conflict", "conflict", "same_evidence_refs", "duplicate_evidence"])
        for left, right in zip(steps[::2], steps[1::2]):
            self.assertEqual(left["check"], right["compare_with"])
            self.assertEqual(right["check"], left["compare_with"])
            self.assertNotEqual(left["question"], right["question"])
            if left["reason"] == "conflict":
                self.assertEqual(findings[left["check"]]["verdict"], "refutes")
        for step in steps:
            self.assertEqual(step["worker"], findings[step["check"]]["worker"])
            self.assertIn(step["compare_with"], parts[int(step["criterion"][1:])]["checks"])
            self.assertNotIn(findings[step["check"]]["evidence"], step["question"])

    def test_a_decisive_counterexample_keeps_every_other_dispute_visible(self):
        keys = list(pick_names.methods(PROFILES))[:6]
        request = dict(EXAMPLE["investigation"], criteria=[
            {"id": "first", "claim": "First.", "checks": keys[:3]},
            {"id": "second", "claim": "Second.", "checks": keys[3:5]},
            {"id": "third", "claim": "Third.", "checks": keys[5:]},
        ])
        del request["focus"]
        s = dict(EXAMPLE, free_slots=6, investigation=request)
        first = plan(s)
        findings = {k: report(first, k, "refutes" if i in (0, 4, 5) else "supports") for i, k in enumerate(keys)}
        for i in (0, 2, 4):
            findings[keys[i]]["evidence_refs"] = ["input:1"]
        final = plan(resume(s, first, verified=findings))["assessment"]
        self.assertEqual(final["status"], "counterexample")
        self.assertEqual({k: v["status"] for k, v in final["criteria"].items()},
                         {"first": "conflict", "second": "conflict", "third": "counterexample"})
        self.assertEqual([s["check"] for s in final["cross_review"]], [keys[0], keys[2], keys[4], keys[3]])

    def test_uneven_groups_and_replacement_keep_their_original_scope(self):
        s = copy.deepcopy(EXAMPLE)
        s["investigation"]["criteria"][0]["checks"] = [A]
        del s["investigation"]["focus"][B]
        s["agents"] = ["/root/newton"]
        first = plan(s)
        job = first["assignments"][1]
        self.assertNotEqual(job["spawn_agent"]["task_name"], "newton")
        self.assertIsNone(job["basis"])
        self.assertIn(PARTS[1]["claim"], job["spawn_agent"]["message"])
        reports = {key: report(first, key, "supports") for key in (A, C)}
        final = plan(resume(s, first, verified=reports))
        self.assertEqual(final["primary"], D)
        self.assertIn(PARTS[1]["claim"], final["primary_check"]["objective"])
        self.assertEqual(final["assessment"]["criteria"]["completion"]["status"], "supported_in_scope")
        self.assertEqual(final["assessment"]["status"], "pending")

    def test_shared_observation_never_triggers_a_comparison_across_criteria(self):
        s = dict(EXAMPLE, free_slots=4)
        first = plan(s)
        findings = {
            key: report(first, key, "supports", evidence="same" if key in (A, D) else key,
                        evidence_refs=["shared" if key in (A, D) else key])
            for key in (A, B, C, D)
        }
        result = plan(resume(s, first, verified=findings))["assessment"]
        self.assertEqual(result["evidence_map"]["shared"], {"shared": [A, D]})
        self.assertFalse(result["cross_review"])
        findings[B]["evidence_refs"] = ["shared"]
        result = plan(resume(s, first, verified=findings))["assessment"]
        self.assertEqual({step["check"] for step in result["cross_review"]}, {A, B})

    def test_same_procedure_for_different_claims_is_not_duplicate_work(self):
        s = copy.deepcopy(EXAMPLE)
        focus = s["investigation"]["focus"]
        focus[C] = copy.deepcopy(focus[A])
        self.assertNotIn("repeated_check_design", str(plan(s)["assessment"]["warnings"]))

    def test_criterion_identity_text_and_membership_are_bound_to_receipts(self):
        first = plan(EXAMPLE)
        for field, value in (("id", "other"), ("claim", "new statement"), ("checks", [A, D])):
            with self.subTest(field=field):
                s = copy.deepcopy(EXAMPLE)
                s["investigation"]["criteria"][0][field] = value
                if field == "checks":
                    s["investigation"]["criteria"][1]["checks"] = [C, B]
                with self.assertRaisesRegex(ValueError, "context changed"):
                    plan(resume(s, first))

    def test_cannot_attach_untracked_findings_to_new_criteria(self):
        s = copy.deepcopy(EXAMPLE)
        del s["investigation"]["evidence_version"]
        first = plan(s)
        s["verified"] = {A: report(first, A, "supports")}
        with self.assertRaisesRegex(ValueError, "review_state"):
            plan(s)
        del s["verified"][A]["worker"]
        with self.assertRaisesRegex(ValueError, "worker"):
            plan(resume(s, first))

    def test_invalid_criteria_fail_before_dispatch(self):
        for invalid in (
            None, [], PARTS[:1], {}, [None, PARTS[0]],
            [PARTS[0], dict(PARTS[1], id=PARTS[0]["id"])],
            [PARTS[0], dict(PARTS[1], claim=" " + PARTS[0]["claim"])],
            [PARTS[0], dict(PARTS[1], claim="one\ntwo")],
            [PARTS[0], dict(PARTS[1], checks=[])],
            [PARTS[0], dict(PARTS[1], checks=[C, B])],
            [PARTS[0], dict(PARTS[1], checks=["unknown"])],
            [PARTS[0], dict(PARTS[1], writes=["dst"])],
        ):
            with self.subTest(criteria=invalid), self.assertRaises(plan_dispatch.PlanError):
                plan(dict(EXAMPLE, investigation=dict(EXAMPLE["investigation"], criteria=invalid)))
        with self.assertRaisesRegex(ValueError, "never both"):
            plan(dict(EXAMPLE, investigation=dict(EXAMPLE["investigation"], checks=[A, C])))


if __name__ == "__main__":
    unittest.main()
