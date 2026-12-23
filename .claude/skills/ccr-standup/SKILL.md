---
name: ccr-standup
description: Short daily status of CCR in Arabic, with what changed, what is stuck and the most useful next step.
---

Collect the facts yourself; one employee is enough if you need an opinion on priority (ccr-product).

1. `git fetch`, then the commits of the last day on `origin/ccr-saas-developmenT`. After a quiet day, use the last three days.
2. Open pull requests and the latest test and deployment runs, with the GitHub tools or `gh` if they are available. If they are not, say that you could not check them.
3. Branches with work that is not merged.
4. What blocks a pilot: compare "Before production use" in `README.md` with the code.

Answer in Arabic, on one phone screen: **اتعمل إيه**, **واقف على إيه**, **أهم خطوة النهارده** (one, with the employee who should do it), **محتاج قرارك** (only if there is something). Report what you saw, and name what you could not see.
