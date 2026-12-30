"""A named number of subagents and the instantaneous slot count are different."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()


def ordinary(n, slots):
    return {
        "agents": [],
        "free_slots": slots,
        "tasks": [
            {
                "id": f"t{i}",
                "role": "Reviewer",
                "objective": f"Inspect {i}",
                "reads": ["spec"],
                "deliverable": "One finding",
                "verify": "Recheck cited item",
            }
            for i in range(n)
        ],
    }


def plan(s):
    return plan_dispatch.plan_wave(s, PROFILES)


def carry(s, result, **updates):
    field = "review_state" if "investigation" in s else "task_state"
    return {**s, "reserved": result["reserved"], field: result[field], **updates}


class RequestedWorkerTests(unittest.TestCase):
    def test_odd_last_wave_still_requires_its_own_worker(self):
        for count, slots in ((1, 1), (3, 2), (7, 3), (8, 1), (9, 8), (27, 2)):
            with self.subTest(count=count, slots=slots):
                s = dict(ordinary(count, slots), requested_workers=count)
                verified, owners = {}, set()
                while len(verified) < count:
                    result = plan(s)
                    self.assertEqual(result["action"], "dispatch")
                    self.assertEqual(len(result["assignments"]), min(slots, count - len(verified)))
                    for job in result["assignments"]:
                        worker = job["spawn_agent"]["task_name"]
                        self.assertNotIn(worker, owners)
                        owners.add(worker)
                        verified[job["id"]] = "accepted"
                    s = carry(s, result, verified=verified.copy())
                self.assertEqual(plan(s)["action"], "complete")
                self.assertEqual(len(owners), count)

    def test_last_investigation_check_does_not_become_a_primary_check(self):
        s = json.loads((ROOT / "references/example-investigation.json").read_text(encoding="utf-8"))
        s.update(requested_workers=3, free_slots=2)
        first = plan(s)
        reports = {
            job["id"]: {
                "worker": job["spawn_agent"]["task_name"],
                "verdict": "inconclusive",
                "evidence": "partial record",
                "challenge": "not observed",
            }
            for job in first["assignments"]
        }
        waiting = carry(s, first, verified=reports, free_slots=0)
        self.assertEqual(plan(waiting)["action"], "wait")
        final = plan(dict(waiting, free_slots=1))
        self.assertEqual(final["action"], "dispatch")
        self.assertNotIn("primary_check", final)
        self.assertEqual(final["assignments"][0]["id"], "observation-gap")
        self.assertNotIn(final["assignments"][0]["spawn_agent"]["task_name"], first["reserved"])

    def test_fail_before_drawing_if_the_total_number_of_names_cannot_fit(self):
        s = dict(ordinary(8, 3), requested_workers=8, agents=list(pick_names.NAMES[:-5]))
        with (
            patch.object(pick_names, "assign_names") as draw,
            self.assertRaisesRegex(ValueError, "8 fresh names"),
        ):
            plan(s)
        draw.assert_not_called()

    def test_an_exact_count_neither_creates_tasks_nor_bypasses_scope(self):
        for count in (True, 0, 1, 3, None, "2"):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "requested_workers"):
                plan(dict(ordinary(2, 1), requested_workers=count))
        s = dict(ordinary(2, 2), requested_workers=2)
        s["tasks"][0]["writes"] = ["spec"]
        first = plan(s)
        self.assertEqual(len(first["assignments"]), 1)
        self.assertEqual(first["deferred"]["t1"]["reason"], "ownership")
        self.assertEqual(
            plan(carry(s, first, running={"t0": first["task_state"]["t0"]["worker"]}))["action"], "wait"
        )

    def test_legacy_progress_cannot_satisfy_a_new_headcount(self):
        s = dict(ordinary(2, 1), requested_workers=2)
        for change in (
            {"verified": {"t0": "untracked"}},
            {"running": {"t0": "euler"}},
            {"failed": {"t0": "euler"}},
            {"reserved": {"euler": "t0"}},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "requested_workers"):
                plan(dict(s, **change))
        previous = plan(s)
        fresh = carry(s, previous)
        del fresh["requested_workers"]
        with self.assertRaisesRegex(ValueError, "assignment changed"):
            plan(fresh)
        altered = copy.deepcopy(carry(s, previous))
        worker = altered["task_state"]["t0"]["worker"]
        altered["reserved"][worker] = None
        altered["task_state"]["t0"].update(worker="primary", path=None)
        with self.assertRaisesRegex(ValueError, "native worker"):
            plan(altered)

    def test_failed_attempt_does_not_count_as_a_completed_worker(self):
        s = dict(ordinary(3, 3), requested_workers=3)
        first = plan(s)
        failed = first["task_state"]["t2"]["worker"]
        accepted = {"t0": "ok", "t1": "ok"}
        stop = plan(carry(s, first, verified=accepted, failed={"t2": failed}))
        self.assertEqual(stop["action"], "blocked")
        retry = plan(carry(s, stop, verified=accepted))
        self.assertEqual(retry["action"], "dispatch")
        worker = retry["assignments"][0]["spawn_agent"]["task_name"]
        self.assertNotIn(worker, first["reserved"])
        self.assertEqual(retry["task_state"]["t2"]["attempt"], 2)
        done = plan(
            carry(s, retry, verified={**accepted, "t2": {"worker": worker, "attempt": 2, "summary": "ok"}})
        )
        self.assertEqual(done["action"], "complete")
        self.assertEqual(len({r["worker"] for r in done["task_state"].values()}), 3)

    def test_worker_requirement_is_bound_to_the_investigation(self):
        s = json.loads((ROOT / "references/example-criteria.json").read_text(encoding="utf-8"))
        s["requested_workers"] = 4
        first = plan(s)
        changed = carry(s, first)
        del changed["requested_workers"]
        with self.assertRaisesRegex(ValueError, "context changed"):
            plan(changed)

    def test_conditional_pressure_is_not_a_hard_failure(self):
        s = dict(ordinary(4, 2), agents=list(pick_names.NAMES[:-3]))
        first = plan(s)
        warning = next(item for item in first["warnings"] if item["code"] == "name_pressure")
        self.assertTrue(warning["depends_on_batching"])
        self.assertEqual(first["action"], "dispatch")
        self.assertEqual(warning["available_names"], 1)
        worker = first["task_state"]["t1"]["worker"]
        partial = carry(s, first, running={"t1": worker}, verified={"t0": "ok"}, free_slots=1)
        next_wave = plan(partial)
        self.assertEqual([item["id"] for item in next_wave["assignments"]], ["t2"])
        end = plan(carry(s, next_wave, verified={"t0": "ok", "t1": "ok", "t2": "ok"}))
        self.assertEqual(end["primary"], "t3")

    def test_default_waits_for_final_handoff_instead_of_reusing_a_name(self):
        s = dict(ordinary(3, 2), agents=list(pick_names.NAMES[:-2]))
        first = plan(s)
        worker = first["task_state"]["t1"]["worker"]
        second = carry(s, first, running={"t1": worker}, verified={"t0": "checked"}, free_slots=1)
        with patch.object(pick_names, "assign_names") as draw:
            pending = plan(second)
            self.assertEqual(pending["action"], "wait")
            self.assertEqual(pending["deferred"]["t2"], {"reason": "awaiting_primary"})
            review = plan(carry(s, pending, verified={"t0": "checked"}))
            self.assertEqual(review["awaiting_review"], {"t1": worker})
            last = plan(carry(s, review, verified={"t0": "checked", "t1": "checked"}))
            self.assertEqual(last["primary"], "t2")
            draw.assert_not_called()


if __name__ == "__main__":
    unittest.main()
