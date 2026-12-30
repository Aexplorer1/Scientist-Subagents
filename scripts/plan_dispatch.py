#!/usr/bin/env python3
"""Plan one wave from a JSON snapshot. No agents are created and no state is saved."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import unicodedata
from collections import defaultdict
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from itertools import zip_longest
from pathlib import Path, PurePosixPath, PureWindowsPath

if __name__ == "__main__" and not __package__:
    # Resolve only the packaged helper, including when launched via a symlink with -I.
    sys.dont_write_bytecode = True
    folder = Path(__file__).resolve().parent
    for module in ("pick_names.py", "review_state.py"):
        if not (folder / module).is_file():
            print(f"error: missing scripts/{module}", file=sys.stderr)
            raise SystemExit(2)
    sys.path.insert(0, str(folder))
    try:
        import pick_names
        import review_state
    except (OSError, ImportError, SyntaxError, NameError, RuntimeError) as error:
        print(f"error: cannot load planning helpers ({type(error).__name__})", file=sys.stderr)
        raise SystemExit(2) from None
elif __package__:
    from . import pick_names, review_state
else:
    import pick_names
    import review_state


PlanError = review_state.PlanError
PLAN_FIELDS = {
    "tasks",
    "investigation",
    "free_slots",
    "delegate_single",
    "requested_workers",
    "agents",
    "reserved",
    "review_state",
    "task_state",
    "parent_path",
    "unsent",
    "verified",
    "running",
    "failed",
    "constraints",
}
REQUIRED = ("id", "role", "objective", "deliverable", "verify")
TASK_FIELDS = {*REQUIRED, "scope", "constraints", "reads", "writes", "needs", "specialty", "focus"}


def validate_focus(key: str, detail: object) -> None:
    if (
        not isinstance(detail, dict)
        or not detail
        or detail.keys() - {"question", "method", "evidence", "challenge"}
        or not all(
            isinstance(value, str) and value.strip() and value.splitlines() == [value]
            for value in detail.values()
        )
    ):
        raise PlanError(f"invalid engineering focus for {key}")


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
        if "focus" in task:
            validate_focus(key, task["focus"])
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


def infer_specialties(tasks: dict, checks: dict, constraints: str) -> dict:
    """Resolve task-local cues. Explicit choices never turn off scope checks."""
    hints = {}
    cache = {}
    shared_limit = pick_names.narrow_scope(constraints)
    for key, task in tasks.items():
        if "specialty" not in task:
            matches = {}
            for field in ("deliverable", "objective"):
                text = task[field]
                if text not in cache:
                    cache[text] = pick_names.match_cues(text, checks)
                for method, cues in cache[text].items():
                    matches.setdefault(method, {})[field] = cues
            if matches:
                selected = (
                    next(iter(matches)) if len(matches) == 1
                    else pick_names.named_artifact(task["deliverable"], matches, checks)
                )
                hints[key] = {"suggested_specialty": selected, "candidates": matches}
                if selected:
                    if len(matches) > 1:
                        hints[key]["selected_by"] = "named_artifact"
                    task["specialty"] = selected
                    task["inferred"] = True
        if not task.get("specialty") or "focus" in task:
            continue
        # A constraint may narrow a prompt but cannot nominate a specialist.
        if shared_limit or any(
            pick_names.narrow_scope(task.get(field, ""))
            for field in ("objective", "deliverable", "constraints", "scope", "verify")
        ):
            hints.setdefault(key, {})["needs_focus"] = True
            task["needs_focus"] = True
    return hints


def writes_overlap(writer: dict, other: dict) -> bool:
    """Compare normalized path components, including the empty tuple for workspace root."""
    if not writer["outputs"]:
        return False
    accesses = other["inputs"] | other["outputs"]
    for path in writer["outputs"]:
        for access in accesses:
            depth = min(len(path.parts), len(access.parts))
            if path.parts[:depth] == access.parts[:depth]:
                return True
    return False


def conflict_graph(ready: list[str], tasks: dict) -> dict[str, set[str]]:
    """Compare only equal or nested resources. Read-only siblings never conflict."""
    neighbors = {key: set() for key in ready}
    if not any(tasks[key]["outputs"] for key in ready):
        return neighbors
    owners, writers = defaultdict(set), defaultdict(set)
    for key in ready:
        for path in tasks[key]["inputs"] | tasks[key]["outputs"]:
            owners[path.parts].add(key)
        for path in tasks[key]["outputs"]:
            writers[path.parts].add(key)

    def link(a, b):
        if not a or not b:
            return
        for key in a:
            neighbors[key].update(b)
        for key in b:
            neighbors[key].update(a)

    # Sorting tuples puts every directory before its descendants, and keeps
    # those descendants contiguous. Only ancestors on the current path matter.
    ancestors = []
    for path in sorted(owners):
        while ancestors and path[:len(ancestors[-1])] != ancestors[-1]:
            ancestors.pop()
        write_here = writers.get(path, ())
        link(write_here, owners[path])
        for parent in ancestors:
            link(write_here, owners[parent])
            link(writers.get(parent, ()), owners[path])
        ancestors.append(path)
    for key, adjacent in neighbors.items():
        adjacent.discard(key)
    return neighbors


def repeated_tasks(tasks: dict, ready: list[str]) -> list[dict]:
    """Flag repeated read-only briefs. The parent may want deliberate replication."""
    groups = {}
    for key in ready:
        task = tasks[key]
        if task["writes"]:
            continue
        # Reading the same file is normal. Different tests on that file are useful.
        signature = (
            frozenset(task["inputs"]), frozenset(task["needs"]), task.get("specialty"),
            tuple(sorted(task.get("focus", {}).items())),
            *(task.get(field, "").strip() for field in ("scope", "objective", "constraints", "deliverable", "verify")),
        )
        groups.setdefault(signature, []).append(key)
    return [{"code": "repeated_read_only_task", "tasks": ids} for ids in groups.values() if len(ids) > 1]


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


def _canonical(parent: str, path: str) -> str:
    return path if path.startswith("/") else f"{parent}/{path}"


def _native_names(agents: object, parent: str):
    """Distinguish names anywhere in the tree from children of this particular parent."""
    if not isinstance(agents, list):
        raise PlanError("supply agents from list_agents, using [] for an empty session")
    known = {}
    direct = set()
    busy = set()
    for item in agents:
        path = item.get("agent_name") if isinstance(item, dict) else item
        if not isinstance(path, str) or not path.strip():
            raise PlanError("agents must contain task paths or native agent_name entries")
        normalized = _canonical(parent, path.strip().casefold())
        if normalized.startswith(parent + "/"):
            child = normalized[len(parent) + 1 :].split("/")[0]
            direct.add(child)
            if (
                isinstance(item, dict)
                and normalized == f"{parent}/{child}"
                and item.get("agent_status") in ("running", "pending_init")
            ):
                busy.add(child)
        for part in normalized.split("/"):
            if part in pick_names.NAMES:
                known[part] = None
    return known.keys(), direct, busy


def _bindings(records: dict, tasks: dict, workers: dict, parent: str) -> tuple[dict, dict]:
    if not isinstance(records, dict) or records.keys() - set(pick_names.NAMES):
        raise PlanError("reserved must map scientist codenames to unresolved task IDs or null")
    reserved = records.copy()
    bound = {}
    for name, key in records.items():
        if key is not None:
            if not isinstance(key, str) or key not in tasks or key in bound:
                raise PlanError("invalid or duplicate reserved task")
            bound[key] = name

    for key, path in workers.items():
        name = path.rsplit("/", 1)[-1]
        if _canonical(parent, path) != f"{parent}/{name}":
            raise PlanError("worker path does not match parent_path")
        if name not in pick_names.NAMES or bound.get(key, name) != name or reserved.get(name) not in (None, key):
            raise PlanError("worker identities conflict with the reserved tasks")
        reserved[name] = key

    return reserved, bound


def reservations(
    snapshot: dict, tasks: dict, running: dict, failed: dict, verified: dict
) -> tuple[dict, dict, set]:
    """Carry a name-to-task binding until the parent accepts or rejects the result."""
    parent = snapshot.get("parent_path", "/root")
    reserved, bound = _bindings(snapshot.get("reserved", {}), tasks, running | failed, parent)
    known, direct, busy = _native_names(snapshot.get("agents"), parent)
    for name in known:
        reserved.setdefault(name, None)
    receipts = snapshot.get("review_state", {}).get("checks", snapshot.get("task_state", {}))
    for key, name in bound.items():
        phase = receipts.get(key, {}).get("phase")
        if name in busy and key in verified and phase != "verified":
            raise PlanError(f"{key} is still running in the native list. Refresh status before verification")
        if name in busy and key in failed and phase == "running":
            raise PlanError(f"{key} is still running. Confirm it stopped before marking it failed")
    # A rejected call consumes its name. Only later proposals that never reached
    # the host may be released. Absence from list_agents alone proves nothing.
    released = set()
    for key in strings(snapshot.get("unsent", []), "unsent"):
        if (
            key not in bound
            or key in running
            or key in failed
            or key in verified
            or bound[key] in direct
            or key in released
        ):
            raise PlanError("unsent must identify untouched proposals, never attempted or known workers")
        released.add(key)
        if bound[key] in known:
            # An unrelated branch keeps the name, but never owned this task.
            reserved[bound[key]] = None
        else:
            del reserved[bound[key]]
    review = {}
    for name, key in reserved.items():
        if key in verified or key in failed:
            reserved[name] = None
        elif key is not None and key not in running:
            review[key] = name
    return reserved, review, direct


def assignment(
    task: dict, name: str, profiles: dict, verified: dict, constraints: str, *, checks: dict | None = None
) -> dict:
    profile = profiles.get(name, {})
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
    basis = None
    if work:
        lines.append("Working style (advisory only): " + profile["personality"])
        basis = {
            "scientist": profile["name"],
            "field": work["field"],
            "achievement": work["achievement"],
            "source": work["source"],
        }
    fallback = None
    if checks is not None and not task.get("needs_focus"):
        guidance = {}
        # In ordinary tasks a focus is the entire tailored advice. Filling
        # omissions here could reintroduce experiments the user excluded.
        if "focus" in task:
            guidance = task["focus"]
        elif work:
            guidance = {"method": work["method"], **work.get("check", {})}
        elif tag and (method_id := pick_names.unique_method(profiles, tag)):
            # Preserve the method, never attribute the original worker's
            # credentials or personality to a replacement.
            guidance = checks[method_id]
            fallback = {"id": method_id, "origin": guidance["codename"], "source": guidance["source"]}
        for field, label in (
            ("question", "Question if relevant"),
            ("requires", "Check for these inputs within scope and flag gaps"),
            ("method", "Suggested method within scope"),
            ("evidence", "Evidence within the requested deliverable"),
            ("challenge", "Challenge the conclusion"),
            ("limit", "Limit of this method"),
        ):
            if field in guidance:
                lines.append(f"{label}: {guidance[field]}")
    return {
        "id": task["id"],
        "matched_specialty": tag if work else None,
        "basis": basis,
        **({"fallback_method": fallback} if fallback else {}),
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

    if any(writes_overlap(tasks[a], tasks[b]) for a in failed for b in active):
        raise PlanError("unfinished work conflicts with possible writes from a stopped worker")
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


def expand_criteria(request: dict) -> dict:
    """Put one check per required criterion in the first pass, preserving each local order."""
    if not isinstance(request, dict) or "criteria" not in request:
        return request
    criteria = request["criteria"]
    if "checks" in request or not isinstance(criteria, list) or len(criteria) < 2:
        raise PlanError("use checks or at least two required criteria, never both")
    ids, claims = set(), set()
    for part in criteria:
        if not isinstance(part, dict) or part.keys() != {"id", "claim", "checks"}:
            raise PlanError("each criterion needs an id, claim and checks")
        key, claim = part["id"], part["claim"]
        if not pick_names.is_tag(key) or key in ids:
            raise PlanError("each criterion needs a distinct lowercase ID")
        if not isinstance(claim, str) or not claim.strip() or claim.splitlines() != [claim]:
            raise PlanError("each criterion needs a nonempty single-line claim")
        normalized = " ".join(claim.split()).casefold()
        if normalized in claims or not strings(part["checks"], "criterion checks"):
            raise PlanError("each criterion needs a distinct claim and at least one check")
        ids.add(key)
        claims.add(normalized)
    rounds = zip_longest(*(part["checks"] for part in criteria))
    checks = [key for group in rounds for key in group if key is not None]
    if len(checks) != len(set(checks)):
        raise PlanError("each check can belong to only one criterion")
    return dict(request, checks=checks)


def criteria_by_method(request: dict) -> dict:
    return {key: part for part in request.get("criteria", []) for key in part["checks"]}


def investigation_methods(request: dict, profiles: dict) -> dict:
    """Adapt questions to the engineering case without changing access or attribution."""
    if not isinstance(request, dict) or request.keys() - {
        "claim",
        "checks",
        "criteria",
        "reads",
        "scope",
        "fork_turns",
        "evidence_version",
        "focus",
    }:
        raise PlanError("invalid investigation fields")
    if "fork_turns" in request and request["fork_turns"] != "none":
        raise PlanError("omit fork_turns for host defaults or request a fresh context with 'none'")
    claim = request.get("claim")
    if not isinstance(claim, str) or not claim.strip():
        raise PlanError("investigation requires a specific claim")
    keys = strings(request.get("checks"), "checks")
    if len(keys) < 2 or len(keys) != len(set(keys)):
        raise PlanError("select at least two different check IDs")
    methods = pick_names.methods(profiles)
    if set(keys) - methods.keys():
        raise PlanError("unknown check ID. Use --methods to list the available checks")
    focus = request.get("focus", {})
    if not isinstance(focus, dict) or focus.keys() - set(keys):
        raise PlanError("focus must be keyed by selected check IDs")
    for key, detail in focus.items():
        validate_focus(key, detail)
        methods[key].update(detail)
    return methods


def investigation_tasks(request: dict, methods: dict) -> list[dict]:
    """Turn a claim into independent read-only checks, keeping the method stable across retries."""
    parts = criteria_by_method(request)
    tasks = []
    for key in request["checks"]:
        check = methods[key]
        if key in parts:
            part = parts[key]
            target = f"Assess only the following required criterion [{part['id']}] within scope: {part['claim']}"
        else:
            target = f"Assess this claim within the given scope: {request['claim']}"
        limit = " Limit of this method: " + check["limit"] if check.get("limit") else ""
        # The question belongs to the task. An unavailable scientist must not erase it.
        tasks.append(
            {
                "id": key,
                "specialty": key,
                "role": f"Independent reviewer ({key})",
                "objective": f"{target}\nQuestion: {check['question']}",
                "reads": request.get("reads"),
                "scope": request.get("scope", ""),
                "constraints": "Use only the supplied evidence. Do not assume the claim or infer missing records.",
                "deliverable": check["evidence"] + " Return one JSON object with three nonempty string fields. "
                "Use verdict (supports, refutes or inconclusive), evidence (with locations) "
                "and challenge (countercheck outcome or limit).",
                "verify": check["method"] + " " + check["challenge"] + limit,
            }
        )
    return tasks


def verdict_summary(keys: list[str], findings: dict) -> dict:
    """Only reports about the very same assertion can contradict one another."""
    groups = {"supports": [], "refutes": [], "inconclusive": [], "pending": []}
    for key in keys:
        groups[findings[key]["verdict"] if key in findings else "pending"].append(key)
    if groups["pending"]:
        status = "pending"
    elif groups["refutes"]:
        status = "conflict" if groups["supports"] else "counterexample"
    elif groups["inconclusive"]:
        status = "inconclusive"
    else:
        status = "supported_in_scope"
    return {"status": status, **groups}


def assess(request: dict, findings: dict, methods: dict) -> dict:
    """Summarize parent-verified findings without voting or claiming proof beyond the sample."""
    if not isinstance(findings, dict) or findings.keys() - set(request["checks"]):
        raise PlanError("investigation findings must be keyed by selected check IDs")
    for key, record in findings.items():
        fields = {"verdict", "evidence", "challenge"}
        if (
            not isinstance(record, dict)
            or record.keys() - {"worker", "attempt", "evidence_refs"} != fields
            or not all(isinstance(record[k], str) and record[k].strip() for k in fields)
            or record["verdict"] not in ("supports", "refutes", "inconclusive")
        ):
            raise PlanError(f"{key} needs a verdict (supports, refutes or inconclusive), evidence and challenge")
        if "worker" in record and record["worker"] not in (*pick_names.NAMES, "primary"):
            raise PlanError("record the actual worker codename or primary")
        if "attempt" in record and (type(record["attempt"]) is not int or record["attempt"] < 1):
            raise PlanError("attempt must be a positive integer")
        if "evidence_refs" in record:
            refs = strings(record["evidence_refs"], "evidence_refs")
            if not refs or len(set(refs)) != len(refs) or any(not re.fullmatch(r"\w[\w.:#/-]*", ref) for ref in refs):
                raise PlanError("evidence_refs must contain distinct, nonempty observation IDs")

    summary = verdict_summary(request["checks"], findings)
    parts = criteria_by_method(request)
    if parts:
        criteria = {
            part["id"]: {"claim": part["claim"], **verdict_summary(part["checks"], findings)}
            for part in request["criteria"]
        }
        summary["criteria"] = criteria
        # For a conjunction, one uncontested counterexample is decisive.
        # Preserve any unresolved disagreements under their own criterion.
        states = {part["status"] for part in criteria.values()}
        precedence = ("pending", "counterexample", "conflict", "inconclusive", "supported_in_scope")
        summary["status"] = next(status for status in precedence if status in states)
    next_step = {
        "pending": "Wait for or review outstanding checks. Do not generalize partial findings.",
        "conflict": "Reproduce the smallest counterexample using the same key, scope and time window as the supporting evidence.",
        "counterexample": "Reproduce the counterexample and state exactly which part of the claim fails.",
        "inconclusive": "Identify the missing observation that would distinguish the remaining explanations.",
        "supported_in_scope": "Report only the checked scope, supporting evidence and limits of the counterchecks.",
    }[summary["status"]]
    # The origin explains the check, not the identity of a replacement worker or evidence for the claim.
    checks = {
        key: {
            **({"criterion": parts[key]["id"]} if parts else {}),
            "question": methods[key]["question"],
            "requires": methods[key].get("requires"),
            "focus_fields": sorted(request.get("focus", {}).get(key, {})),
            "limit": methods[key].get("limit"),
            "complement": methods[key].get("complement"),
            "method_origin": methods[key]["codename"],
            "method_source": methods[key]["source"],
            "finding": findings.get(key),
        }
        for key in request["checks"]
    }
    return {
        "claim": request["claim"],
        "scope": request.get("scope", ""),
        "reads": request.get("reads"),
        **summary,
        "checks": checks,
        "next_step": next_step,
    }


def _repeated_checks(assessment: dict, methods: dict) -> list[dict]:
    """Detect identical tailored checks without treating shared inputs as duplicates."""
    designs = defaultdict(list)
    for key, check in assessment["checks"].items():
        fields = ("question", "method", "evidence", "challenge")
        signature = (check.get("criterion"), *(methods[key][f].strip() for f in fields))
        designs[signature].append(key)
    return [
        {"code": "repeated_check_design", "checks": keys}
        for keys in designs.values() if len(keys) > 1
    ]


def plan_wave(snapshot: dict, profiles: dict) -> dict:
    """Choose compatible tasks first. Assign identities only for the current wave."""
    if not isinstance(snapshot, dict) or snapshot.keys() - PLAN_FIELDS:
        raise PlanError("invalid plan or unknown plan field")
    parent = snapshot.get("parent_path", "/root")
    if not isinstance(parent, str) or not re.fullmatch("/root(?:/[a-z0-9_]+)*", parent):
        raise PlanError("parent_path must be a canonical agent path")
    if "investigation" not in snapshot:
        if "review_state" in snapshot:
            raise PlanError("review_state applies only to investigations")
        return _plan_tasks(snapshot, profiles)
    if "task_state" in snapshot:
        raise PlanError("task_state applies only to ordinary tasks")
    snapshot = deepcopy(snapshot)
    if "tasks" in snapshot:
        raise PlanError("provide either tasks or investigation")
    request = snapshot["investigation"] = expand_criteria(snapshot["investigation"])
    methods = investigation_methods(request, profiles)
    items = investigation_tasks(request, methods)
    findings = snapshot.get("verified", {})
    assessment = assess(request, findings, methods)
    records, state = review_state.prepare(snapshot, items, assessment, pick_names.NAMES)
    # Keep peer results out of worker messages. The ordinary scheduler only needs completed IDs.
    snapshot = dict(
        snapshot, tasks=items, reserved=records, verified={k: v["evidence"] for k, v in findings.items()}
    )
    local = {
        key: "primary"
        for key, entry in state["checks"].items()
        if entry["worker"] == "primary" and entry["phase"] != "verified"
    }
    result = _plan_tasks(snapshot, profiles, state=state, local=local)
    assessment["warnings"].extend(_repeated_checks(assessment, methods))
    assessment["cross_review"] = review_state.cross_review(assessment, methods)
    result["assessment"] = assessment
    if result["action"] == "primary":
        item = next(t for t in items if t["id"] == result["primary"])
        limits = ("Read-only.", snapshot.get("constraints", ""), item["constraints"])
        result["primary_check"] = dict(item, constraints=" ".join(filter(None, limits)), writes=[])
    if request.get("fork_turns") == "none":
        for item in result["assignments"]:
            item["spawn_agent"]["fork_turns"] = "none"
    return result


# Up to 4,095 nonempty subsets. Larger conflict graphs use a bounded greedy pass.
EXACT_LIMIT = 12


def _fill_spare_slots(chosen, order, neighbors, limit, score):
    """Consider a wider wave only if it preserves the existing priority and specialty coverage."""
    if len(chosen) >= min(len(order), limit):
        return chosen
    # Bound both the search and the number of candidates filtered across
    # all branches. On exhaustion the original greedy result is always valid.
    budget = min(1024, 32768 // len(order))
    _, priority, matches = score(chosen)
    stack = [([], order)]
    best = chosen
    for _ in range(budget):
        if not stack:
            break
        group, remaining = stack.pop()
        if len(group) + len(remaining) <= len(best):
            continue
        if len(group) == limit or not remaining:
            _, chain, coverage = score(group)
            if chain >= priority and coverage >= matches:
                best = group
                if len(best) == limit:
                    break
            continue
        first, rest = remaining[0], remaining[1:]
        stack.append((group, rest))
        stack.append((group + [first], [key for key in rest if key not in neighbors[first]]))
    return best


def compatible_group(order, neighbors, depth, candidates, limit):
    """Maximize useful seats, then chain depth and exact coverage among equal priorities."""

    def score(group):
        owner = {}
        for key in group:
            pick_names.extend_matching(key, candidates, owner)
        return len(group), tuple(sorted((depth[k] for k in group), reverse=True)), len(owner)

    if len(order) <= EXACT_LIMIT and any(neighbors.values()):
        # Including a task removes all its neighbors. Prune branches that cannot
        # fill the current best group or improve on the unconstrained bound.
        width = min(limit, len(order))
        upper = (width, tuple(depth[k] for k in order[:width]), min(width, score(order)[2]))
        best, best_score = [], (0, (), 0)

        def search(group, remaining):
            nonlocal best, best_score
            if best_score == upper or len(group) + len(remaining) < len(best):
                return
            if len(group) == width or not remaining:
                quality = score(group)
                if quality > best_score:
                    best, best_score = group, quality
                return
            first, rest = remaining[0], remaining[1:]
            search(group + [first], [k for k in rest if k not in neighbors[first]])
            search(group, rest)

        search([], order)
        return best

    # Re-evaluate contention after each choice. For a conflict-free tier,
    # augment the matching before filling the rest of its seats with generalists.
    left = set(order)
    chosen = []
    owner = {}
    while left and len(chosen) < limit:
        rank = {k: (len(neighbors[k] & left), -depth[k]) for k in left}
        best = min(rank.values())
        peers = [k for k in order if rank.get(k) == best]
        key = next((k for k in peers if pick_names.extend_matching(k, candidates, owner)), peers[0])
        chosen.append(key)
        left.remove(key)
        left.difference_update(neighbors[key])
    return _fill_spare_slots(chosen, order, neighbors, limit, score)


def _shuffle_peers(order, candidates, tasks, depth, neighbors) -> None:
    """Only interchangeable demands for the same specialty change order."""
    equivalent = defaultdict(list)
    for index, key in enumerate(order):
        if candidates[key]:
            tier = (depth[key], tasks[key]["specialty"], tasks[key].get("inferred"), frozenset(neighbors[key]))
            equivalent[tier].append(index)
    for positions in equivalent.values():
        if len(positions) > 1:
            peers = [order[i] for i in positions]
            secrets.SystemRandom().shuffle(peers)
            for i, key in zip(positions, peers):
                order[i] = key


def choose_wave(
    ready, tasks, depth, slots, active, profiles, reserved, deferred, *, inquiry=False, require_native=False
):
    if not ready:
        return [], False, False
    # If the last independent task will fall to the parent once current
    # work finishes, a free slot alone is no reason to demand another name.
    if not require_native and active and len(ready) == 1 and not deferred and len(reserved) == len(pick_names.NAMES):
        deferred[ready[0]] = {"reason": "awaiting_primary"}
        return [], False, False
    neighbors = conflict_graph(ready, tasks)
    independent = not any(neighbors.values())
    serial = not require_native and not active and all(len(edges) == len(ready) - 1 for edges in neighbors.values())
    limit = 1 if serial else slots
    order = sorted(ready, key=lambda k: (-depth[k], len(neighbors[k]), tasks[k].get("inferred", False)))
    if not limit or serial or inquiry:
        # A missing namesake never postpones an explicitly ordered check.
        chosen = order[:limit]
    elif independent and len(ready) <= limit:
        chosen = order
    else:
        available = [name for name in pick_names.NAMES if name not in reserved]
        candidates = {
            k: [
                name
                for name in available
                if tasks[k].get("specialty") in profiles.get(name, {}).get("specialties", {})
            ]
            for k in ready
        }
        if len(order) > limit:
            _shuffle_peers(order, candidates, tasks, depth, neighbors)
        chosen = compatible_group(order, neighbors, depth, candidates, limit)
    for key in ready:
        if key in chosen:
            continue
        owners = [k for k in chosen if k in neighbors[key]]
        deferred[key] = {"reason": "ownership", "tasks": owners} if owners else {"reason": "capacity"}
    return chosen, serial, independent


def _progress(snapshot: dict, tasks: dict) -> tuple[dict, dict, dict]:
    verified, running, failed = (snapshot.get(field, {}) for field in ("verified", "running", "failed"))
    seen = set()
    for field, progress in (("verified", verified), ("running", running), ("failed", failed)):
        if not isinstance(progress, dict) or progress.keys() - tasks.keys() or seen.intersection(progress):
            raise PlanError("verified, running and failed must refer to disjoint, known task IDs")
        if field != "verified" and not all(isinstance(v, str) and v.strip() for v in progress.values()):
            raise PlanError("provide a canonical path for each running or failed worker")
        seen.update(progress)
    return verified, running, failed


def _assign_wave(chosen, tasks, deferred, profiles, reserved) -> list[str]:
    """Select the wave atomically. Deferred assignments never reserve a name."""
    tags = [tasks[key].get("specialty") for key in chosen]
    upcoming = [
        tasks[key]["specialty"]
        for key, reason in deferred.items()
        if reason["reason"] == "capacity" and tasks[key].get("specialty")
    ]
    blocked = [
        tasks[key]["specialty"]
        for key, reason in deferred.items()
        if reason["reason"] in ("dependencies", "ownership") and tasks[key].get("specialty")
    ]
    inferred = {i for i, key in enumerate(chosen) if tasks[key].get("inferred")}
    names = pick_names.assign_names(tags, profiles, reserved, upcoming=upcoming, blocked=blocked, inferred=inferred)
    if (
        len(names) != len(chosen)
        or len(set(names)) != len(names)
        or set(names) - (set(pick_names.NAMES) - reserved.keys())
    ):
        raise PlanError("name helper returned missing, duplicate or unavailable codenames")
    return names


def _name_pressure(deferred: dict, left: int, slots: int) -> dict | None:
    """Forecast only an independent queue under a fixed free-slot assumption."""
    queued = len(deferred)
    if not slots or queued <= left or any(reason["reason"] != "capacity" for reason in deferred.values()):
        return None
    # When the last task is alone the parent handles it. With a single
    # slot that happens after every other independent task has returned.
    required = queued - int(slots == 1 or queued % slots == 1)
    if required <= left:
        return None
    return {
        "code": "name_pressure",
        "free_slots": slots,
        "queued": queued,
        "available_names": left,
        "projected_names": required,
        **({"depends_on_batching": True} if queued == left + 1 else {}),
    }


def _check_worker_budget(snapshot: dict, receipts: dict, reserved: dict, remaining: int) -> None:
    """An explicit headcount counts distinct native workers, never parent handoffs."""
    field = "review_state" if "investigation" in snapshot else "task_state"
    if field not in snapshot and (
        any(snapshot.get(k) for k in ("running", "failed", "verified", "unsent")) or any(reserved.values())
    ):
        raise PlanError(f"requested_workers requires the previous {field} to verify progress")
    workers = [entry["worker"] for entry in receipts.values()]
    if len(set(workers)) != len(workers) or any(worker not in pick_names.NAMES for worker in workers):
        raise PlanError("requested_workers requires a different native worker for each role")
    left = len(pick_names.NAMES) - len(reserved)
    if remaining > left:
        raise PlanError(f"requested_workers needs {remaining} fresh names, only {left} available")


def _plan_tasks(snapshot: dict, profiles: dict, *, state: dict | None = None, local: dict | None = None) -> dict:
    inquiry = state is not None
    slots = snapshot.get("free_slots")
    if type(slots) is not int or slots < 0:
        raise PlanError("free_slots must be the current nonnegative number of free worker slots")
    constraints = snapshot.get("constraints", "")
    if not isinstance(constraints, str):
        raise PlanError("constraints must be text")
    tasks = parse_tasks(snapshot.get("tasks"))
    dedicated = snapshot.get("delegate_single", False)
    if type(dedicated) is not bool or (dedicated and (inquiry or len(tasks) != 1)):
        raise PlanError("delegate_single must be a boolean and can only be enabled for one ordinary task")
    requested = snapshot.get("requested_workers")
    if "requested_workers" in snapshot and (type(requested) is not int or requested != len(tasks)):
        raise PlanError("requested_workers must match the number of worker tasks or checks")
    depth = task_depths(tasks)
    verified, running, failed = _progress(snapshot, tasks)
    if not inquiry:
        state, local, verified = review_state.prepare_tasks(snapshot, pick_names.NAMES)
    reserved, review, seen_workers = reservations(snapshot, tasks, running, failed, verified)
    review.update(local or {})
    active = running | review
    if requested:
        remaining = requested - len(active) - len(verified) - len(failed)
        _check_worker_budget(snapshot, state["checks"], reserved, remaining)
    ready, deferred = ready_tasks(tasks, verified, active, failed)
    checks = pick_names.methods(profiles) if ready and not inquiry else None
    hints = infer_specialties({key: tasks[key] for key in ready}, checks, constraints) if checks else {}

    chosen, serial, independent = choose_wave(
        ready, tasks, depth, slots, active, profiles, reserved, deferred,
        inquiry=inquiry, require_native=dedicated or requested is not None,
    )

    result = {"assignments": [], "deferred": deferred, "awaiting_review": review}
    if hints:
        result["specialty_hints"] = hints
    if not inquiry:
        warnings = repeated_tasks(tasks, ready)
        if "task_state" not in snapshot and (verified or running or failed or review or snapshot.get("unsent")):
            warnings.append({"code": "legacy_task_snapshot"})
        if warnings:
            result["warnings"] = warnings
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
        # Only a real choice of names warrants looking through blocked briefs.
        # Keep these provisional hints out of the ready queue and its receipts.
        if checks and len(chosen) < len(pick_names.NAMES) - len(reserved):
            waiting = {
                k: tasks[k] for k, reason in deferred.items()
                if reason["reason"] in ("dependencies", "ownership") and "specialty" not in tasks[k]
            }
            if waiting:
                infer_specialties(waiting, checks, constraints)
        names = _assign_wave(chosen, tasks, deferred, profiles, reserved)
        result["assignments"] = [
            assignment(tasks[key], name, profiles, verified, constraints, checks=checks)
            for key, name in zip(chosen, names)
        ]
        reserved.update(zip(names, chosen))
        if independent and not active and not requested:
            warning = _name_pressure(deferred, len(pick_names.NAMES) - len(reserved), slots)
            if warning:
                result.setdefault("warnings", []).append(warning)
    result["reserved"] = reserved
    review_state.update(snapshot, state, result, seen_workers)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--catalog", action="store_true", help="show available task tags by codename")
    source.add_argument("--suggest", metavar="TEXT", help="preview evidence checks for a short task, or - for stdin")
    source.add_argument("--profile", metavar="NAME", help="show historical records and methods for one codename")
    source.add_argument(
        "--methods",
        nargs="?",
        const="*",
        metavar="TAG",
        help="list check questions, or show the methods for a tag",
    )
    source.add_argument("plan", nargs="?", default="-", help="UTF-8 JSON file, or - for stdin")
    args = parser.parse_args()
    try:
        profiles = pick_names.load_profiles()
        if args.catalog:
            result = {name: sorted(entry["specialties"]) for name, entry in profiles.items()}
        elif args.suggest is not None:
            text = sys.stdin.buffer.read().decode("utf-8-sig") if args.suggest == "-" else args.suggest
            result = pick_names.suggest(text, pick_names.methods(profiles))
        elif args.profile is not None:
            if args.profile not in profiles:
                raise PlanError("unknown or unprofiled scientist. Use --catalog for the available profiles")
            profile = profiles[args.profile]
            result = {k: profile[k] for k in ("name", "personality", "work")}
        elif args.methods is not None:
            if args.methods == "*":
                result = {key: item["question"] for key, item in pick_names.methods(profiles).items()}
            else:
                result = pick_names.methods(profiles, args.methods)
                if not result:
                    raise PlanError("no matching methods. Use --catalog for available tags")
        else:
            raw = sys.stdin.buffer.read() if args.plan == "-" else Path(args.plan).read_bytes()
            snapshot = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pick_names.unique_keys)
            result = plan_wave(snapshot, profiles)
        # Escaped lone surrogates can survive JSON parsing. Finish encoding
        # before writing so a malformed message never emits a partial wave.
        output = (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
    except (OSError, UnicodeError) as error:
        print(f"error: cannot process UTF-8 plan or profiles ({type(error).__name__})", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
