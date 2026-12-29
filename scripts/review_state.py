"""Caller-carried review receipts. No persistence, workspace reads or authentication."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict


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


def cross_review(assessment: dict, methods: dict) -> list[dict]:
    """Propose one discriminating exchange only after the independent reports are in."""
    if assessment["pending"]:
        return []
    supporting, opposing = assessment["supports"], assessment["refutes"]
    if supporting and opposing:
        # Prefer an already participating complementary method, without adding workers.
        pairs = ((a, b) for a in opposing for b in supporting)
        left, right = max(
            pairs,
            key=lambda pair: (
                methods[pair[0]].get("complement") == pair[1] or methods[pair[1]].get("complement") == pair[0]
            ),
        )
        reason = "conflict"
        question = "用同一对象、窗口和口径复现最小反例，说明什么观测会改变你的判断。"
    else:
        duplicate = next((w for w in assessment["warnings"] if w["code"] == "duplicate_evidence"), None)
        if not duplicate:
            return []
        left, right = duplicate["checks"][:2]
        reason = "duplicate_evidence"
        question = "辨认两份报告共用的依据。独立复算一处关键结论，做不到时写明还缺什么。"
    return [
        {
            "check": key,
            "worker": assessment["checks"][key]["finding"].get("worker"),
            "compare_with": other,
            "reason": reason,
            "question": question,
            "countercheck": methods[key]["challenge"],
        }
        for key, other in ((left, right), (right, left))
    ]


def _previous(snapshot: dict, context: str, tasks: list[dict], names: tuple[str, ...]) -> dict:
    state = snapshot.get("review_state")
    if "review_state" not in snapshot:
        held = snapshot.get("reserved", {})
        ongoing = isinstance(held, dict) and any(k is not None for k in held.values())
        if snapshot["investigation"].get("evidence_version") and (
            ongoing or any(snapshot.get(k) for k in ("running", "failed", "verified", "unsent"))
        ):
            raise PlanError("versioned review requires the previous review_state before accepting progress")
        return {}
    if not isinstance(state, dict) or state.keys() != {"context_id", "checks"}:
        raise PlanError("invalid review_state")
    if state["context_id"] != context:
        raise PlanError("review context changed. Recheck claim, scope, inputs, methods and evidence version")
    entries = state["checks"]
    if not isinstance(entries, dict) or entries.keys() - {t["id"] for t in tasks}:
        raise PlanError("invalid review_state checks")
    for entry in entries.values():
        if not isinstance(entry, dict) or entry.keys() - {
            "phase",
            "worker",
            "path",
            "attempt",
            "report_id",
            "unbound",
        }:
            raise PlanError("invalid review receipt")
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
        }
    )
    prior = _previous(snapshot, context, tasks, names)
    records = snapshot.get("reserved", {})
    if not isinstance(records, dict):
        raise PlanError("reserved must be an object")
    records = records.copy()
    findings = snapshot.get("verified", {})
    tracked = "review_state" in snapshot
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
            raise PlanError(f"reserved and review_state disagree for {key}")
        if key in unsent and (phase != "assigned" or worker == "primary"):
            raise PlanError(f"{key} cannot be released as unsent after starting")
    if tracked and any(prior.get(key, {}).get("worker") != name for key, name in bound.items()):
        raise PlanError("new reservation has no matching review receipt")
    if tracked:
        for field in ("running", "failed"):
            values = snapshot.get(field, {})
            if not isinstance(values, dict) or values.keys() - prior.keys():
                raise PlanError(f"{field} must reference a planned review attempt")

    warnings = duplicate_warnings(findings)
    assessment["distinct_evidence_texts"] = len(findings) - sum(len(w["checks"]) - 1 for w in warnings)
    if not version:
        warnings.append({"code": "evidence_version_unset"})
    reporters = set()
    unbound = []
    for key, report in findings.items():
        old = prior.get(key)
        if version and "worker" not in report:
            raise PlanError(f"identify the verified worker for {key}")
        worker = report.get("worker", old["worker"] if old else bound.get(key))
        if worker == "primary" and (key in bound or not old or old["worker"] != "primary"):
            raise PlanError(f"{key} requires a planned primary handoff")
        if tracked and (not old or old["phase"] == "failed" or old["worker"] != worker):
            raise PlanError(f"report does not match the assigned worker for {key}")
        attempt = old["attempt"] if old else 1
        if report.get("attempt", 1) != attempt:
            raise PlanError(f"report does not match the current attempt for {key}")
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
    result["review_state"] = state
