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

    def test_large_queue_preserves_path_exclusion_and_capacity(self):
        writers = [task(f"writer{i}", writes=[f"src/{i}"]) for i in range(32)]
        broad = {**task("reader"), "reads": ["src"]}
        result = plan([broad, *writers], 8)
        self.assertEqual(len(result["assignments"]), 8)
        self.assertEqual(result["deferred"]["reader"]["reason"], "ownership")
        self.assertEqual(len(result["deferred"]["reader"]["tasks"]), 8)
        self.assertEqual(len(result["deferred"]), 25)


if __name__ == "__main__":
    unittest.main()
