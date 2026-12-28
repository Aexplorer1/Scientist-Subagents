---
name: dispatch-scientist-subagents
description: Use when the user explicitly invokes $dispatch-scientist-subagents for two or more independent workstreams that should be delegated to Codex subagents.
---

# Dispatch Scientist Subagents

## Core rule

Run this workflow only when the user explicitly invokes `$dispatch-scientist-subagents`. Give each subagent a random scientist codename as its actual `task_name`. Put professional responsibilities in `message`. Never select a scientist based on the assignment.

## Compatibility preflight

Inspect the current session's native tool schemas before dispatch. Require `spawn_agent` with both `task_name` and `message`, plus native ways to list agents, exchange messages, wait for results, and interrupt or stop work. Use the exposed namespaces and delivery rules. CLI feature flags and static checks cannot establish these capabilities.

If a required tool or argument is missing, stop before spawning, explain the missing capability and point the user to the [installation and settings guide](README.md). Do not simulate subagents, substitute ordinary chats or edit user configuration automatically. Locate Python 3.10+ for the name helper. See the guide if the system Python is older.

## Workflow

1. Confirm that at least two workstreams can proceed independently. Otherwise explain why fan-out is unsuitable and use the smallest safe execution shape.
2. Call `list_agents` and respect the session's available concurrency. Call collaboration tools directly, never through shell commands or `functions.exec`.
3. Define each assignment's professional role, objective, scope, constraints, deliverable, verification, and file ownership. Use read-only work or sequential waves when writes would overlap.
4. Resolve this skill's directory from the loaded `SKILL.md` path, not from the user's working directory. Run the bundled `scripts/pick_names.py --count N` using the available Python interpreter and a quoted absolute script path. Parse its stdout as a JSON array. For later waves, pass each reserved name with a repeated `--exclude NAME` argument. Stop and report the error if selection fails.
5. Call `spawn_agent` once per assignment. Set `task_name` to exactly one returned lowercase codename. Put all work details in `message`. Keep the host defaults for history, model and reasoning unless explicitly instructed otherwise. Retain the returned canonical task path for follow-ups.
6. Refer to agents by codename in updates. Collect each required result, reconcile conflicts, and independently verify material conclusions before reporting completion.

## Result delivery

- If the host forwards final answers, collect them directly. If workers must report explicitly, include the parent target and reporting tool in each assignment. For a native channel, subscribe before spawning and specify where workers must post and whom to notify before stopping.
- A `wait_agent` wake-up can signal a message, timeout or user input. Check the actual reports and status before counting work as complete.
- When `send_message` only queues messages, use `followup_task` to start another turn on an idle agent if available. Follow the exposed tool description when messages themselves resume workers.

## Assignment message

Include all six fields:

```text
Professional role: state the task-specific expertise
Objective: state one bounded outcome
Scope: list the files, modules, or questions
Constraints: state read-only or edit ownership and prohibited areas
Deliverable: state the exact response or artifact
Verification: list the checks the agent must perform
```

## Sidebar naming contract

- A sampled `newton` becomes `task_name: "newton"`. Never substitute a role such as `backend_review`.
- Keep names unique within the invocation and stable for the agent's lifetime.
- A client may display a separate nickname or title. Verify the native task name separately from any UI claim.
- Discourage nested fan-out. Allow it only when explicitly required, an unused codename exists, and concurrency and file ownership remain safe.

## Failure rules

- No subagent tools: report the unavailable capability; do not simulate delegation.
- No free slot: wait when appropriate or report the limit; do not over-dispatch.
- Failed agent: report its codename and explicitly retry, replace it with a new unused codename, or finish in the primary agent.
- Name helper failure: stop; do not fall back to semantic sidebar titles.
