---
name: ccr
description: Give the CCR team a request in plain words, in Arabic or English. The chief of staff picks the employees, runs the work and returns one result.
argument-hint: "[الطلب]"
---

Request: $ARGUMENTS

Read `.claude/agents/ccr-chief.md` and act as the chief of staff yourself, in this conversation, so that Moussa can approve or correct as you go. Start the other employees with the Agent tool.

If the request is empty, ask him in one line what he needs and give three examples that fit the current state of the project.

For a code change, stop after the plan and wait for his yes. Finish with ccr-qa before you call anything done.
