---
name: dispatch-scientist-subagents
description: Use only when the user explicitly invokes $dispatch-scientist-subagents to delegate independent tasks or test one claim with complementary, historically grounded methods using native Codex subagents.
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

## Choose how to use the profiles

For independent deliverables, use `tasks`. For one disputed claim that can be tested in different ways, use a read-only `investigation`. Choose this only when a second method can expose a different error. Start with the minimum useful checks. Respect the user's worker count and actual capacity.

Run the planner with `--methods` to see the questions or `--methods TAG` to compare the methods for a topic. Choose by the evidence needed. For example, a count match can hide offsetting errors. A per-key comparison, a state trace and an audit of what was actually recorded test three different failure modes.

- In place of `tasks`, supply `investigation` with a falsifiable `claim`, shared `reads`, optional `scope` and at least two distinct method IDs in `checks`, in priority order. Identify the exact input with `evidence_version` (e.g. a commit or frozen dataset revision). Use the same evidence, time window and units across checks. See the [synthetic example](references/example-investigation.json).
- Adapt the historical method to the actual engineering question. Use `investigation.focus` keyed by selected method ID to narrow the `question`, `method`, `evidence` or `challenge`. Give each worker a distinct test and artifact. Keep the shared claim and access boundaries intact. See the [recovery review](references/example-dispatch-review.json). A replacement still gets the original test.
- For independent readings, set `investigation.fork_turns` to `"none"` only if the native schema supports it and the assignment contains all needed inputs, safety limits and reporting instructions. Otherwise omit it and do not claim context isolation. Avoid sharing expected answers or other workers' findings.
- Carry `review_state` together with `reserved` unchanged on every subsequent call. Check each reply against the evidence before adding its `verdict`, `evidence` and `challenge` strings to `verified`. The parent records the real `worker` codename and `attempt` from the matching receipt after checking the native path. Use `primary` only for an actual `primary_check`. Retain accepted reports unchanged. When the claim, sample, method or time window changes, start a fresh investigation with the correct evidence version and exclude previously used names.
- Inspect `assessment.warnings` and `cross_review`. Repeated wording can reflect shared evidence. Never count it as independent corroboration without checking the sources. Only after the first reports are verified, use the proposed pair to test a disagreement or duplicated reasoning. Reproduce the smallest counterexample locally or, within the user's scope, ask the recorded workers to challenge each other's assumptions. Send only the necessary evidence. Do not automatically spawn more agents. Keep the original reports separate from the resolution. Never decide by vote.
- `supported_in_scope` applies only within the stated limits. When evidence is missing, specify the smallest observation needed. A historical source explains the method, never the user's result.

## Prepare one wave

Call `list_agents` before the first wave and refresh after completions, failures or capacity changes. Use the host's current **free worker slots**, excluding the primary and accounting for already occupied slots exactly once. Never infer capacity from the name pool or CLI flags.

Run `python -B "<skill-root>/scripts/plan_dispatch.py" -` with a UTF-8 JSON snapshot on stdin, or supply a temporary JSON file as the sole argument. Keep secrets and raw logs out of the plan. See the [worked example](references/example-plan.json) for the input shape. Use actual session data.

- `free_slots` is the remaining worker capacity. For `agents`, combine current entries with historical paths (names only). Use `[]` when empty. A host may retain names after they disappear from `list_agents`. Historical names do not consume extra slots. Set `parent_path` for nested planning (default `/root`). Omit `reserved` initially, then pass its entire previous value unchanged. It binds names to unresolved tasks and retains spent names with a null value.
- `tasks` contains the full task graph. Each entry needs a stable `id`, `role`, bounded `objective`, `reads`, concrete `deliverable` and executable or observable `verify` check. Use literal workspace-relative paths, with `.` for the entire workspace. For non-file work use `reads: []` with a text `scope`.
- Optional `writes` grants the worker its exclusive edit scope within the user's permissions. Omit it for read-only work. `needs` lists prerequisite task IDs. Add shared or task-level `constraints`, including the native reporting destination when necessary.
- Run the planner with `--catalog` for tags or `--profile NAME` for one scientist's sources. Set an optional `specialty` to the single best tag for the deliverable. Leave it out if none fits. The planner maximizes exact matches in this wave, tries to preserve sole specialists for capacity-deferred work, then breaks ties randomly.
- Each match has a `basis` in the [scientist profiles](references/scientists.json). When explaining a match, cite the recorded work and distinguish the historical achievement from the modern application. A working style is an interpretation. Treat suggested checks as advisory within the assigned scope and requested format. Never impersonate the scientist, invent expertise or change permissions to suit a profile.
- `running` and `failed` map task IDs to worker paths. Keep a worker in `running` until it stops. Remove completed work from `running` and keep `reserved` intact while reviewing. The planner holds it in `awaiting_review`. Only confirmed failures go in `failed`. Retain `verified` across calls with brief text handoffs for ordinary tasks or reviewed findings for an investigation. Omit empty maps.

## Dispatch and reconcile

- **dispatch** — Keep the returned `reserved` object before spawning. For each assignment send only its `spawn_agent` object to the native tool. Keep the exact lowercase codename, six assignment fields and host defaults for model, reasoning and history unless explicitly instructed otherwise. Record the returned canonical path against the task ID. Announce assignments only after the host accepts them.
- **primary** — Complete and verify the indicated task locally. **review** — Check results or reconcile unconfirmed starts before releasing work. Check `awaiting_review` even when new assignments are ready. **wait** — Wait for work or capacity. **blocked** — Resolve failures. **complete** — Run integrated acceptance checks. Never dispatch `deferred` work from a stale plan.
- When the host forwards final answers, collect them directly. For explicit reports, include the parent target and reporting tool in assignments. For a native channel, subscribe before spawning and tell workers where to post and whom to notify before stopping. A `wait_agent` wake-up may only signal a message, timeout or user input.
- Inspect actual results and changes against each task's verification check. If reports disagree, reproduce the discrepancy and reconcile it against the user's requirements. Preserve unrelated changes. Refresh the snapshot and refill free slots as soon as independent work is ready.
- On rejection, stop launching from that plan and refresh the live list. Keep attempted names reserved. Record confirmed rejections or stopped failures in `failed`. Reconcile uncertain starts before retrying. Continue unaffected work and inspect possible partial writes. Only for proposals known never sent, include task IDs in `unsent` once on replanning. A different branch may keep the name while the task is released. Never use `unsent` for a matching path or infer it from absence in the live list.
- For an idle worker, use `followup_task` when `send_message` only queues messages. Keep its identity for a follow-up. For a replacement, carry forward reservations after the planner processed the failure, remove the failed entry after review and replan. On a name collision, include the rejected path in `agents`.
- On invalid input, name exhaustion or helper failure, stop dispatch and report the cause. Never invent a role-based name. Verify any sidebar nickname separately from the native task path.
