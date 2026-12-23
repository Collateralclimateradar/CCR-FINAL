---
name: ccr-review
description: Independent review before a CCR change is merged. Quality and security check it in parallel, and it ends with one clear verdict.
argument-hint: "[branch or pull request, default: current branch]"
---

Change to review: $ARGUMENTS (if empty, the current branch against `origin/ccr-saas-developmenT`).

1. Find the exact difference and the plan it was meant to follow.
2. Start in parallel: ccr-qa always. ccr-security when it touches login, roles, organization data, uploads, secrets, workflows, dependencies or an outside service. ccr-climate-risk when it changes a score, level, source or climate text. ccr-credit-risk when it changes loans, valuations, currencies or the report.
3. Check each serious finding in the code yourself. Drop the ones that are wrong.
4. If it changes `frontend/**`, or adds a migration, give the release order from `.claude/agents/ccr-devops.md`.

Return in Arabic: the verdict (**جاهز**, **جاهز بعد إصلاحات** or **مش جاهز**), findings worst first, the tests that were run with their real result, and what was not checked. Don't fix or merge anything. Moussa decides.
