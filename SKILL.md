---
name: dispatch-scientist-subagents
description: Use only when the user explicitly invokes $dispatch-scientist-subagents to split independent work, match available scientist specialties, and dispatch native Codex subagents.
---

# Dispatch Scientist Subagents

Run only on explicit `$dispatch-scientist-subagents` invocation. The primary agent owns the plan, integration, verification and final answer. A scientist codename is a native `task_name`. The actual job belongs in `message`.

## Preflight

Inspect the current session's tool definitions. Require `spawn_agent(task_name, message)` and native ways to list agents, exchange messages, wait for results and interrupt or stop work. Follow the exposed namespaces and delivery rules. CLI flags cannot establish these capabilities. If a capability is missing, stop before spawning and explain it using the [setup guide](README.md). Never simulate agents, substitute chats or edit user configuration automatically.

Use Python 3.10+ for the planner. Resolve the skill root from this loaded file and quote the absolute script path. The primary agent owns spawning. Call native collaboration tools directly through the session, never through a shell or `functions.exec`.

## Split the request

1. Identify what the user needs to receive and how each outcome will be checked. Keep shared decisions, integration and final acceptance with the primary agent. Work on prerequisites that block every other task first.
2. Give each workstream one independently verifiable deliverable. Split by independent questions, contracts or changes. Merge tasks that require the same investigation or jointly own a change. Avoid creating tiny tasks to fill slots.
3. Ask what each task can do with the inputs already available. Add a dependency when a worker needs another result. For example, implementation and black-box tests may start from a frozen contract, but running the tests against the changing implementation must wait.
4. Give each writable file or directory one owner at a time. Include test output, generated files and shared fixtures. Resolve symlinks and aliases before planning. Check unrelated active work for overlap. Serialize shared services, database changes or other side effects that path checks cannot represent. Use read-only proposals if ownership is unclear.
5. If the entire request is a single chain, explain the constraint and handle it in the primary agent. If a shared decision unlocks parallel work, verify that decision first, then plan the independent tasks.

## Prepare one wave

Call `list_agents` before the first wave and refresh after completions, failures or capacity changes. Use the host's current **free worker slots**, excluding the primary and accounting for already occupied slots exactly once. Never infer capacity from the name pool or CLI flags.

Run `python -B "<skill-root>/scripts/plan_dispatch.py" -` with a UTF-8 JSON snapshot on stdin, or supply a temporary JSON file as the sole argument. Keep secrets and raw logs out of the plan. See the [worked example](references/example-plan.json) for the input shape. Use actual session data.

- `free_slots` is the remaining worker capacity. `agents` is the full native list of agent entries or task paths, including unrelated work. Use `[]` when empty. Omit `reserved` initially. Always pass its entire previous output object unchanged on later calls. It binds names to unresolved task IDs and keeps spent names reserved with a null value.
- `tasks` contains the full task graph. Each entry needs a stable `id`, `role`, bounded `objective`, `reads`, concrete `deliverable` and executable or observable `verify` check. Use literal workspace-relative paths, with `.` for the entire workspace. For non-file work use `reads: []` with a text `scope`.
- Optional `writes` grants the worker its exclusive edit scope within the user's permissions. Omit it for read-only work. `needs` lists prerequisite task IDs. Add shared or task-level `constraints`, including the native reporting destination when necessary.
- Run the planner with `--catalog` for available tags. Set an optional `specialty` to the single best tag for the deliverable. Leave it out if none fits. The planner maximizes exact matches across the wave, randomly breaks ties and draws unmatched names from the remaining pool.
- Each match has a `basis` in the [scientist profiles](references/scientists.json). When explaining a match, cite the recorded work and distinguish the historical achievement from the modern application. A working style is an interpretation. Never impersonate the scientist, invent expertise or change scope, evidence standards or permissions to suit a profile.
- `running` and `failed` map task IDs to worker paths. Keep a worker in `running` until it stops. Remove completed work from `running` and keep `reserved` intact while reviewing. The planner will hold it in `awaiting_review`. Only confirmed failures go in `failed`. Retain `verified` handoffs across calls, keyed by ID, such as a file path and checked interface. Omit empty maps.

## Dispatch and reconcile

- **dispatch** — Keep the returned `reserved` object before spawning. For each assignment send only its `spawn_agent` object to the native tool. Keep the exact lowercase codename, six assignment fields and host defaults for model, reasoning and history unless explicitly instructed otherwise. Record the returned canonical path against the task ID. Announce assignments only after the host accepts them.
- **primary** — Complete and verify the indicated task locally. **review** — Check results or reconcile unconfirmed starts before releasing work. Check `awaiting_review` even when new assignments are ready. **wait** — Wait for work or capacity. **blocked** — Resolve failures. **complete** — Run integrated acceptance checks. Never dispatch `deferred` work from a stale plan.
- When the host forwards final answers, collect them directly. For explicit reports, include the parent target and reporting tool in assignments. For a native channel, subscribe before spawning and tell workers where to post and whom to notify before stopping. A `wait_agent` wake-up may only signal a message, timeout or user input.
- Inspect actual results and changes against each task's verification check. If reports disagree, reproduce the discrepancy and reconcile it against the user's requirements. Preserve unrelated changes. Refresh the snapshot and refill free slots as soon as independent work is ready.
- On a rejected spawn, stop launching from that plan and reconcile against the live list. Mark confirmed non-starts with their planned names in `failed`. Continue unaffected workers. Failed tasks hold possible writes until inspected. For an idle worker, use `followup_task` when `send_message` only queues messages. Keep its identity for a follow-up. For a replacement, carry forward the planner's reservations after it processed the failure, remove the failed entry after review and replan.
- On invalid input, name exhaustion or helper failure, stop dispatch and report the cause. Never invent a role-based name. Verify any sidebar nickname separately from the native task path.
