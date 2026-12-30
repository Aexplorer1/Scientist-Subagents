"""Caller-carried review receipts. No persistence, workspace reads or authentication."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from itertools import combinations, product


class PlanError(ValueError):
    """A plan violates the dispatch contract."""


def fingerprint(data: object) -> str:
    """A stable change detector, not a signature or a way to verify a claim."""
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def duplicate_warnings(findings: dict) -> list[dict]:
    groups = defaultdict(list)
    for key, report in findings.items():
        normalized = " ".join(report["evidence"].split()).casefold()
        groups[normalized].append(key)
    return [
        {
            "code": "duplicate_evidence",
            "checks": ids,
            "same_challenge": len({" ".join(findings[k]["challenge"].split()).casefold() for k in ids}) == 1,
        }
        for ids in groups.values()
        if len(ids) > 1
    ]


def evidence_map(findings: dict) -> tuple[dict, list[dict]]:
    """Separate reuse of a recorded observation from reuse of the same prose."""
    readers = defaultdict(list)
    groups = defaultdict(list)
    missing = []
    for key, finding in findings.items():
        refs = finding.get("evidence_refs")
        if not refs:
            missing.append(key)
            continue
        groups[frozenset(refs)].append(key)
        for ref in refs:
            readers[ref].append(key)
    coverage = {
        "distinct_refs": len(readers),
        "untracked": missing,
        "shared": {ref: keys for ref, keys in readers.items() if len(keys) > 1},
    }
    warnings = [
        {"code": "same_evidence_refs", "checks": keys, "refs": sorted(refs)}
        for refs, keys in groups.items() if len(keys) > 1
    ]
    return coverage, warnings


# In a dispute the refuting report comes first, so the questions are directional.
_REVIEW_QUESTIONS = {
    "conflict": (
        "尝试推翻自己的最小反例。核对它是否属于约定范围、是否存在合法例外，给出保留或撤回反例的依据。",
        "按同一对象、时间窗和口径重放反例。指出原检验在哪一步能够捕获它，或为何会漏掉它。",
    ),
    "same_evidence_refs": (
        "回到共用观测，换一种计算或追踪方式复核关键一步，标明哪些假设仍然相同。",
        "构造符合这些观测、实际结果却不同的解释。指出能区分两种解释的最小新增观测。",
    ),
    "duplicate_evidence": (
        "将相同表述逐项追溯到原始位置，区分直接观测、转述和推断。",
        "暂不采用双方共有的依据，检查剩余证据能否单独支撑结论。说明无法独立核验的部分。",
    ),
}


def _review_pairs(assessment):
    for left, right in product(assessment["refutes"], assessment["supports"]):
        yield "conflict", left, right
    for warning in assessment["warnings"]:
        if warning["code"] in ("same_evidence_refs", "duplicate_evidence"):
            for left, right in combinations(warning["checks"], 2):
                yield warning["code"], left, right


def cross_review(assessment: dict, methods: dict) -> list[dict]:
    """Propose at most one two-way exchange per criterion after all independent readings."""
    if assessment["pending"]:
        return []

    checks = assessment["checks"]
    best = {}
    for reason, left, right in _review_pairs(assessment):
        criterion = checks[left].get("criterion")
        if criterion != checks[right].get("criterion"):
            continue
        common = set(checks[left]["finding"].get("evidence_refs", ())).intersection(
            checks[right]["finding"].get("evidence_refs", ())
        )
        complementary = methods[left].get("complement") == right or methods[right].get("complement") == left
        priority = (reason == "conflict", reason == "same_evidence_refs", bool(common), complementary)
        if criterion not in best or priority > best[criterion][0]:
            best[criterion] = priority, reason, left, right, sorted(common)

    # Keep opposite readings first. A dispute on a second condition still needs its own test.
    steps = []
    for _, reason, left, right, common in sorted(best.values(), key=lambda item: item[0], reverse=True):
        for (key, other), question in zip(((left, right), (right, left)), _REVIEW_QUESTIONS[reason]):
            steps.append({
                "check": key,
                "worker": checks[key]["finding"].get("worker"),
                "compare_with": other,
                "reason": reason,
                **({"criterion": checks[key]["criterion"]} if "criterion" in checks[key] else {}),
                **({"shared_refs": common} if common else {}),
                "question": question,
                "countercheck": methods[key]["challenge"],
            })
    return steps


def _previous(snapshot: dict, context: str, tasks: list[dict], names: tuple[str, ...]) -> dict:
    state = snapshot.get("review_state")
    if "review_state" not in snapshot:
        held = snapshot.get("reserved", {})
        ongoing = isinstance(held, dict) and any(k is not None for k in held.values())
        request = snapshot["investigation"]
        if (request.get("evidence_version") or request.get("criteria")) and (
            ongoing or any(snapshot.get(k) for k in ("running", "failed", "verified", "unsent"))
        ):
            raise PlanError("this review requires the previous review_state before accepting progress")
        return {}
    if not isinstance(state, dict) or state.keys() != {"context_id", "checks"}:
        raise PlanError("invalid review_state")
    if state["context_id"] != context:
        raise PlanError("review context changed. Recheck claim, scope, inputs, methods and evidence version")
    return _validate_entries(snapshot, state["checks"], tasks, names, ordinary=False)


def _validate_entries(snapshot, entries, tasks, names, *, ordinary: bool) -> dict:
    if not isinstance(entries, dict) or entries.keys() - {t["id"] for t in tasks}:
        raise PlanError("invalid task_state" if ordinary else "invalid review_state checks")
    required = {"phase", "worker", "path", "attempt"}
    if ordinary:
        required.add("contract_id")
    allowed = required | ({"report_id"} if ordinary else {"report_id", "unbound"})
    for entry in entries.values():
        if not isinstance(entry, dict) or not required <= entry.keys() <= allowed:
            raise PlanError("invalid task receipt" if ordinary else "invalid review receipt")
        worker, phase, attempt = entry.get("worker"), entry.get("phase"), entry.get("attempt")
        if (
            worker not in (*names, "primary", None)
            or type(attempt) is not int
            or attempt < 1
            or phase not in ("assigned", "running", "review", "failed", "verified")
        ):
            raise PlanError("invalid review worker, phase or attempt")
        expected = f"{snapshot.get('parent_path', '/root')}/{worker}" if worker in names else None
        if entry.get("path") != expected or (worker is None and phase != "verified"):
            raise PlanError("invalid review path")
        if phase == "verified" and not isinstance(entry.get("report_id"), str):
            raise PlanError("missing receipt for verified report")
    return entries


def _bind_progress(snapshot: dict, prior: dict, names: tuple[str, ...], field_name: str) -> tuple[dict, dict, dict]:
    records = snapshot.get("reserved", {})
    if not isinstance(records, dict):
        raise PlanError("reserved must be an object")
    records = records.copy()
    findings = snapshot.get("verified", {})
    tracked = field_name in snapshot
    unsent = snapshot.get("unsent", [])
    if not isinstance(unsent, list):
        raise PlanError("unsent must be a list of task IDs")
    bound = {key: name for name, key in records.items() if isinstance(key, str)}
    entries = {key: dict(item) for key, item in prior.items()}
    for key, entry in prior.items():
        phase, worker = entry["phase"], entry["worker"]
        if phase == "verified" and key not in findings:
            raise PlanError(f"retain the verified handoff for {key}")
        expected = None if phase in ("failed", "verified") else key
        if worker in names and (worker not in records or records[worker] != expected):
            raise PlanError(f"reserved and {field_name} disagree for {key}")
        if key in unsent and (phase != "assigned" or worker == "primary"):
            raise PlanError(f"{key} cannot be released as unsent after starting")
    if tracked and any(prior.get(key, {}).get("worker") != name for key, name in bound.items()):
        raise PlanError("new reservation has no matching review receipt")
    if tracked:
        for field in ("running", "failed"):
            values = snapshot.get(field, {})
            if not isinstance(values, dict) or values.keys() - prior.keys():
                raise PlanError(f"{field} must reference a planned review attempt")

    return records, bound, entries


def _contract(snapshot: dict, task: dict) -> str:
    return fingerprint({
        "parent": snapshot.get("parent_path", "/root"),
        "constraints": snapshot.get("constraints", ""),
        "task": task,
        **({"requested_workers": snapshot["requested_workers"]} if "requested_workers" in snapshot else {}),
    })


def _handoff_summary(key: str, report: object, previous: dict | None) -> str:
    """Validate attribution before passing only the accepted summary downstream."""
    if isinstance(report, str):
        if previous and previous["attempt"] > 1:
            raise PlanError(f"{key} was retried. Provide summary, worker and attempt from the current result")
        summary = report
    elif isinstance(report, dict) and report.keys() == {"summary", "worker", "attempt"}:
        if (
            not previous or not previous["worker"]
            or report["worker"] != previous["worker"]
            or type(report["attempt"]) is not int
            or report["attempt"] != previous["attempt"]
        ):
            raise PlanError(f"handoff does not match the recorded worker and attempt for {key}")
        summary = report["summary"]
    else:
        raise PlanError(f"{key} needs a verified handoff")
    if not isinstance(summary, str) or not summary.strip():
        raise PlanError(f"{key} needs a nonempty verified summary")
    return summary


def prepare_tasks(snapshot: dict, names: tuple[str, ...]) -> tuple[dict, dict, dict]:
    """Freeze only issued work. A waiting task may still be edited or added."""
    tasks = snapshot["tasks"]
    prior = _validate_entries(snapshot, snapshot.get("task_state", {}), tasks, names, ordinary=True)
    _, bound, entries = _bind_progress(snapshot, prior, names, "task_state")
    tracked = "task_state" in snapshot
    contracts, summaries = {}, {}
    unfinished = snapshot.get("running", {}).keys() | snapshot.get("failed", {}).keys()
    verified = snapshot.get("verified", {})
    unsent = snapshot.get("unsent", [])
    for task in tasks:
        key = task["id"]
        old = prior.get(key)
        if old and key not in unsent:
            # A failed attempt still protects its original outputs. Once the
            # parent has reconciled it and cleared failed, it may be replanned.
            if old["phase"] == "failed" and key not in unfinished and key not in verified:
                continue
            contracts[key] = _contract(snapshot, task)
            if old["contract_id"] != contracts[key]:
                raise PlanError(f"assignment changed for {key}. Reconcile the previous scope before replanning")
        if key not in verified:
            continue
        if tracked and (not old or old["phase"] == "failed"):
            raise PlanError(f"{key} needs a live or returned assignment before verification")
        worker = old["worker"] if old else bound.get(key)
        summaries[key] = _handoff_summary(key, verified[key], old)
        digest = fingerprint(verified[key])
        if old and old["phase"] == "verified" and old["report_id"] != digest:
            raise PlanError(f"verified handoff changed for {key}. Recheck the affected tasks")
        entries[key] = {
            "worker": worker,
            "attempt": old["attempt"] if old else 1,
            "path": f"{snapshot.get('parent_path', '/root')}/{worker}" if worker in names else None,
            "phase": "verified",
            "report_id": digest,
        }
    local = {k: "primary" for k, entry in entries.items() if entry["worker"] == "primary" and k not in verified}
    return {"checks": entries, "contracts": contracts}, local, summaries


def _review_identity(key, report, old, bound, *, tracked: bool, require_worker: bool) -> tuple[str | None, int]:
    """The scientist who inspired a method need not be the worker who performed it."""
    if require_worker and "worker" not in report:
        raise PlanError(f"identify the verified worker for {key}")
    worker = report.get("worker", old["worker"] if old else bound.get(key))
    if worker == "primary" and (key in bound or not old or old["worker"] != "primary"):
        raise PlanError(f"{key} requires a planned primary handoff")
    if tracked and (not old or old["phase"] == "failed" or old["worker"] != worker):
        raise PlanError(f"report does not match the assigned worker for {key}")
    attempt = old["attempt"] if old else 1
    if report.get("attempt", 1) != attempt:
        raise PlanError(f"report does not match the current attempt for {key}")
    return worker, attempt


def _evidence_warnings(assessment: dict, findings: dict, version: str | None) -> list[dict]:
    warnings = duplicate_warnings(findings)
    assessment["distinct_evidence_texts"] = len(findings) - sum(len(w["checks"]) - 1 for w in warnings)
    if any("evidence_refs" in report for report in findings.values()):
        coverage, overlaps = evidence_map(findings)
        assessment["evidence_map"] = coverage
        warnings.extend(overlaps)
    if not version:
        warnings.append({"code": "evidence_version_unset"})
    return warnings


def prepare(snapshot: dict, tasks: list[dict], assessment: dict, names: tuple[str, ...]) -> tuple[dict, dict]:
    """Bind reports to the preceding plan before the scheduler releases names."""
    request = snapshot["investigation"]
    parent = snapshot.get("parent_path", "/root")
    version = request.get("evidence_version")
    if "evidence_version" in request and (not isinstance(version, str) or not version.strip()):
        raise PlanError("evidence_version must identify the evidence snapshot")
    context = fingerprint(
        {
            "parent": parent,
            "claim": request["claim"],
            "fork_turns": request.get("fork_turns"),
            "tasks": sorted(tasks, key=lambda t: t["id"]),
            "origins": {key: item["method_origin"] for key, item in assessment["checks"].items()},
            "constraints": snapshot.get("constraints", ""),
            "evidence_version": version,
            **({"requested_workers": snapshot["requested_workers"]} if "requested_workers" in snapshot else {}),
        }
    )
    prior = _previous(snapshot, context, tasks, names)
    records, bound, entries = _bind_progress(snapshot, prior, names, "review_state")
    findings = snapshot.get("verified", {})
    tracked = "review_state" in snapshot
    warnings = _evidence_warnings(assessment, findings, version)
    require_worker = bool(version or request.get("criteria") or snapshot.get("requested_workers"))
    reporters = set()
    unbound = []
    for key, report in findings.items():
        old = prior.get(key)
        worker, attempt = _review_identity(
            key, report, old, bound, tracked=tracked, require_worker=require_worker
        )
        if worker in names:
            if worker in reporters or records.get(worker) not in (None, key) or bound.get(key, worker) != worker:
                raise PlanError("a reported worker conflicts with another assignment")
            reporters.add(worker)
        digest = fingerprint(report)
        if old and old["phase"] == "verified" and old["report_id"] != digest:
            raise PlanError(f"verified report changed for {key}. Reopen the review with fresh evidence")
        entry = {
            "worker": worker,
            "attempt": attempt,
            "phase": "verified",
            "report_id": digest,
            "path": f"{parent}/{worker}" if worker in names else None,
        }
        if (old and old.get("unbound")) or (not tracked and snapshot.get("reserved") and key not in bound):
            unbound.append(key)
            entry["unbound"] = True
        if worker in names:
            records[worker] = key
        entries[key] = entry
    if findings and not tracked:
        warnings.append({"code": "legacy_snapshot"})
    if unbound:
        warnings.append({"code": "unbound_reports", "checks": unbound})
        if assessment["status"] == "supported_in_scope":
            assessment["status"] = "inconclusive"
            assessment["next_step"] = "Recover the original review_state or recheck the unbound reports."
    assessment["warnings"] = warnings
    assessment["evidence_version"] = version
    state = {"context_id": context, "checks": entries}
    return records, state


def update(snapshot: dict, state: dict, result: dict, seen_workers: set[str]) -> None:
    """Record proposals, failed attempts and local handoffs without asserting a spawn occurred."""
    entries = state["checks"]
    parent = snapshot.get("parent_path", "/root")

    def assign(key: str, worker: str, phase: str, *, new=False) -> None:
        old = entries.get(key)
        if not new and old and old["worker"] != worker:
            raise PlanError(f"worker changed without replanning {key}")
        attempt = old["attempt"] if old else 1
        if old and (new or (old["phase"] == "failed" and phase == "running")):
            attempt += 1
        entries[key] = {
            "worker": worker,
            "phase": phase,
            "attempt": attempt,
            "path": None if worker == "primary" else f"{parent}/{worker}",
        }

    for key in snapshot.get("unsent", []):
        entries.pop(key, None)
    for field, phase in (("running", "running"), ("failed", "failed")):
        for key, path in snapshot.get(field, {}).items():
            assign(key, path.rsplit("/", 1)[-1], phase)
    for key, worker in result["awaiting_review"].items():
        old = entries.get(key)
        observed = worker in seen_workers or (old and old["phase"] in ("running", "review"))
        assign(key, worker, "review" if observed else "assigned")
    for item in result["assignments"]:
        assign(item["id"], item["spawn_agent"]["task_name"], "assigned", new=True)
    if result["action"] == "primary":
        assign(result["primary"], "primary", "assigned", new=True)
    if "investigation" in snapshot:
        result["review_state"] = state
    else:
        for task in snapshot["tasks"]:
            key = task["id"]
            if key in entries:
                entries[key]["contract_id"] = state["contracts"].get(key) or _contract(snapshot, task)
        result["task_state"] = entries
