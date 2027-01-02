// CCR — The coverage plan: which uncovered loans to review first.
// Climate Guard AI reads a goal and drafts a memo. The server calculates
// everything, and a member of staff checks and approves.

import { planApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { formatNumber } from '../core/formatters.js';
import { navigate } from '../core/router.js';
import { getLanguage } from '../i18n/index.js';
import { FormError, confirmDialog, formDialog } from '../ui/dialog.js';
import {
  badge, button, busyButton, card, facts, field, loadInto, notice, notify,
  page, pageHeader, pager, region, table,
} from '../ui/components.js';
import { L, dateTime, errorMessage, mizanTypeLabel, money, num, placeName } from '../ui/text.js';

const ROWS = 25;
const aed = (value) => money(value, 'AED');
const pct = (value) => `\u2066${formatNumber(value, { maximumFractionDigits: 2 })}%\u2069`;
const list = (values, label = (value) => value) => values.map(label).join(L('، ', ', '));

const GOALS = {
  reduce_pct: { label: () => L('قروض تمثل نسبة من المبلغ غير المغطى', 'Loans that hold a percentage of the uncovered amount'), text: (v) => L(`مراجعة قروض تمثل ${pct(v)} من المبلغ غير المغطى`, `Review loans that hold ${pct(v)} of the uncovered amount`) },
  reduce_amount: { label: () => L('قروض تمثل مبلغًا بالدرهم', 'Loans that hold an amount in dirhams'), text: (v) => L(`مراجعة قروض تمثل ${aed(v)} من المبلغ غير المغطى`, `Review loans that hold ${aed(v)} of the uncovered amount`) },
  remaining_at_most: { label: () => L('ألا يبقى خارج المراجعة أكثر من مبلغ', 'Leave at most an amount outside the review'), text: (v) => L(`ألا يبقى خارج المراجعة أكثر من ${aed(v)}`, `Leave at most ${aed(v)} outside the review`) },
  loan_count: { label: () => L('عدد محدد من القروض', 'A number of loans'), text: (v) => L(`مراجعة أكبر القروض فجوة. العدد: ${num(v)}`, `Review the loans with the largest gaps. Number: ${num(v)}`) },
};

function goalText(goal) {
  const scope = [list(goal.emirates, placeName), list(goal.property_types, mizanTypeLabel)].filter(Boolean);
  return `${GOALS[goal.kind].text(goal.value)}${scope.length ? ` (${scope.join(L('، ', ', '))})` : ''}`;
}

const outcome = (result) => h('dl', { class: 'stat-strip stat-strip--three' }, ...[
  [L('قروض للمراجعة', 'Loans to review'), num(result.loan_count), L(`من ${num(result.uncovered_loan_count)} غير مغطاة.`, `Of ${num(result.uncovered_loan_count)} not covered.`)],
  [L('غير المغطى في هذه القروض', 'Not covered in these loans'), aed(result.covered), L(`${pct(result.covered_pct)} من ${aed(result.uncovered_before)}.`, `${pct(result.covered_pct)} of ${aed(result.uncovered_before)}.`)],
  [L('خارج الخطة', 'Outside the plan'), aed(result.uncovered_after), L('في القروض الأصغر.', 'In the smaller loans.')],
].map(([label, value, note]) => h('div', { class: 'stat' },
  h('dt', { class: 'stat__label' }, label),
  h('dd', { class: 'stat__value' }, value),
  h('dd', { class: 'stat__note' }, note))));

const INSURANCE = {
  yes: () => L('نعم', 'Yes'),
  no: () => L('لا', 'No'),
  unknown: () => L('غير معروف', 'Not known'),
};
const ACTIONS = {
  revalue: () => L('إعادة تقييم العقار', 'Value the property again'),
  check_insurance: () => L('التأكد من التأمين أو طلبه', 'Check or ask for insurance'),
  talk_at_renewal: () => L('مناقشة العميل عند التجديد', 'Talk to the customer at renewal'),
  provision: () => L('تكوين مخصص', 'Set aside a provision'),
  accept_risk: () => L('قبول الخطر', 'Accept the risk'),
  repay_or_collateral: () => L('سداد جزء أو ضمان إضافي، إذا سمح العقد', 'Part repayment or more collateral, if the contract allows it'),
};

const scenarioNotice = () => notice(L(
  'هذا سيناريو افتراضي، والمبالغ ليست مطالبة للعملاء. راجع العقد والقيمة الفعلية للعقار قبل التواصل مع أي عميل.',
  'This is a hypothetical scenario, and the amounts are not a demand on customers. Check the contract and the actual value of the property before you contact a customer.',
), 'warning');

/** onReview is given only while the plan can be changed. */
function loansTable(loans, { reviews = null, onReview = null } = {}) {
  const target = region();
  const draw = (offset) => target.replaceChildren(...[
    table([
      { label: L('الترتيب', 'Order'), num: true, cell: (loan) => num(loan.rank) },
      { label: L('القرض', 'Loan'), cell: (loan) => h('div', {},
        h('bdi', { class: 'code' }, loan.loan_reference || loan.properties[0]),
        h('div', { class: 'field__hint' }, L('العقار: ', 'Property: '), h('bdi', {}, list(loan.properties)))) },
      { label: L('النوع والموقع', 'Type and location'), cell: (loan) => h('div', {}, list(loan.property_types, mizanTypeLabel), h('div', { class: 'field__hint' }, list(loan.emirates, placeName) || '—')) },
      { label: L('ما يسد الفجوة', 'Closes the gap'), num: true, cell: (loan) => h('div', {},
        aed(loan.amount),
        loan.property_value ? h('div', { class: 'field__hint' }, L(`\u2067أو عقار بقيمة ${aed(loan.property_value)}\u2069`, `or property worth ${aed(loan.property_value)}`)) : null) },
      { label: L('النسبة حتى هنا', 'Share up to here'), num: true, cell: (loan) => pct(loan.covered_so_far_pct) },
      ...(reviews ? [{ label: L('المراجعة', 'Review'), cell: (loan) => reviewCell(loan, reviews()[loan.rank], onReview && (() => onReview(loan, () => draw(offset)))) }] : []),
    ], loans.slice(offset, offset + ROWS), L('قروض الخطة', 'Loans in the plan'), { wide: true }),
    pager({ offset, limit: ROWS, total: loans.length, onChange: draw }),
  ].filter(Boolean));
  draw(0);
  return h('div', { class: 'stack' }, target, h('p', { class: 'field__hint' }, L(
    'الترتيب بحجم الفجوة فقط، ولا يقيس احتمال تعثر العميل. قيمة العقار الإضافي بسعر اليوم، وتبقى كافية بعد أعلى نسبة انخفاض على عقارات القرض نفسه.',
    'The order depends only on the size of the gap, not on how likely a customer is to default. Additional property is at today’s value. It is still enough after the highest rate on the property of the same loan.',
  )));
}

function reviewCell(loan, review, onReview) {
  const name = loan.loan_reference || loan.properties[0];
  const open = onReview && button(review ? L('تعديل', 'Edit') : L('راجع القرض', 'Review the loan'), onReview);
  open?.setAttribute('aria-label', `${open.textContent}: ${name}`);
  open?.classList.add('no-print');
  return h('div', { class: 'review' },
    review ? h('div', {}, h('strong', {}, review.action ? ACTIONS[review.action]() : L('لم يُختر إجراء', 'No action chosen'))) : badge(L('لم يُراجع', 'Not reviewed'), 'warning'),
    review ? h('div', { class: 'field__hint' }, L('تأمين يغطي هذا الخطر: ', 'Insured for this hazard: '), INSURANCE[review.insurance]()) : null,
    review?.note ? h('div', { class: 'field__hint', dir: 'auto' }, review.note) : null,
    open);
}

function reviewDialog(loan, review, save) {
  formDialog({
    title: L('مراجعة القرض', 'Review the loan'),
    intro: `${loan.loan_reference || loan.properties[0]} — ${aed(loan.amount)}`,
    submitLabel: L('حفظ المراجعة', 'Save the review'),
    fields: [
      { name: 'insurance', label: L('هل يوجد تأمين سارٍ يغطي هذا الخطر؟', 'Is there a policy in force that covers this hazard?'), type: 'select', value: review?.insurance || 'unknown', options: Object.entries(INSURANCE).map(([key, label]) => [key, label()]), wide: true },
      { name: 'action', label: L('الإجراء', 'Action'), type: 'select', value: review?.action || '', options: [['', L('لم يُختر بعد', 'Not chosen yet')], ...Object.entries(ACTIONS).map(([key, label]) => [key, label()])], wide: true },
      { name: 'note', label: L('ملاحظة', 'Note'), type: 'textarea', maxlength: 500, value: review?.note, hint: L('مطلوبة عند قبول الخطر: اكتب السبب. لا تُرسل إلى الذكاء الاصطناعي.', 'Needed when you accept the risk: say why. It is not sent to the AI.') },
    ],
    onSubmit: async (values) => {
      if (values.action === 'accept_risk' && !values.note) {
        throw new FormError(L('اكتب سبب قبول الخطر.', 'Write why the risk is accepted.'));
      }
      await save(values);
    },
  });
}

// ---------- On the page of a test ----------

export function coverageCard(ctx, test) {
  const { groups } = test.summary;
  const saved = region();
  const result = region();
  const message = region();
  const select = (id, all, names, label) => h('select', { class: 'input', id },
    h('option', { value: '' }, all), ...names.map((name) => h('option', { value: name }, label(name))));

  const text = h('textarea', { class: 'input', id: 'ccr-plan-text', rows: 2, maxlength: 500, dir: 'auto' });
  const kind = h('select', { class: 'input', id: 'ccr-plan-kind' },
    ...Object.entries(GOALS).map(([value, goal]) => h('option', { value }, goal.label())));
  const value = h('input', { class: 'input', id: 'ccr-plan-value', inputmode: 'decimal', autocomplete: 'off', value: '50' });
  const emirate = select('ccr-plan-emirate', L('كل الإمارات', 'All emirates'), Object.keys(groups.emirate).filter((name) => name !== 'unknown'), placeName);
  const type = select('ccr-plan-type', L('كل الأنواع', 'All types'), Object.keys(groups.property_type), mizanTypeLabel);
  // A written goal can name several places. The lists can show only one.
  let scope = null;
  const form = h('div', { class: 'form-grid' },
    field(L('الهدف', 'Goal'), kind),
    field(L('الرقم', 'Number'), value),
    field(L('الإمارة', 'Emirate'), emirate),
    field(L('نوع العقار', 'Property type'), type));
  const changed = () => { result.replaceChildren(); message.replaceChildren(); };
  form.addEventListener('input', (event) => {
    if ([emirate, type].includes(event.target)) scope = null;
    changed();
  });

  const read = async () => {
    changed();
    if (text.value.trim().length < 3) { text.focus(); return; }
    const { goal } = await planApi.readGoal(ctx.orgId, test.id, text.value.trim());
    if (!goal) {
      message.replaceChildren(notice(L('الهدف غير واضح. اكتب رقمًا أو نسبة، أو املأ النموذج بنفسك.', 'The goal is not clear. Write a number or a percentage, or fill the form yourself.'), 'warning'));
      return;
    }
    kind.value = goal.kind;
    value.value = String(Number(goal.value));
    scope = { emirates: goal.emirates, property_types: goal.property_types };
    emirate.value = goal.emirates.length === 1 ? goal.emirates[0] : '';
    type.value = goal.property_types.length === 1 ? goal.property_types[0] : '';
    message.replaceChildren(notice(h('div', {},
      h('strong', {}, goalText(goal)),
      h('div', {}, L('هذا ما فهمه Climate Guard AI. راجع النموذج ثم احسب.', 'This is what Climate Guard AI understood. Check the form, then calculate.')))));
  };

  const calculate = async () => {
    // Arabic digits and separators are accepted too.
    const number = value.value.replace(/[٠-٩]/g, (digit) => '٠١٢٣٤٥٦٧٨٩'.indexOf(digit)).replace(/[,٬\s%٪]/g, '').replace('٫', '.');
    const max = kind.value === 'reduce_pct' ? 100 : Infinity;
    const valid = /^\d+(\.\d{1,2})?$/.test(number) && Number(number) <= max
      && (Number(number) > 0 || kind.value === 'remaining_at_most')
      && (kind.value !== 'loan_count' || Number.isInteger(Number(number)));
    if (!valid) {
      result.replaceChildren(notice(L('اكتب رقمًا صحيحًا للهدف المختار.', 'Enter a number that fits the goal.'), 'danger'));
      value.focus();
      return;
    }
    const goal = {
      kind: kind.value, value: number,
      ...(scope || { emirates: [emirate.value].filter(Boolean), property_types: [type.value].filter(Boolean) }),
    };
    try {
      const plan = await planApi.preview(ctx.orgId, test.id, goal);
      result.replaceChildren(h('div', { class: 'stack' },
        h('h3', {}, goalText(goal)),
        outcome(plan), scenarioNotice(), loansTable(plan.loans),
        ctx.can.edit ? h('div', { class: 'toolbar' }, busyButton(L('احفظ وجهّز المذكرة', 'Save and draft the memo'), async () => {
          const created = await planApi.create(ctx.orgId, test.id, goal, getLanguage());
          navigate(`mizan/${test.id}/plan/${created.id}`);
        }, { variant: 'primary' })) : null));
    } catch (error) {
      result.replaceChildren(notice(errorMessage(error), 'warning'));
    }
  };

  loadInto(saved, () => planApi.list(ctx.orgId, test.id), (plans) => (plans.length ? h('div', {},
    h('h3', {}, L('الخطط المحفوظة', 'Saved plans')),
    table([
      { label: L('الهدف', 'Goal'), cell: (plan) => h('a', { href: `#/mizan/${test.id}/plan/${plan.id}` }, goalText(plan.goal)) },
      { label: L('القروض', 'Loans'), num: true, cell: (plan) => num(plan.loan_count) },
      { label: L('غير المغطى فيها', 'Not covered in them'), num: true, cell: (plan) => aed(plan.covered) },
      { label: L('الحالة', 'Status'), cell: status },
      { label: L('التاريخ', 'Date'), cell: (plan) => dateTime(plan.created_at) },
    ], plans, L('الخطط المحفوظة', 'Saved plans'))) : null));

  // Without Climate Guard AI on the server, the person fills the form.
  const byWords = ctx.can.edit && test.can_read_goal;

  return card(L('خطة التغطية', 'Coverage plan'), h('div', { class: 'stack no-print' },
    byWords ? field(L('هدفك بكلماتك', 'Your goal, in your own words'), text, L(
      'مثال: أريد مراجعة أقل عدد من القروض يمثل نصف المبلغ غير المغطى. لا تكتب أسماء عملاء.',
      'Example: review the fewest loans that hold half of the uncovered amount. Do not write customer names.',
    )) : null,
    byWords ? h('div', { class: 'toolbar' }, busyButton(L('املأ النموذج', 'Fill the form'), read)) : null,
    message, form,
    h('div', { class: 'toolbar' }, busyButton(L('احسب الخطة', 'Calculate the plan'), calculate, { variant: ctx.can.edit ? 'primary' : 'secondary' })),
    result, saved), {
    note: L('أقل عدد من القروض يستحق المراجعة أولًا، بحسب هدفك. يحسبها CCR بالفلس، ولا يتواصل مع أي عميل.', 'The fewest loans to review first for your goal. CCR calculates them to the fils, and contacts no customer.'),
  });
}

const status = (plan) => (plan.approved_at
  ? badge(L('معتمدة', 'Approved'), 'success') : badge(L('مسودة', 'Draft'), 'warning'));

// ---------- A saved plan ----------

export function planPage(ctx, testId, planId) {
  const content = region();
  loadInto(content, () => planApi.get(ctx.orgId, testId, planId), (plan, refresh) => drawPlan(ctx, plan, refresh));
  return content;
}

function drawPlan(ctx, plan, refresh) {
  return page(
    pageHeader(L('خطة التغطية', 'Coverage plan'), goalText(plan.goal),
      [button(L('طباعة', 'Print'), () => window.print())],
      [plan.test_name, `#/mizan/${plan.mizan_test_id}`]),
    plan.is_demo ? notice(L('بيانات أو نسب تجريبية. لا تستخدم هذه الخطة لاتخاذ قرار.', 'Demo data or demo rates. Do not use this plan for a decision.'), 'warning') : null,
    outcome(plan.result),
    scenarioNotice(),
    card(L('قروض للمراجعة', 'Loans to review'), loansTable(plan.result.loans, {
      reviews: () => plan.reviews,
      onReview: plan.approved_at || !ctx.can.edit ? null : (loan, redraw) =>
        reviewDialog(loan, plan.reviews[loan.rank], async (values) => {
          const saved = await planApi.reviewLoan(ctx.orgId, plan.mizan_test_id, plan.id, loan.rank, values);
          // Only the table is drawn again, so that an unsaved memo stays.
          plan.reviews = saved.reviews;
          redraw();
        }),
    }), {
      note: L('الأكبر فجوة أولًا، لأنه يحقق الهدف بأقل عدد من القروض.', 'The largest gap first, because that reaches the goal with the fewest loans.'),
    }),
    memoCard(ctx, plan, refresh),
    card(L('سجل الخطة', 'Plan record'), facts([
      [L('الحالة', 'Status'), status(plan)],
      [L('أعدّها', 'Made by'), h('bdi', {}, plan.created_by)],
      [L('التاريخ', 'Date'), dateTime(plan.created_at)],
      ...(plan.approved_at ? [
        [L('اعتمدها', 'Approved by'), h('bdi', {}, plan.approved_by)],
        [L('تاريخ الاعتماد', 'Approved on'), dateTime(plan.approved_at)],
      ] : []),
    ])),
  );
}

const openReviews = (plan) =>
  plan.result.loans.filter((loan) => !plan.reviews[loan.rank]?.action).length;

function memoCard(ctx, plan, refresh) {
  const heading = L('مذكرة لجنة المخاطر', 'Memo for the risk committee');
  const words = (text) => h('div', { class: 'memo', dir: 'auto' }, text);
  if (plan.approved_at || !ctx.can.edit) return card(heading, words(plan.memo));

  const memo = h('textarea', { class: 'input memo__edit', id: 'ccr-plan-memo', rows: 16, maxlength: 6000, dir: 'auto' });
  memo.value = plan.memo;
  const { orgId } = ctx;
  const ids = [plan.mizan_test_id, plan.id];

  return card(heading, h('div', { class: 'stack' },
    h('div', { class: 'no-print' }, field(L('نص المذكرة', 'Memo text'), memo, L('راجع النص وعدّله قبل الاعتماد.', 'Review and edit the text before you approve it.'))),
    h('div', { class: 'print-only' }, words(plan.memo)),
    h('div', { class: 'toolbar no-print' },
      button(L('اعتماد الخطة', 'Approve the plan'), () => confirmDialog({
        title: L('اعتماد الخطة؟', 'Approve this plan?'),
        message: [
          openReviews(plan) ? L(`قروض لم يُختر لها إجراء: ${num(openReviews(plan))}.`, `Loans without a chosen action: ${num(openReviews(plan))}.`) : '',
          L('يُحفظ النص الظاهر أمامك، ولا يمكن تعديل الخطة أو المراجعات بعد ذلك. لا يتواصل CCR مع أي عميل.', 'The text on your screen is saved, and neither the plan nor the reviews can be changed after that. CCR contacts no customer.'),
        ].filter(Boolean).join(' '),
        confirmLabel: L('اعتماد الخطة', 'Approve the plan'),
        onConfirm: async () => { await planApi.approve(orgId, ...ids, memo.value); await refresh(); },
      }), { variant: 'primary' }),
      busyButton(L('حفظ المسودة', 'Save the draft'), async () => {
        await planApi.saveMemo(orgId, ...ids, memo.value);
        notify(L('حُفظت المسودة.', 'The draft is saved.'), 'success');
        await refresh();
      }),
      plan.can_write_memo ? button(L('اكتبها بـClimate Guard AI', 'Let Climate Guard AI write it'), () => confirmDialog({
        title: L('كتابة مذكرة جديدة؟', 'Write a new memo?'),
        message: L('يكتب Climate Guard AI مسودة من أرقام الخطة، وتحل محل النص الحالي وأي تعديل عليه.', 'Climate Guard AI writes a draft from the numbers of the plan. It replaces the present text and your changes to it.'),
        confirmLabel: L('كتابة مذكرة جديدة', 'Write a new memo'),
        onConfirm: async () => { await planApi.writeMemo(orgId, ...ids, getLanguage()); await refresh(); },
      })) : null)));
}
