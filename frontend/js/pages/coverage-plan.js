// CCR — The coverage plan: which loans to bring back under cover first.
// Climate Guard AI reads a goal and drafts a memo. The server calculates
// everything, and a member of staff checks and approves.

import { planApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { formatNumber } from '../core/formatters.js';
import { navigate } from '../core/router.js';
import { getLanguage } from '../i18n/index.js';
import { confirmDialog } from '../ui/dialog.js';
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
  reduce_pct: { label: () => L('خفض المبلغ بنسبة مئوية', 'Lower the amount by a percentage'), text: (v) => L(`خفض المبلغ غير المغطى بنسبة ${pct(v)}`, `Lower the uncovered amount by ${pct(v)}`) },
  reduce_amount: { label: () => L('خفض المبلغ بقيمة بالدرهم', 'Lower the amount by dirhams'), text: (v) => L(`خفض المبلغ غير المغطى بقيمة ${aed(v)}`, `Lower the uncovered amount by ${aed(v)}`) },
  remaining_at_most: { label: () => L('ألا يتبقى أكثر من مبلغ بالدرهم', 'Leave at most an amount in dirhams'), text: (v) => L(`ألا يتبقى أكثر من ${aed(v)}`, `Leave at most ${aed(v)}`) },
  loan_count: { label: () => L('أفضل نتيجة بعدد محدد من القروض', 'The best result with a number of loans'), text: (v) => L(`أفضل نتيجة، بعدد قروض: ${num(v)}`, `The best result. Number of loans: ${num(v)}`) },
};

function goalText(goal) {
  const scope = [list(goal.emirates, placeName), list(goal.property_types, mizanTypeLabel)].filter(Boolean);
  return `${GOALS[goal.kind].text(goal.value)}${scope.length ? ` (${scope.join(L('، ', ', '))})` : ''}`;
}

const outcome = (result) => h('dl', { class: 'stat-strip stat-strip--three' }, ...[
  [L('القروض في الخطة', 'Loans in the plan'), num(result.loan_count), L(`من ${num(result.uncovered_loan_count)} غير مغطاة.`, `Of ${num(result.uncovered_loan_count)} not covered.`)],
  [L('ما تغطيه الخطة', 'Covered by the plan'), aed(result.covered), L(`${pct(result.covered_pct)} من ${aed(result.uncovered_before)}.`, `${pct(result.covered_pct)} of ${aed(result.uncovered_before)}.`)],
  [L('ما يتبقى دون تغطية', 'Still not covered'), aed(result.uncovered_after), L('بعد تنفيذ الخطة كاملة.', 'After the whole plan is carried out.')],
].map(([label, value, note]) => h('div', { class: 'stat' },
  h('dt', { class: 'stat__label' }, label),
  h('dd', { class: 'stat__value' }, value),
  h('dd', { class: 'stat__note' }, note))));

function loansTable(loans) {
  const target = region();
  const draw = (offset) => target.replaceChildren(...[
    table([
      { label: L('الترتيب', 'Order'), num: true, cell: (loan) => num(loan.rank) },
      { label: L('القرض', 'Loan'), cell: (loan) => h('div', {},
        h('bdi', { class: 'code' }, loan.loan_reference || loan.properties[0]),
        h('div', { class: 'field__hint' }, L('العقار: ', 'Property: '), h('bdi', {}, list(loan.properties)))) },
      { label: L('النوع والموقع', 'Type and location'), cell: (loan) => h('div', {}, list(loan.property_types, mizanTypeLabel), h('div', { class: 'field__hint' }, list(loan.emirates, placeName) || '—')) },
      { label: L('سداد أو نقد', 'Repayment or cash'), num: true, cell: (loan) => aed(loan.amount) },
      { label: L('أو عقار إضافي بقيمة', 'Or more property worth'), num: true, cell: (loan) => aed(loan.property_value) },
      { label: L('المغطى حتى هنا', 'Covered up to here'), num: true, cell: (loan) => pct(loan.covered_so_far_pct) },
    ], loans.slice(offset, offset + ROWS), L('قروض الخطة', 'Loans in the plan'), { wide: true }),
    pager({ offset, limit: ROWS, total: loans.length, onChange: draw }),
  ].filter(Boolean));
  draw(0);
  return h('div', { class: 'stack' }, target, h('p', { class: 'field__hint' }, L(
    'لكل قرض خيار واحد يكفي. قيمة العقار الإضافي محسوبة اليوم، وتبقى كافية بعد أعلى نسبة انخفاض على عقارات القرض نفسه.',
    'One of the two is enough for each loan. The value of more property is today’s value. It is still enough after the highest rate on the property of the same loan.',
  )));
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
        outcome(plan), loansTable(plan.loans),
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
      { label: L('المغطى', 'Covered'), num: true, cell: (plan) => aed(plan.covered) },
      { label: L('الحالة', 'Status'), cell: status },
      { label: L('التاريخ', 'Date'), cell: (plan) => dateTime(plan.created_at) },
    ], plans, L('الخطط المحفوظة', 'Saved plans'))) : null));

  return card(L('خطة التغطية', 'Coverage plan'), h('div', { class: 'stack no-print' },
    ctx.can.edit ? field(L('هدفك بكلماتك', 'Your goal, in your own words'), text, L(
      'مثال: قلّل المبلغ غير المغطى إلى النصف بأقل عدد من العملاء. لا تكتب أسماء عملاء.',
      'Example: bring the uncovered amount down by half with the fewest customers. Do not write customer names.',
    )) : null,
    ctx.can.edit ? h('div', { class: 'toolbar' }, busyButton(L('املأ النموذج', 'Fill the form'), read)) : null,
    message, form,
    h('div', { class: 'toolbar' }, busyButton(L('احسب الخطة', 'Calculate the plan'), calculate, { variant: ctx.can.edit ? 'primary' : 'secondary' })),
    result, saved), {
    note: L('أقل عدد من القروض يحقق هدفك، والمطلوب لكل قرض. يحسبها CCR بالفلس، ولا يتواصل مع أي عميل.', 'The fewest loans that reach your goal, and what each one needs. CCR calculates it to the fils, and contacts no customer.'),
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
    memoCard(ctx, plan, refresh),
    card(L('القروض بالترتيب', 'Loans in order'), loansTable(plan.result.loans), {
      note: L('الأكبر أولًا، لأنه يحقق الهدف بأقل عدد من القروض.', 'The largest first, because that reaches the goal with the fewest loans.'),
    }),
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
        message: L('يُحفظ النص الظاهر أمامك، ولا يمكن تعديل الخطة بعد ذلك. لا يتواصل CCR مع أي عميل.', 'The text on your screen is saved, and the plan cannot be changed after that. CCR contacts no customer.'),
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
