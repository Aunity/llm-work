# Task record

Keep the header. Use the project's language and omit unused sections.
Existing records still work. Keep a single current view near the top.
For work with detours, uncertainty or handoffs use the focus block below
in place of a longer current state section. Routine changes need no block.

```markdown
# Short task title

Status: in_progress
Updated UTC: YYYY-MM-DD HH:MM

## 主线

- 目标：交付能从原表复算的汇总表
- 当前：总数有差异，尚未确认原因
- 假设：重复编号可能影响合计
- 支线：核对两表编号，定位首个差异即可
  - 返回：决定是否重算汇总
  - 支线：查一条重复编号的来源，查到原行即止
    - 返回：完成编号比对
- 下一步：在原表核对编号 17
- 暂存：交付后再考虑配色

## Outcome and scope

Requested deliverable, agreed limits, and a link to the project goal if shared.

## Acceptance and evidence

| Promised result | Check and evidence link | Result and limits |
| --- | --- | --- |
| One independently verifiable outcome per row | Command or observation | Pending |

## Decisions

Keep choices and failed attempts that affect the next session. If the user
changes direction, preserve the prior goal, reason, new checks and what
carries over. Refer to shared history if recorded there.

## Project handoff

Latest verified milestone, unresolved inputs and the action they enable.
Link to the main deliverable and distinguish local checks from deployment.
```

For `llm-work focus --local`, put `## 主线` or `## Focus` first after the
title and metadata. Use a single consecutive list of short one-line fields
within the first 2048 bytes. Use a colon after each label. Indent nested
branches with spaces. A shared goal file can use just the title and block.
Keep details below the block. Leave credentials and private chat text out.
Use `llm-work focus --local --check NAME.md` from the project to check the
header after writing a handoff. The check verifies recognition only. Existing
`completed` and `in-progress` states, asterisks as bullets and bold labels
are accepted. Write new records in the form above.

For drive, keep one top-level Goal, Current and Next at the start of the list.
Keep the agreed Goal text stable. Current gives a newly checked fact and
Next gives an authorized action. Move the hypothesis and branches below
Next. Include the user's bounds and stop conditions under Outcome and scope.
Tie each milestone to an acceptance row and preserve any unmet checks.

| 中文 | English |
| --- | --- |
| 目标、当前、下一步 | Goal, Current, Next |
| 支线、返回、阻塞 | Branch, Return, Blocker |
| 假设、待定、暂存 | Assumption, Open, Later |
