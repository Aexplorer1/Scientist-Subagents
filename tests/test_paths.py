"""Compare the path index with pairwise ownership checks on normalized paths."""

import itertools
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import plan_dispatch


def access(read, write):
    return {"inputs": {plan_dispatch.resource(p) for p in read},
            "outputs": {plan_dispatch.resource(p) for p in write}}


def reference(writer, task):
    return any(
        w.is_relative_to(path) or path.is_relative_to(w)
        for w in writer["outputs"]
        for path in task["inputs"] | task["outputs"]
    )


class PathIndexTests(unittest.TestCase):
    def test_equal_nested_sibling_and_mixed_accesses_match_pairwise_reference(self):
        paths = [".", "lib", "lib2", "lib/b", "lib/b-1", "lib/b/c", "LIB//B/./C",
                 "lib/d", "res/caf\u00e9", "RES\\cafe\u0301/file", "config.json", "配置/说明.md"]
        tasks = {}
        for i, path in enumerate(paths):
            tasks[f"r{i}"] = access([path], [])
            tasks[f"w{i}"] = access([], [path])
            tasks[f"rw{i}"] = access([path], [path, paths[(i + 3) % len(paths)]])
        for order in (list(tasks), list(reversed(tasks)), list(tasks)[::3], list(tasks)[1::3]):
            expected = {key: set() for key in order}
            for a, b in itertools.combinations(order, 2):
                for k, other in ((a, b), (b, a)):
                    match = reference(tasks[k], tasks[other])
                    self.assertEqual(plan_dispatch.writes_overlap(tasks[k], tasks[other]), match)
                    if match:
                        expected[k].add(other)
                        expected[other].add(k)
            self.assertEqual(plan_dispatch.conflict_graph(order, tasks), expected)

    def test_a_write_to_an_ancestor_and_descendant_does_not_create_self_edges(self):
        data = {
            "owner": access(["src/a"], ["src", "src/a/b"]),
            "reader": access(["src/a/b/c", "src/a"], []),
            "sibling": access(["src2/a"], ["src2"]),
            "deferred": access([], ["."]),
        }
        graph = plan_dispatch.conflict_graph(["reader", "sibling", "owner"], data)
        self.assertEqual(graph, {"owner": {"reader"}, "reader": {"owner"}, "sibling": set()})
        self.assertEqual(plan_dispatch.conflict_graph([], data), {})


if __name__ == "__main__":
    unittest.main()
