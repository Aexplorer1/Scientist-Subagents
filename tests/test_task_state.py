"""An issued task keeps its original inputs, ownership and acceptance terms."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()


def task(key, **changes):
    return {
        "id": key, "role": "Engineer", "objective": f"Check {key}", "reads": ["spec"],
        "deliverable": "Report", "verify": "Reproduce the issue", **changes,
    }


def snapshot():
    return {
        "tasks": [task("edit", writes=["src"]), task("read", reads=["src/main.py"]), task("other")],
        "agents": [], "free_slots": 2,
    }


def plan(data):
    return plan_dispatch.plan_wave(data, PROFILES)


def resume(data, result, **changes):
    return copy.deepcopy(dict(data, reserved=result["reserved"], task_state=result["task_state"], **changes))


class TaskStateTests(unittest.TestCase):
    def test_old_files_stay_protected_in_each_unresolved_phase(self):
        data = snapshot()
        first = plan(data)
        worker = first["task_state"]["edit"]["worker"]
        for fields in ({}, {"running": {"edit": worker}}, {"failed": {"edit": worker}},
                       {"agents": [{"agent_name": "/root/" + worker, "agent_status": {"completed": "done"}}]}):
            with self.subTest(fields=fields):
                active = resume(data, first, **fields)
                correct = plan(active)
                self.assertEqual(correct["deferred"]["read"], {"reason": "ownership", "tasks": ["edit"]})
                changed = resume(active, correct)
                changed["tasks"][0]["writes"] = ["elsewhere"]
                with self.assertRaisesRegex(ValueError, "assignment changed"):
                    plan(changed)

    def test_contract_and_accepted_text_cannot_change_under_a_dependency(self):
        data = snapshot()
        data["tasks"] = [task("base"), task("test", needs=["base"]), task("doc", needs=["base"])]
        gate = plan(data)
        self.assertEqual(gate["primary"], "base")
        pending = plan(resume(data, gate))
        self.assertEqual(pending["awaiting_review"], {"base": "primary"})
        done = resume(data, pending, verified={"base": "contract v1"})
        for field, value in (
            ("objective", "contract v2"), ("verify", "remove acceptance"), ("reads", ["v2"]),
            ("specialty", "other"), ("focus", {"method": "another method"}),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "assignment changed"):
                bad = copy.deepcopy(done)
                bad["tasks"][0][field] = value
                plan(bad)
        first = plan(done)
        self.assertEqual(len(first["assignments"]), 2)
        with self.assertRaisesRegex(ValueError, "handoff changed"):
            plan(resume(done, first, verified={"base": "contract v2"}))
        with self.assertRaisesRegex(ValueError, "retain the verified"):
            plan(resume(done, first, verified={}))
        with self.assertRaisesRegex(ValueError, "assignment changed"):
            plan(resume(done, first, constraints="New shared limits"))

    def test_unissued_work_can_be_added_reordered_or_edited(self):
        data = snapshot()
        first = plan(data)
        self.assertNotIn("read", first["task_state"])
        next_data = resume(data, first)
        next_data["tasks"][1]["objective"] = "Look for a stale absolute path"
        next_data["tasks"].reverse()
        next_data["tasks"].append(task("new"))
        result = plan(next_data)
        self.assertEqual([a["id"] for a in result["assignments"]], ["new"])
        self.assertEqual(result["task_state"]["edit"], first["task_state"]["edit"])

    def test_unsent_can_be_revised_but_running_cannot_be_released_after_disappearance(self):
        data = snapshot()
        first = plan(data)
        revised = resume(data, first, unsent=["edit"])
        revised["tasks"][0]["writes"] = ["lib"]
        assignments = plan(revised)["assignments"]
        self.assertEqual({a["id"] for a in assignments}, {"edit", "read"})
        worker = first["task_state"]["edit"]["worker"]
        started = plan(resume(data, first, running={"edit": worker}))
        with self.assertRaisesRegex(ValueError, "unsent"):
            plan(resume(data, started, unsent=["edit"]))
        returned = plan(resume(data, started))
        self.assertEqual(returned["task_state"]["edit"]["phase"], "review")
        with self.assertRaisesRegex(ValueError, "unsent"):
            plan(resume(data, returned, unsent=["edit"]))

    def test_confirmed_failure_must_be_reconciled_before_a_new_contract(self):
        data = snapshot()
        first = plan(data)
        worker = first["task_state"]["edit"]["worker"]
        step = resume(data, first, failed={"edit": worker})
        failed = plan(step)
        with self.assertRaisesRegex(ValueError, "verification"):
            plan(resume(data, failed, verified={"edit": "old result"}))
        retry = resume(data, failed)
        retry["tasks"][0]["writes"] = ["replacement"]
        third = plan(retry)
        self.assertEqual(third["task_state"]["edit"]["attempt"], 2)
        self.assertNotEqual(third["task_state"]["edit"]["worker"], worker)
        self.assertIsNone(third["reserved"][worker])

    def test_unissued_results_and_modified_ownership_are_rejected(self):
        data = snapshot()
        first = plan(data)
        with self.assertRaisesRegex(ValueError, "verification"):
            plan(resume(data, first, verified={"read": "not assigned"}))
        swapped = resume(data, first)
        x, y = first["reserved"]
        swapped["reserved"][x], swapped["reserved"][y] = swapped["reserved"][y], swapped["reserved"][x]
        with self.assertRaisesRegex(ValueError, "disagree"):
            plan(swapped)
        with self.assertRaisesRegex(ValueError, "path"):
            plan(resume(data, first, parent_path="/root/new_parent"))

    def test_late_result_cannot_release_dependents_after_replacement(self):
        data = {
            "tasks": [task("base"), task("other"), task("unrelated"), task("next", needs=["base"])],
            "free_slots": 1, "agents": [],
        }
        first = plan(data)
        original = first["task_state"]["base"]["worker"]
        failed = plan(resume(data, first, failed={"base": original}, free_slots=0))
        retried = plan(resume(data, failed))
        replacement = retried["task_state"]["base"]["worker"]
        self.assertNotEqual(original, replacement)
        report = {"summary": "replay succeeded", "worker": replacement, "attempt": 2}
        for invalid in (
            "unattributed", dict(report, worker=original), dict(report, attempt=1),
            dict(report, worker="primary"), dict(report, attempt=True), dict(report, summary=" "),
        ):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                plan(resume(data, retried, verified={"base": invalid}))
        accepted = resume(data, retried, verified={"base": report}, free_slots=3)
        next_wave = plan(accepted)
        messages = {item["id"]: item["spawn_agent"]["message"] for item in next_wave["assignments"]}
        self.assertIn(report["summary"], messages["next"])
        self.assertNotIn(report["summary"], messages["other"])
        self.assertNotIn("attempt", messages["next"])
        self.assertNotIn(replacement, messages["next"])
        with self.assertRaisesRegex(ValueError, "handoff changed"):
            plan(resume(accepted, next_wave, verified={"base": dict(report, summary="overwritten")}))

    def test_retry_by_the_same_worker_still_changes_the_attempt(self):
        data = dict(snapshot(), tasks=[task("one")], delegate_single=True)
        first = plan(data)
        worker = first["task_state"]["one"]["worker"]
        failed = plan(resume(data, first, failed={"one": worker}))
        running = plan(resume(data, failed, running={"one": worker}))
        self.assertEqual(running["task_state"]["one"]["attempt"], 2)
        old = {"summary": "done", "worker": worker, "attempt": 1}
        with self.assertRaisesRegex(ValueError, "worker and attempt"):
            plan(resume(data, running, verified={"one": old}))
        done = plan(resume(data, running, verified={"one": dict(old, attempt=2)}))
        self.assertEqual(done["action"], "complete")

    def test_primary_can_take_over_only_with_the_recorded_attempt(self):
        data = dict(snapshot(), tasks=[task("one")], delegate_single=True)
        first = plan(data)
        worker = first["task_state"]["one"]["worker"]
        failed = plan(resume(data, first, failed={"one": worker}))
        local = plan(resume(data, failed, delegate_single=False))
        self.assertEqual(local["primary"], "one")
        self.assertEqual(local["task_state"]["one"]["attempt"], 2)
        record = {"summary": "verified locally", "worker": "primary", "attempt": 2}
        with self.assertRaisesRegex(ValueError, "worker and attempt"):
            plan(resume(data, local, verified={"one": dict(record, worker=worker)}))
        self.assertEqual(plan(resume(data, local, verified={"one": record}))["action"], "complete")

    def test_legacy_progress_is_flagged_and_can_adopt_the_new_state(self):
        data = snapshot()
        first = plan(data)
        state = dict(data, reserved=first["reserved"], verified={"edit": "accepted"})
        replay = plan(state)
        self.assertEqual(replay["warnings"], [{"code": "legacy_task_snapshot"}])
        self.assertIn("read", replay["task_state"])
        self.assertNotIn("warnings", plan(resume(state, replay)))

    def test_receipts_are_json_safe_and_independent_of_the_input(self):
        data = snapshot()
        first = json.loads(json.dumps(plan(data)))
        next_data = resume(data, first)
        original = copy.deepcopy(next_data)
        result = plan(next_data)
        self.assertEqual(next_data, original)
        result["task_state"]["edit"].clear()
        self.assertEqual(next_data, original)
        for invalid in (None, [], {"edit": {}}, {"unknown": {}}):
            with self.subTest(value=invalid), self.assertRaises(plan_dispatch.PlanError):
                plan(dict(next_data, task_state=invalid))
        investigation = json.loads((ROOT / "references/example-investigation.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "task_state"):
            plan(dict(investigation, task_state=first["task_state"]))


if __name__ == "__main__":
    unittest.main()
