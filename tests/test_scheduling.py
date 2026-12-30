"""Compare dispatch choices against small exhaustive oracles, independent of timing."""

from __future__ import annotations

import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()


def task(key, specialty=None, **kwargs):
    return dict(
        id=key,
        role="Engineer",
        objective=key,
        reads=["spec"],
        deliverable="report",
        verify="test",
        specialty=specialty,
        **kwargs,
    )


def plan(tasks, slots):
    return plan_dispatch.plan_wave({"free_slots": slots, "agents": [], "tasks": tasks}, PROFILES)


class SchedulingTests(unittest.TestCase):
    def test_every_five_task_conflict_graph_uses_the_available_parallelism(self):
        vertices = range(5)
        all_pairs = list(itertools.combinations(vertices, 2))
        for mask in range(1 << len(all_pairs)):
            pairs = {edge for bit, edge in enumerate(all_pairs) if mask & (1 << bit)}
            tasks = [task(f"t{i}", writes=[f"edge-{a}-{b}" for a, b in pairs if i in (a, b)]) for i in vertices]
            answer = plan(tasks, 3)
            chosen = {int(k["id"][1:]) for k in answer["assignments"]}
            if answer["action"] == "primary":
                chosen.add(int(answer["primary"][1:]))
            self.assertFalse(any(a in chosen and b in chosen for a, b in pairs))
            maximum = max(
                len(group)
                for n in (1, 2, 3)
                for group in itertools.combinations(vertices, n)
                if not any(a in group and b in group for a, b in pairs)
            )
            self.assertEqual(len(chosen), maximum, mask)
            self.assertEqual(len(chosen) + len(answer["deferred"]), 5)

    def test_reorder_does_not_cost_a_seat_or_a_specialist(self):
        items = [
            task("A", writes=["a"]),
            task("B", writes=["b"]),
            {**task("C"), "reads": ["a", "b"]},
            {**task("D"), "reads": ["a", "b"]},
            {**task("E"), "reads": ["a"]},
        ]
        for queue in (items, [items[k] for k in (0, 2, 1, 3, 4)]):
            self.assertEqual({j["id"] for j in plan(queue, 3)["assignments"]}, {"C", "D", "E"})
        methods = [
            "path-witness",
            "dependency-analysis",
            "phase-overlap",
            "missing-compensation",
            "independent-estimates",
            "noise-floor",
            "allowed-transitions",
            "round-trip",
            "tail-cases",
        ]
        for tags in (methods, methods[1:] + methods[:1]):
            result = plan([task(f"t{i}", tag) for i, tag in enumerate(tags)], 8)
            self.assertEqual(len(result["assignments"]), 8)
            self.assertEqual(sum(bool(j["matched_specialty"]) for j in result["assignments"]), 8)

    def test_higher_dependency_depth_still_beats_specialty(self):
        items = [task("matching", "testing"), task("gate"), task("after", needs=["gate"])]
        self.assertEqual(plan(items, 1)["assignments"][0]["id"], "gate")

    def test_interchangeable_tasks_both_get_a_chance_at_the_last_slot(self):
        tasks = [task("a", "testing"), task("b", "testing")]
        with mock.patch.object(plan_dispatch.secrets, "SystemRandom") as rand:
            rand.return_value.sample.side_effect = lambda population, n: list(population)[:n]
            self.assertEqual(plan(tasks, 1)["assignments"][0]["id"], "a")
            rand.return_value.shuffle.side_effect = lambda values: values.reverse()
            self.assertEqual(plan(tasks, 1)["assignments"][0]["id"], "b")

    def test_both_audit_examples_keep_all_matches_and_the_queued_specialist(self):
        for a, b, c, scarce in (
            ("boundary-testing", "lifecycle", "rounding-boundary", "planck"),
            ("measurement", "debugging", "benchmarking", "cavendish"),
        ):
            candidates = [n for n, p in PROFILES.items() if {a, b} & p["specialties"].keys()]
            with mock.patch.object(pick_names.secrets, "SystemRandom") as rand:
                for perm in itertools.permutations(candidates):
                    rand.return_value.sample.return_value = list(perm) + [
                        n for n in pick_names.NAMES if n not in perm
                    ]
                    for reverse in (False, True):
                        rand.return_value.shuffle.side_effect = (lambda v: v.reverse()) if reverse else None
                        result = plan([task("a", a), task("b", b), task("c", c)], 2)
                        self.assertEqual({j["matched_specialty"] for j in result["assignments"]}, {a, b})
                        self.assertNotIn(scarce, result["reserved"])
                        self.assertEqual(result["deferred"]["c"]["reason"], "capacity")

    def test_two_stage_matching_optimal_even_with_fallback(self):
        # All 3x3 eligibility graphs, two current tasks and one protected expert.
        names = ("newton", "curie", "bohr")
        tags = ("a", "b", "c")
        with mock.patch.object(pick_names, "NAMES", names):
            for mask in range(512):
                own = {
                    name: {t for j, t in enumerate(tags) if mask & (1 << (3 * i + j))}
                    for i, name in enumerate(names)
                }
                own["curie"].add("later")
                profiles = {name: {"specialties": opts} for name, opts in own.items()}
                for pair in (["a", "b"], ["a", None], ["c", "c"]):

                    def score(group, needs=pair, eligible=own):
                        return sum(t in eligible[n] for n, t in zip(group, needs)), int("curie" not in group)

                    chosen = pick_names.assign_names(pair, profiles, upcoming=["later"])
                    self.assertEqual(score(chosen), max(map(score, itertools.permutations(names, 2))), mask)

    @staticmethod
    def contention_fixture():
        # Two groups of three writers, four independent tasks and a shared
        # resource holder (t0). Replacing t0 with t1 and t2 frees one seat.
        edges = [(0, 1), (0, 2), (1, 3), (2, 6), (3, 4), (4, 5), (5, 3), (6, 7), (7, 8), (8, 6)]
        return [
            task(f"t{i}", writes=[f"shared/{a}_{b}" for a, b in edges if i in (a, b)])
            for i in range(13)
        ]

    def test_large_queue_recovers_a_seat_by_trading_one_holder_for_two(self):
        items = self.contention_fixture()
        result = plan(items, 8)
        selected = {job["id"] for job in result["assignments"]}
        self.assertEqual(len(selected), 8)
        self.assertTrue({"t1", "t2"} <= selected)
        self.assertNotIn("t0", selected)
        writes = [path for item in items if item["id"] in selected for path in item["writes"]]
        self.assertEqual(len(writes), len(set(writes)))

    def test_a_spare_seat_cannot_displace_the_only_match_or_the_critical_chain(self):
        for reason in ("specialist", "prerequisite"):
            with self.subTest(reason=reason):
                items = self.contention_fixture()
                if reason == "specialist":
                    items[0]["specialty"] = "testing"
                else:
                    items.append(task("later", needs=["t0"]))
                result = plan(items, 8)
                selected = {job["id"]: job["matched_specialty"] for job in result["assignments"]}
                self.assertIn("t0", selected)
                self.assertEqual(len(selected), 7)
                self.assertNotIn("later", selected)
                if reason == "specialist":
                    self.assertEqual(selected["t0"], "testing")

    def test_large_queue_preserves_path_exclusion_and_capacity(self):
        writers = [task(f"writer{i}", writes=[f"src/{i}"]) for i in range(32)]
        broad = {**task("reader"), "reads": ["src"]}
        result = plan([broad, *writers], 8)
        self.assertEqual(len(result["assignments"]), 8)
        self.assertEqual(result["deferred"]["reader"]["reason"], "ownership")
        self.assertEqual(len(result["deferred"]["reader"]["tasks"]), 8)
        self.assertEqual(len(result["deferred"]), 25)

    def test_two_queued_boundary_checks_both_keep_a_candidate(self):
        # Both queued tasks can use Bohr or Planck. Assigning Bohr to lifecycle
        # would leave them competing for Planck even though Dirac was free.
        items = [
            task("lifecycle", "lifecycle"), task("measure", "measurement"),
            task("low", "boundary-testing"), task("high", "boundary-testing"),
        ]
        with mock.patch.object(pick_names.secrets, "SystemRandom") as rng:
            rng.return_value.sample.side_effect = lambda pool, n: pool[:n]
            first = plan(items, 2)
            self.assertEqual(first["reserved"]["dirac"], "lifecycle")
            self.assertEqual(len(first["reserved"]), 2)
            self.assertEqual(set(first["deferred"]), {"low", "high"})
            self.assertFalse({"bohr", "planck"} & first["reserved"].keys())
            second = plan_dispatch.plan_wave(
                {
                    "tasks": items, "free_slots": 2, "agents": [], "reserved": first["reserved"],
                    "verified": {"lifecycle": "accepted", "measure": "accepted"},
                },
                PROFILES,
            )
            self.assertEqual({a["spawn_agent"]["task_name"] for a in second["assignments"]}, {"bohr", "planck"})

    def test_gated_work_keeps_both_boundary_specialists_without_booking_them(self):
        items = [
            task("prepare", "lifecycle"),
            task("low", "boundary-testing", needs=["prepare"]),
            task("high", "boundary-testing", needs=["prepare"]),
        ]
        data = {"tasks": items, "requested_workers": 3, "free_slots": 2, "agents": []}
        with mock.patch.object(pick_names.secrets, "SystemRandom") as rand:
            for order in itertools.permutations(("planck", "bohr", "dirac")):
                rank = {key: i for i, key in enumerate(order)}
                rand.return_value.sample.side_effect = (
                    lambda pool, n, r=rank: sorted(pool, key=lambda k: r.get(k, 3))[:n]
                )
                first = plan_dispatch.plan_wave(data, PROFILES)
                self.assertEqual(first["reserved"], {"dirac": "prepare"})
                self.assertEqual(list(first["task_state"]), ["prepare"])
                second = plan_dispatch.plan_wave(
                    dict(data, reserved=first["reserved"], task_state=first["task_state"], verified={"prepare": "ok"}),
                    PROFILES,
                )
                self.assertEqual({job["spawn_agent"]["task_name"] for job in second["assignments"]}, {"bohr", "planck"})

    def test_deferred_natural_language_requests_can_break_a_tie_without_issuing_a_task(self):
        for reason in ("dependencies", "ownership"):
            with self.subTest(reason=reason), mock.patch.object(pick_names.secrets, "SystemRandom") as rand:
                rand.return_value.sample.side_effect = lambda pool, n: list(pool[:n])
                gate = task("gate", writes=["shared"])
                review = task("review")
                del review["specialty"]
                review["objective"] = "查重复入账"
                if reason == "dependencies":
                    review["needs"] = ["gate"]
                else:
                    review["reads"] = ["shared"]
                data = {
                    "tasks": [gate, review, task("other", needs=["gate"])],
                    "free_slots": 2, "requested_workers": 3, "agents": [],
                }
                first = plan_dispatch.plan_wave(data, PROFILES)
                self.assertEqual(first["deferred"]["review"]["reason"], reason)
                self.assertNotIn("newton", first["reserved"])
                # A file conflict is discovered after ready tasks have been scored.
                # Once its writer is running, neither kind of blocked work is ready.
                worker = first["assignments"][0]["spawn_agent"]["task_name"]
                while_busy = plan_dispatch.plan_wave(
                    dict(data, reserved=first["reserved"], task_state=first["task_state"], running={"gate": worker}),
                    PROFILES,
                )
                self.assertEqual(while_busy["action"], "wait")
                self.assertNotIn("review", while_busy.get("specialty_hints", {}))
                self.assertNotIn("specialty", review)
                self.assertEqual(list(first["task_state"]), ["gate"])
                next_wave = plan_dispatch.plan_wave(
                    dict(data, reserved=while_busy["reserved"], task_state=while_busy["task_state"],
                         verified={"gate": "ok"}),
                    PROFILES,
                )
                self.assertEqual(next_wave["reserved"]["newton"], "review")

    def test_unblocked_queue_has_priority_over_a_future_specialist(self):
        with mock.patch.object(pick_names.secrets, "SystemRandom") as rand:
            rand.return_value.sample.side_effect = lambda pool, n: list(pool[:n])
            data = [
                task("gate", "lifecycle"),
                task("ready", "allowed-transitions"),
                task("later", "missing-compensation", needs=["gate"]),
            ]
            first = plan(data, 1)
            self.assertEqual(first["reserved"], {"dirac": "gate"})
            self.assertEqual(first["deferred"]["ready"]["reason"], "capacity")
            self.assertEqual(first["deferred"]["later"]["reason"], "dependencies")

    def test_no_speculative_phrase_matching_when_there_is_no_dispatch(self):
        later = task("later", needs=["gate"])
        del later["specialty"]
        later["objective"] = "查重复入账"
        snapshot = {"tasks": [task("gate"), later], "agents": [], "free_slots": 1}
        with mock.patch.object(pick_names, "match_cues", wraps=pick_names.match_cues) as match:
            self.assertEqual(plan_dispatch.plan_wave(snapshot, PROFILES)["action"], "primary")
            full = dict(snapshot, free_slots=0, requested_workers=2)
            self.assertEqual(plan_dispatch.plan_wave(full, PROFILES)["action"], "wait")
            match.assert_not_called()
            available = dict(full, free_slots=1)
            self.assertEqual(plan_dispatch.plan_wave(available, PROFILES)["action"], "dispatch")
            self.assertIn(later["objective"], [call.args[0] for call in match.call_args_list])

    def test_running_out_of_names_is_visible_before_sending_the_first_wave(self):
        snapshot = {
            "tasks": [task(f"task{i}") for i in range(8)],
            "agents": list(pick_names.NAMES[:-5]), "free_slots": 3,
        }
        result = plan_dispatch.plan_wave(snapshot, PROFILES)
        self.assertEqual(len(result["assignments"]), 3)
        self.assertEqual(len(result["reserved"]), len(pick_names.NAMES) - 2)
        self.assertIn({
            "code": "name_pressure", "free_slots": 3, "queued": 5, "available_names": 2, "projected_names": 5,
        }, result["warnings"])
        self.assertEqual(len(result["task_state"]), 3)
        accepted = {job["id"]: "done" for job in result["assignments"]}
        with self.assertRaisesRegex(ValueError, "only 2 names available"):
            plan_dispatch.plan_wave(dict(snapshot, verified=accepted, reserved=result["reserved"],
                                         task_state=result["task_state"]), PROFILES)

    def test_name_projection_accounts_for_a_final_primary_and_avoids_unstable_queues(self):
        for slots in (1, 2, 4):
            data = {
                "tasks": [task(f"t{i}") for i in range(5)],
                "agents": list(pick_names.NAMES[:-4]), "free_slots": slots,
            }
            result = plan_dispatch.plan_wave(data, PROFILES)
            self.assertNotIn("name_pressure", {w["code"] for w in result.get("warnings", [])})
        data["agents"] = list(pick_names.NAMES[:-2])
        data["free_slots"] = 1
        for variant in (
            {"running": {"t0": pick_names.NAMES[0]}},
            {"tasks": [*data["tasks"], task("later", needs=["t0"])]},
            {"tasks": [*data["tasks"], task("shared", writes=["spec"])]},
        ):
            with self.subTest(variant=variant):
                result = plan_dispatch.plan_wave({**data, **variant}, PROFILES)
                self.assertNotIn("name_pressure", {w["code"] for w in result.get("warnings", [])})

    def test_every_three_by_three_queue_matches_a_permutation_oracle(self):
        names = ("curie", "bohr", "dirac")
        tags = ("a", "b", "c")
        orders = list(itertools.permutations(names))
        with mock.patch.object(pick_names, "NAMES", names):
            for mask in range(512):
                allowed = {
                    name: {tag for j, tag in enumerate(tags) if mask & (1 << (3 * i + j))}
                    for i, name in enumerate(names)
                }
                profiles = {n: {"specialties": opts} for n, opts in allowed.items()}
                for slots in (1, 2):
                    def score(order, limit=slots, eligibility=allowed):
                        hits = [tag in eligibility[n] for tag, n in zip(tags, order)]
                        return sum(hits[:limit]), sum(hits[limit:])

                    selected = pick_names.assign_names(tags[:slots], profiles, upcoming=tags[slots:])
                    completions = [order for order in orders if order[:slots] == tuple(selected)]
                    self.assertEqual(max(map(score, completions)), max(map(score, orders)), (mask, slots))

    def test_queue_pressure_cannot_cost_a_current_match_or_a_generalist(self):
        result = pick_names.assign_names(
            [None, "state-trace"], PROFILES, excluded=set(pick_names.NAMES) - {"newton", "bohr", "turing"},
            upcoming=["state-trace", "unknown", "allowed-transitions", "paired-records"] * 4,
        )
        self.assertEqual(result[1], "turing")
        self.assertIn(result[0], ("bohr", "newton"))


if __name__ == "__main__":
    unittest.main()
