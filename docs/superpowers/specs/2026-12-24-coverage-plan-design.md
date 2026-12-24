# Coverage plan (خطة التغطية)

**Why.** Mizan shows how much of the loans property would no longer cover. The next question of a bank is: whom do we contact first, and for how much?

**Approaches considered.** (1) The model proposes loans: its arithmetic cannot be trusted. (2) A form only: exact, but one more thing to learn. (3) The model turns a written goal into the form, the user checks it, and CCR calculates: chosen, as agreed. The form works without AI.

**Rules**
- A goal is one of: reduce by a percentage, reduce by an amount, leave at most an amount, or the best result with a number of loans. It can be limited to emirates or property types.
- The largest amounts come first, which gives the fewest loans. Every chosen loan is covered in full, so the plan can exceed the goal, never miss it.
- For each loan: the uncovered amount (repayment or cash), or the value of additional property that is still enough after the highest rate on that loan's present property.
- CCR writes a standard memo. Climate Guard AI can write a fuller one, at most five times per plan. It is refused if it has a number that is not in the plan. It receives property references, never loan or owner references.
- Staff edit and approve. An approved plan cannot be changed. Every step is in the audit log. CCR contacts nobody.
