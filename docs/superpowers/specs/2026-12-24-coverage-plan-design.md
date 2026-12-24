# Coverage plan (خطة التغطية)

**Why.** Mizan shows how much of the loans property would no longer cover. The next question of a bank is: which loans do we review first?

**Approaches considered.** (1) The model proposes loans: its arithmetic cannot be trusted. (2) A form only: exact, but one more thing to learn. (3) The model turns a written goal into the form, the user checks it, and CCR calculates: chosen, as agreed. The form works without AI.

**Rules**
- A goal is one of: loans that hold a percentage or an amount of what is not covered, leave at most an amount outside the review, or a number of loans. It can be limited to emirates or property types.
- The largest amounts come first, which gives the fewest loans. Whole loans are chosen, so the plan can exceed the goal, never miss it.
- For each loan: the amount that would close the gap in this scenario, or the value of additional property that is still enough after the highest rate on that loan's present property.
- CCR writes a standard memo. Climate Guard AI can write a fuller one, at most five times per plan. It is refused if it has a number that is not in the plan. It receives property references, never loan or owner references.
- Staff record for each loan if insurance covers the hazard (yes, no, not known), one of six actions and a note. Accepting the risk needs a reason. The AI receives the choices, never the note.
- Staff edit and approve. An approved plan cannot be changed. Every step is in the audit log. CCR contacts nobody.

**Why a review list and not a repayment list.** Research on 24 December 2026 found support for finding and documenting exposed collateral, and little for asking a performing customer for money after a hypothetical scenario. So the plan says on the screen and in the memo that the scenario is hypothetical, that the amounts are not a demand on customers, and that the order measures the size of the gap and not the likelihood of default.
