#!/usr/bin/env python3
"""Plan one wave from a JSON snapshot. No agents are created and no state is saved."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath, PureWindowsPath

if __name__ == "__main__" and not __package__:
    # Resolve only the packaged helper, including when launched via a symlink with -I.
    sys.dont_write_bytecode = True
    helper = Path(__file__).resolve().with_name("pick_names.py")
    if not helper.is_file():
        print("error: missing scripts/pick_names.py", file=sys.stderr)
        raise SystemExit(2)
    sys.path.insert(0, str(helper.parent))
    try:
        import pick_names
    except (OSError, ImportError, SyntaxError, NameError, RuntimeError) as error:
        print(f"error: cannot load scripts/pick_names.py ({type(error).__name__})", file=sys.stderr)
        raise SystemExit(2) from None
elif __package__:
    from . import pick_names
else:
    import pick_names


PLAN_FIELDS = {"tasks", "free_slots", "agents", "reserved", "verified", "running", "failed", "constraints"}
REQUIRED = ("id", "role", "objective", "deliverable", "verify")
TASK_FIELDS = {*REQUIRED, "scope", "constraints", "reads", "writes", "needs", "specialty"}


class PlanError(ValueError):
    """A plan violates the dispatch contract."""


def strings(value: object, field: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
        raise PlanError(f"{field} must be an array of nonempty strings")
    return value


def resource(path: str) -> PurePosixPath:
    """Normalize literal workspace paths without accessing the user's files."""
    normalized = PurePosixPath(unicodedata.normalize("NFC", path.replace("\\", "/")).casefold())
    if (
        normalized.is_absolute()
        or PureWindowsPath(path).drive
        or ".." in normalized.parts
        or any(c in path for c in "*?[]\n\r\0")
        or path.strip() != path
    ):
        raise PlanError("use literal workspace-relative paths without globs or '..'")
    return normalized


def parse_tasks(items: object) -> dict:
    if not isinstance(items, list) or not items:
        raise PlanError("tasks must be a nonempty array")
    tasks = {}
    for index, task in enumerate(items):
        if not isinstance(task, dict) or task.keys() - TASK_FIELDS:
            raise PlanError(f"invalid task or unknown field at tasks[{index}]")
        for field in REQUIRED:
            if not isinstance(task.get(field), str) or not task[field].strip():
                raise PlanError(f"tasks[{index}] needs a nonempty {field}")
        key = task["id"]
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", key) or key in tasks:
            raise PlanError(f"invalid or duplicate task id at tasks[{index}]")
        for field in ("scope", "constraints"):
            if not isinstance(task.get(field, ""), str):
                raise PlanError(f"{key}.{field} must be text")
        tag = task.get("specialty")
        if tag is not None and not pick_names.is_tag(tag):
            raise PlanError(f"invalid specialty for {key}")
        reads = strings(task.get("reads"), f"{key}.reads")
        writes = strings(task.get("writes", []), f"{key}.writes")
        needs = strings(task.get("needs", []), f"{key}.needs")
        if not (reads or writes or task.get("scope", "").strip()):
            raise PlanError(f"{key} needs a scope for non-file work")
        if len(set(needs)) != len(needs):
            raise PlanError(f"duplicate dependency for {key}")
        tasks[key] = dict(
            task, needs=needs, writes=writes, inputs=set(map(resource, reads)), outputs=set(map(resource, writes))
        )
    for key, task in tasks.items():
        if set(task["needs"]) - tasks.keys():
            raise PlanError(f"unknown dependency for {key}")
    return tasks


def writes_overlap(writer: dict, other: dict) -> bool:
    return any(
        path.is_relative_to(access) or access.is_relative_to(path)
        for path in writer["outputs"]
        for access in other["inputs"] | other["outputs"]
    )


def conflicts(a: dict, b: dict) -> bool:
    return writes_overlap(a, b) or writes_overlap(b, a)


def task_depths(tasks: dict) -> dict[str, int]:
    """Length of the longest remaining chain each task can unlock."""
    try:
        order = list(TopologicalSorter({k: t["needs"] for k, t in tasks.items()}).static_order())
    except CycleError as error:
        raise PlanError("dependency cycle: " + " -> ".join(error.args[1])) from None
    depth = dict.fromkeys(tasks, 1)
    for key in reversed(order):
        for parent in tasks[key]["needs"]:
            depth[parent] = max(depth[parent], depth[key] + 1)
    return depth


def reservations(snapshot: dict, tasks: dict, running: dict, failed: dict, verified: dict) -> tuple[dict, dict]:
    """Carry a name-to-task binding until the parent accepts or rejects the result."""
    records = snapshot.get("reserved", {})
    if not isinstance(records, dict) or records.keys() - set(pick_names.NAMES):
        raise PlanError("reserved must map scientist codenames to unresolved task IDs or null")
    reserved = records.copy()
    bound = {}
    for name, key in records.items():
        if key is not None:
            if not isinstance(key, str) or key not in tasks or key in bound:
                raise PlanError("invalid or duplicate reserved task")
            bound[key] = name

    for key, path in (running | failed).items():
        name = path.rsplit("/", 1)[-1]
        if name not in pick_names.NAMES or bound.get(key, name) != name or reserved.get(name) not in (None, key):
            raise PlanError("worker identities conflict with the reserved tasks")
        reserved[name] = key

    agents = snapshot.get("agents")
    if not isinstance(agents, list):
        raise PlanError("supply agents from list_agents, using [] for an empty session")
    for item in agents:
        path = item.get("agent_name") if isinstance(item, dict) else item
        if not isinstance(path, str) or not path.strip():
            raise PlanError("agents must contain task paths or native agent_name entries")
        for part in path.strip().casefold().split("/"):
            if part in pick_names.NAMES:
                reserved.setdefault(part, None)
    review = {}
    for name, key in reserved.items():
        if key in verified or key in failed:
            reserved[name] = None
        elif key is not None and key not in running:
            review[key] = name
    return reserved, review


def assignment(task: dict, name: str, profile: dict, verified: dict, constraints: str) -> dict:
    tag = task.get("specialty")
    work = profile.get("specialties", {}).get(tag)
    scope = task.get("scope", "")
    if task["reads"]:
        scope += " Read inputs: " + ", ".join(task["reads"])
    ownership = "Edit only " + ", ".join(task["writes"]) if task["writes"] else "Read-only"
    limits = [ownership + ". Do not delegate further.", constraints, task.get("constraints", "")]
    lines = [
        f"Professional role: {task['role']}",
        f"Objective: {task['objective']}",
        f"Scope: {scope.strip() or ownership}",
        "Constraints: " + " ".join(filter(None, limits)),
        *(f"Verified input ({key}): {verified[key]}" for key in task["needs"]),
        f"Deliverable: {task['deliverable']}",
        f"Verification: {task['verify']}",
    ]
    if profile.get("personality"):
        lines.append("Working style (advisory only): " + profile["personality"])
    basis = None
    if work:
        lines.append("Suggested method within scope: " + work["method"])
        basis = {
            "scientist": profile["name"],
            "field": work["field"],
            "achievement": work["achievement"],
            "source": work["source"],
        }
    return {
        "id": task["id"],
        "matched_specialty": tag if work else None,
        "basis": basis,
        "spawn_agent": {"task_name": name, "message": "\n".join(lines)},
    }


def ready_tasks(tasks: dict, verified: dict, active: dict, failed: dict) -> tuple[list[str], dict]:
    """Only stopped workers release read access. Their partial writes still need review."""
    seen = set()
    for state in (verified, active, failed):
        seen.update(state)
    for key in seen:
        if set(tasks[key]["needs"]) - verified.keys():
            raise PlanError(f"{key} started before its dependencies were verified")
    if any(conflicts(tasks[a], tasks[b]) for a in active for b in active if a != b):
        raise PlanError("unfinished tasks have conflicting ownership; reconcile before dispatch")

    deferred = {key: {"reason": "failed"} for key in failed}
    ready = []
    for key, task in tasks.items():
        if key in seen:
            continue
        unmet = [dep for dep in task["needs"] if dep not in verified]
        holders = [k for k in active if conflicts(task, tasks[k])]
        holders.extend(k for k in failed if writes_overlap(tasks[k], task))
        if unmet:
            deferred[key] = {"reason": "dependencies", "tasks": unmet}
        elif holders:
            deferred[key] = {"reason": "ownership", "tasks": holders}
        else:
            ready.append(key)
    return ready, deferred


def plan_wave(snapshot: dict, profiles: dict) -> dict:
    """Choose compatible tasks first. Assign identities only for the current wave."""
    if not isinstance(snapshot, dict) or snapshot.keys() - PLAN_FIELDS:
        raise PlanError("invalid plan or unknown plan field")
    slots = snapshot.get("free_slots")
    if type(slots) is not int or slots < 0:
        raise PlanError("free_slots must be the current nonnegative number of free worker slots")
    constraints = snapshot.get("constraints", "")
    if not isinstance(constraints, str):
        raise PlanError("constraints must be text")
    tasks = parse_tasks(snapshot.get("tasks"))
    depth = task_depths(tasks)
    verified, running, failed = (snapshot.get(field, {}) for field in ("verified", "running", "failed"))
    seen = set()
    for state in (verified, running, failed):
        if not isinstance(state, dict) or state.keys() - tasks.keys() or seen.intersection(state):
            raise PlanError("verified, running and failed must refer to disjoint, known task IDs")
        if not all(isinstance(v, str) and v.strip() for v in state.values()):
            raise PlanError("provide a verified handoff or a canonical worker path for each task state")
        seen.update(state)
    reserved, review = reservations(snapshot, tasks, running, failed, verified)
    active = running | review
    ready, deferred = ready_tasks(tasks, verified, active, failed)

    # Prefer less contested work, then longer chains. Input order breaks ties.
    neighbors = {a: {b for b in ready if a != b and conflicts(tasks[a], tasks[b])} for a in ready}
    ordered = sorted(ready, key=lambda k: (len(neighbors[k]), -depth[k]))
    # If even the least contested task conflicts with every other one, no pair can run together.
    serial = bool(ordered) and not active and len(neighbors[ordered[0]]) == len(ordered) - 1
    limit = 1 if serial else slots
    chosen = []
    for key in ordered:
        owners = [k for k in chosen if k in neighbors[key]]
        if owners:
            deferred[key] = {"reason": "ownership", "tasks": owners}
        elif len(chosen) >= limit:
            deferred[key] = {"reason": "capacity"}
        else:
            chosen.append(key)

    result = {"assignments": [], "deferred": deferred, "awaiting_review": review}
    if len(verified) == len(tasks):
        result["action"] = "complete"
    elif not chosen and review:
        result["action"] = "review"
    elif not chosen:
        result["action"] = "wait" if ready or running else "blocked"
    elif serial:
        result.update(action="primary", primary=chosen[0])
    else:
        result["action"] = "dispatch"
        tags = [tasks[key].get("specialty") for key in chosen]
        names = pick_names.assign_names(tags, profiles, reserved)
        if (
            len(names) != len(chosen)
            or len(set(names)) != len(names)
            or set(names) - (set(pick_names.NAMES) - reserved.keys())
        ):
            raise PlanError("name helper returned missing, duplicate or unavailable codenames")
        result["assignments"] = [
            assignment(tasks[key], name, profiles.get(name, {}), verified, constraints)
            for key, name in zip(chosen, names)
        ]
        reserved.update(zip(names, chosen))
    result["reserved"] = reserved
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--catalog", action="store_true", help="show available task tags by codename")
    source.add_argument("plan", nargs="?", default="-", help="UTF-8 JSON file, or - for stdin")
    args = parser.parse_args()
    try:
        profiles = pick_names.load_profiles()
        if args.catalog:
            result = {name: sorted(entry["specialties"]) for name, entry in profiles.items()}
        else:
            raw = sys.stdin.buffer.read() if args.plan == "-" else Path(args.plan).read_bytes()
            snapshot = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pick_names.unique_keys)
            result = plan_wave(snapshot, profiles)
    except (OSError, UnicodeError) as error:
        print(f"error: cannot read UTF-8 plan or profiles ({type(error).__name__})", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
