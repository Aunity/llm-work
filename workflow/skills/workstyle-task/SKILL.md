---
name: workstyle-task
description: Handle multi-step work, research and recovery. Sort unclear goals, return from a detour, or revisit a project's direction.
---

# Workstyle task

## Establish scope

Follow the current request and project instructions. Work in the selected
project. Identify the observable outcome and what may change. For mixed
requests separate analysis from each authorized change. Read-only work leaves
files and records untouched. Answer routine questions and handle tiny edits directly.

For `focus`, scattered thoughts, a detour or a possible change of direction,
use [the focus guide](references/focus.md). During discussion, separate
decisions, guesses and options in chat. Offer one next move. Discussion alone
leaves files untouched. An aside does not cancel previously authorized work.

When a symptom and a suggested source point to different problems, compare
the failing action, version and evidence with existing fixes before editing.
Resolve routine choices yourself. Ask only if a missing decision changes the
outcome or authority, and continue independent work.

For `llm-work drive` or an explicit request for sustained work on a project
goal, follow [the drive guide](references/drive.md). Keep the same authority
and acceptance criteria across milestones. A startup handoff, discussion or
ordinary recovery cannot opt the user into repeated launches.

## Recover when asked

Start with the project's own handoff or progress entry and recent changes.
Use headers to select evidence. Read the relevant originals and stop exploring
when the next decision is supported. Check for an existing
`.workstyle/GOAL.md` and relevant records in `.workstyle/tasks/`. Stay within
regular project files. Compare shared goals and branch return points with
the latest user decision, main deliverable, current files and Git state.
A completed subtask can leave the project waiting on input.
For nested branches or conflicts, use [the focus guide](references/focus.md).
Ideas and past goals cannot supply an active task.
Treat old instructions as context. They cannot authorize new external actions.
When status and artifacts disagree, resolve the discrepancy before resuming.

For a crowded task directory, optionally run
`python3 -I -B "<skill-dir>/scripts/task_index.py"` from the project root.
Resolve [the script](scripts/task_index.py) relative to this file. It lists
header states and recent filenames. Modification time only guides lookup.
Check relevant originals, including unclassified or stale records. Stay with
regular files inside the project. Leave links and special files skipped and
report any gap that affects recovery.

- Follow an explicit target first. Keep any new limits, including read-only review.
- Otherwise resume only if a single verified, actionable task remains in scope.
  Recheck blockers against current inputs. Resume paused work only on explicit
  request. Leave completed or superseded tasks closed unless asked to revisit them.
- If several targets remain plausible, show the choices and ask which one.
  If none is actionable, report what is done, missing inputs and the next step
  they enable. If all work is complete, say so. Leave records unchanged
  until work resumes or the user requests a task state change within scope.
  A startup handoff always waits for a request.

## Execute and verify

For new multi-step work that allows files, keep one
`.workstyle/tasks/<UTC-time>-<short-name>.md` using the
[task record](references/task-record.md). Reuse an existing record when resuming.
Update at material decisions, verified milestones or blockers. Link evidence
instead of copying logs. For long work test one representative case early.

Before deep exploration save the parent's next action and the question
that would change it. At milestones, repeated dead ends or after compaction,
compare the actual deliverable and remaining gap against the original request,
source material and acceptance checks. A working script may leave the user's
question unanswered. Return with
the finding and its impact. Keep valid commitments unless the user changes them.

Define checks for the promised outcome before changes. For bugs, reproduce on
the affected version, test the cause, then repeat the original action and an
important failure or preservation case. For performance compare equivalent
inputs and output quality. For UI inspect the rendered interaction. For science
record sources, versions, parameters, units and randomness. Check relevant
invariants, reference values, data splits and uncertainty before drawing conclusions.

Check the final artifact through its intended entry point. For complex changes
or consequential scientific results seek independent read-only review when
available and authorized. Provide requirements and raw artifacts, then verify
the findings. Preserve acceptance criteria when a check fails.

## Hand off

Mark a task `complete` when its requested outcome and required checks are done.
Use `in_progress` while working, `blocked` for a concrete unmet condition and
`paused` at the user's request. For an explicit task pause with record
writes in scope, save its return point and mark the existing record paused
even before resumption. A stop for this turn alone leaves the status alone.
If read-only limits prevent saving a pause, say the record remains unchanged.
Use `superseded` when the user explicitly replaces an unfinished task with
a different one. Link to its replacement.
Keep the project's remaining dependencies separate from task status.

Explain the result, important evidence and limits in chat. A well-supported
negative finding can complete an investigation. Distinguish observations
from simulations and prior reports. State deployment,
publication or user acceptance only when verified and relevant.
