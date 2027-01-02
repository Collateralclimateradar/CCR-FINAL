// CCR — Mizan: a climate stress test of the bank's collateral.
// The server calculates and checks every number. This page only shows them.

import { mizanApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { formatNumber } from '../core/formatters.js';
import { navigate } from '../core/router.js';
import { coverageCard, planPage } from './coverage-plan.js';
import { openDialog } from '../ui/dialog.js';
import {
  badge, busyButton, button, card, emptyState, facts, field, loadInto,
  notice, page, pageHeader, pager, region, saveFile, syntheticBadge, table,
} from '../ui/components.js';
import {
  L, dateTime, day, demoOnlyNote, mizanHazardLabel, mizanReasonLabel, mizanTypeLabel,
  mizanWarningLabel, money, num, placeName,
} from '../ui/text.js';

const LIMIT = 50;
const HAZARDS = ['storm_surge', 'rainfall_flood'];
const EXCEL = '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

const title = () => L('ميزان', 'Mizan');
const aed = (value) => money(value, 'AED');
const pct = (value) => (value === null || value === undefined ? '—' : `\u2066${formatNumber(value, { maximumFractionDigits: 6 })}%\u2069`);
/** Reasons and warnings, the most frequent first. */
const counted = (counts) => Object.entries(counts).sort((a, b) => b[1] - a[1]);
const lines = (items) => h('div', {}, ...items.map((item) => h('div', {}, item)));

const demoRatesNotice = () => notice(L(
  'نسب الانخفاض تجريبية وليست رسمية. لا تستخدم هذه النتيجة لاتخاذ قرار. ارفع نسب البنك للحصول على نتيجة حقيقية.',
  'The rates are for a demo and are not official. Do not use this result for a decision. Upload the bank’s own rates for a real result.',
), 'warning');

export const mizanPage = (ctx) => {
  const [testId, part, planId] = ctx.params;
  if (part === 'plan' && planId) return planPage(ctx, testId, planId);
  return testId ? resultPage(ctx, testId) : startPage(ctx);
};

// ---------- Start ----------

function startPage(ctx) {
  const saved = region();
  const paging = { offset: 0 };

  const refresh = loadInto(saved, () => mizanApi.list(ctx.orgId, { limit: 20, offset: paging.offset }), ({ items, total }) => {
    if (!items.length) {
      return emptyState(L('لا توجد اختبارات محفوظة', 'No saved tests'), ctx.can.edit
        ? L('ابدأ بالمثال التجريبي لترى شكل النتيجة.', 'Start with the demo to see what a result looks like.') : null);
    }
    return [
      table([
        { label: L('الاختبار', 'Test'), cell: (test) => h('div', {}, h('a', { href: `#/mizan/${test.id}` }, h('bdi', {}, test.name)), ' ', syntheticBadge(test.is_synthetic)) },
        { label: L('الخطر', 'Hazard'), cell: (test) => mizanHazardLabel(test.hazard) },
        { label: L('محسوب', 'Calculated'), num: true, cell: (test) => coverage(test.summary) },
        { label: L('انخفاض القيمة', 'Fall in value'), num: true, cell: (test) => aed(test.summary.totals.loss) },
        { label: L('غير مغطى بعد الصدمة', 'Not covered after the shock'), num: true, cell: (test) => aed(test.summary.totals.uncovered_after) },
        { label: L('التاريخ', 'Date'), cell: (test) => dateTime(test.created_at) },
      ], items, L('الاختبارات المحفوظة', 'Saved tests')),
      pager({ offset: paging.offset, limit: 20, total, onChange: (offset) => { paging.offset = offset; refresh(); } }),
    ];
  });

  return page(
    pageHeader(title(), L(
      'اختبار الضغط المناخي للضمانات: كم تنخفض قيمة العقارات إذا وقع الفيضان، وكم من القروض يبقى بلا تغطية.',
      'Climate stress test of collateral: how much property value falls in a flood, and how much of the loans is no longer covered.',
    )),
    ctx.can.edit ? newTest(ctx) : null,
    card(L('الاختبارات المحفوظة', 'Saved tests'), saved, {
      note: L('لا يمكن تعديل اختبار محفوظ أو حذفه.', 'A saved test cannot be changed or deleted.'),
    }),
  );
}

// \u2067 isolates Arabic text, because number cells run from left to right.
const coverage = (summary) => L(
  `\u2067${num(summary.calculated_count)} من ${num(summary.row_count)}\u2069`,
  `${num(summary.calculated_count)} of ${num(summary.row_count)}`,
);

function newTest(ctx) {
  const outcome = region();
  const reset = () => outcome.replaceChildren();
  const fileInput = (id) => h('input', { id, type: 'file', class: 'input', accept: EXCEL, onChange: reset });
  const select = (id, options) => h('select', { id, class: 'input', onChange: reset },
    ...options.map(([value, label]) => h('option', { value }, label)));

  const portfolio = fileInput('ccr-mizan-collateral');
  const portfolioField = field(L('ملف الضمانات', 'Collateral file'), portfolio, L(
    'صف لكل عقار: المرجع، والنوع، والقيمة وتاريخها، والقرض، والعملة، ورقم منطقة الفيضان من 1 إلى 5.',
    'One row per property: reference, type, value and its date, loan, currency, and flood zone from 1 to 5.',
  ));
  portfolioField.hidden = true;
  const source = select('ccr-mizan-source', [
    ['records', L('الضمانات والقروض المسجلة في CCR', 'The collateral and loans recorded in CCR')],
    ['file', L('ملف أرفعه الآن', 'A file that I upload now')],
  ]);
  source.addEventListener('change', () => { portfolioField.hidden = source.value !== 'file'; });
  const rates = fileInput('ccr-mizan-rates');
  const hazard = select('ccr-mizan-hazard', HAZARDS.map((key) => [key, mizanHazardLabel(key)]));
  const kind = select('ccr-mizan-kind', [
    ['', L('اختر', 'Choose')],
    ...(ctx.can.platform ? [] : [['real', L('بيانات حقيقية', 'Real data')]]),
    ['demo', L('بيانات تجريبية', 'Demo data')],
  ]);
  const name = h('input', { id: 'ccr-mizan-name', type: 'text', class: 'input', maxlength: 120, dir: 'auto' });
  const failure = h('div', { class: 'form-error', role: 'alert', hidden: true });

  const save = async (request) => {
    const test = await mizanApi.create(ctx.orgId, request);
    navigate(`mizan/${test.id}`);
  };

  const check = () => {
    const fromRecords = source.value === 'records';
    const problem = (!fromRecords && !portfolio.files.length && L('اختر ملف الضمانات.', 'Choose the collateral file.'))
      || (!kind.value && L('حدد هل البيانات حقيقية أم تجريبية.', 'Say whether the data is real or for a demo.'))
      || (!rates.files.length && kind.value === 'real'
        && L('أضف ملف نسب الانخفاض. النسب التجريبية لا تُستخدم مع البيانات الحقيقية.', 'Add the rates file. Demo rates are not used with real data.'));
    failure.textContent = problem || '';
    failure.hidden = !problem;
    if (problem) return;
    const request = {
      ...(fromRecords ? { fromRecords } : { portfolio: portfolio.files[0] }), rates: rates.files[0], hazard: hazard.value, isSynthetic: kind.value === 'demo',
    };
    const target = region();
    outcome.replaceChildren(target);
    loadInto(target, () => mizanApi.preview(ctx.orgId, request), (preview) => drawPreview(request, preview));
  };

  const drawPreview = (request, { summary, left_out: leftOut, uses_demo_rates: demoRates }) => h('div', { class: 'stack' },
    h('h3', {}, request.fromRecords ? L('نتيجة فحص السجلات', 'Check of the records') : L('نتيجة قراءة الملف', 'File check')),
    notice(L(
      `سيُحسب ${num(summary.calculated_count)} عقارًا من أصل ${num(summary.row_count)}. لم يُحفظ شيء بعد.`,
      `${num(summary.calculated_count)} of ${num(summary.row_count)} properties will be calculated. Nothing is saved yet.`,
    ), summary.left_out_count ? 'warning' : 'success'),
    demoRates ? demoRatesNotice() : null,
    request.fromRecords && ['ZONE_MISSING', 'VALUE_MISSING', 'LOAN_NOT_LINKED'].some((code) => summary.left_out_reasons[code]) ? notice(L(
      'أكمل الناقص من صفحة العقار: «تعديل» لمنطقة الفيضان، و«إضافة تقييم» للقيمة. والقرض يُربط من صفحته.',
      'Complete what is missing on the property’s page: “Edit” for the flood zone and “Add valuation” for the value. A loan is linked from its own page.',
    )) : null,
    summary.left_out_count ? countTable(summary.left_out_reasons, mizanReasonLabel, L('سبب الاستبعاد', 'Why it is left out')) : null,
    leftOut.length ? h('details', { class: 'disclosure' },
      h('summary', {}, L('العقارات المستبعدة', 'Properties left out')),
      leftOutTable(leftOut.slice(0, 200), request.fromRecords),
      leftOut.length > 200 ? h('p', { class: 'field__hint' }, L(`يظهر أول 200 من ${num(leftOut.length)}.`, `Showing the first 200 of ${num(leftOut.length)}.`)) : null) : null,
    summary.calculated_count ? h('div', { class: 'stack' },
      field(L('اسم الاختبار', 'Name of the test'), name, L('مثال: الربع الرابع 2026.', 'Example: Q4 2026.')),
      h('div', { class: 'toolbar' }, busyButton(L('احسب واحفظ', 'Calculate and save'), () => save({
        ...request, name: name.value.trim() || `${mizanHazardLabel(request.hazard)} ${summary.as_of}`,
      }), { variant: 'primary' }))) : null);

  const download = (file) => async () => saveFile(await mizanApi.demoFile(ctx.orgId, file));
  const demo = async () => {
    const { blob, filename } = await mizanApi.demoFile(ctx.orgId, 'collateral');
    await save({
      portfolio: new File([blob], filename), hazard: 'storm_surge', isSynthetic: true, name: L('مثال تجريبي', 'Demo'),
    });
  };

  return card(L('اختبار جديد', 'New test'), h('div', { class: 'stack' },
    ctx.can.platform ? notice(demoOnlyNote(), 'warning') : null,
    h('div', { class: 'form-grid' },
      field(L('بيانات الضمانات', 'Collateral data'), source, L(
        'يستخدم ميزان آخر تقييم لكل عقار، ورصيد قرضه القائم، ومنطقة الفيضان المسجلة.',
        'Mizan uses each property’s latest valuation, its open loan and the recorded flood zone.',
      )),
      portfolioField,
      field(L('ملف نسب الانخفاض (اختياري)', 'Rates file (optional)'), rates, L(
        'النسب التي يعتمدها البنك لكل خطر ومنطقة ونوع عقار. بدونه تُستخدم نسب تجريبية.',
        'The bank’s rates for each hazard, zone and property type. Without it, demo rates are used.',
      )),
      field(L('الخطر', 'Hazard'), hazard),
      field(L('هل البيانات حقيقية أم تجريبية؟', 'Is the data real or for a demo?'), kind)),
    failure,
    h('div', { class: 'toolbar' },
      button(L('فحص البيانات', 'Check the data'), check, { variant: 'primary' }),
      busyButton(L('تشغيل المثال التجريبي', 'Run the demo'), demo)),
    outcome), {
    actions: [
      busyButton(L('نموذج ملف الضمانات', 'Sample collateral file'), download('collateral')),
      busyButton(L('نموذج ملف النسب', 'Sample rates file'), download('rates')),
    ],
  });
}

const countTable = (counts, label, heading) => table([
  { label: heading, cell: ([key]) => label(key) },
  { label: L('العقارات', 'Properties'), num: true, cell: ([, count]) => num(count) },
], counted(counts), heading);

const leftOutTable = (items, fromRecords) => table([
  ...(fromRecords ? [] : [{ label: L('الصف', 'Row'), num: true, cell: (item) => num(item.row_number) }]),
  { label: L('المرجع', 'Reference'), cell: (item) => h('bdi', { class: 'code' }, item.reference || '—') },
  { label: L('السبب', 'Reason'), cell: (item) => lines(item.reasons.map(mizanReasonLabel)) },
], items, L('العقارات المستبعدة', 'Properties left out'));

// ---------- Result ----------

const stat = (label, value, note) => h('div', { class: 'stat' },
  h('dt', { class: 'stat__label' }, label),
  h('dd', { class: 'stat__value' }, value),
  h('dd', { class: 'stat__note' }, note));

function resultPage(ctx, testId) {
  const content = region();
  loadInto(content, () => mizanApi.get(ctx.orgId, testId), (test) => drawResult(ctx, test));
  return content;
}

function drawResult(ctx, test) {
  const { summary } = test;
  const { totals, range } = summary;
  const warnings = counted(summary.warnings);

  return page(
    pageHeader(h('bdi', {}, test.name), L(
      `${mizanHazardLabel(test.hazard)}. محسوب على ${coverage(summary)} عقارًا.`,
      `${mizanHazardLabel(test.hazard)}. Calculated for ${coverage(summary)} properties.`,
    ), [busyButton(L('تنزيل Excel', 'Download Excel'), async () => saveFile(await mizanApi.download(ctx.orgId, test.id)), { variant: 'primary' })],
    [title(), '#/mizan']),
    test.is_unchanged ? null : notice(L('محتوى هذا الاختبار لا يطابق بصمته. لا تعتمد عليه، وأبلغ مسؤول المنصة.', 'The content of this test does not match its fingerprint. Do not rely on it, and tell the platform administrator.'), 'danger'),
    test.uses_demo_rates ? demoRatesNotice() : null,
    summary.rate_warnings.includes('RATES_FALL_WITH_ZONE') ? notice(L('في ملف النسب منطقة أشد خطرًا نسبتها أقل من منطقة أخف. راجع الملف.', 'In the rates file, a more severe zone has a lower rate than a milder one. Check the file.'), 'warning') : null,
    h('dl', { class: 'stat-strip' },
      stat(L('انخفاض قيمة العقارات', 'Fall in property value'), aed(totals.loss), L(`${pct(totals.loss_pct)} من ${aed(totals.value_before)}.`, `${pct(totals.loss_pct)} of ${aed(totals.value_before)}.`)),
      stat(L('قروض غير مغطاة بعد الصدمة', 'Loans not covered after the shock'), aed(totals.uncovered_after), L(`كانت ${aed(totals.uncovered_before)} قبلها.`, `It was ${aed(totals.uncovered_before)} before.`)),
      stat(L('الزيادة بسبب الصدمة', 'Increase because of the shock'), aed(totals.additional_uncovered), L('الجزء الذي لم يعد العقار يغطيه.', 'The part that property no longer covers.')),
      stat(L('القرض إلى القيمة بعد الصدمة', 'Loan to value after the shock'), pct(totals.ltv_after), L(`كانت ${pct(totals.ltv_before)} قبلها.`, `It was ${pct(totals.ltv_before)} before.`))),
    range ? card(L('نطاق النتيجة', 'Range of the result'), table([
      { label: L('النسب المستخدمة', 'Rates used'), cell: (row) => row[0] },
      { label: L('انخفاض القيمة', 'Fall in value'), num: true, cell: (row) => aed(row[1].loss) },
      { label: L('النسبة', 'Percent'), num: true, cell: (row) => pct(row[1].loss_pct) },
      { label: L('غير مغطى', 'Not covered'), num: true, cell: (row) => aed(row[1].uncovered_after) },
    ], [[L('الأقل', 'Low'), range.low], [L('الأساسية', 'Central'), totals], [L('الأعلى', 'High'), range.high]], L('نطاق النتيجة', 'Range of the result'))) : null,
    Number(totals.uncovered_after) > 0 ? coverageCard(ctx, test) : null,
    groupsCard(summary),
    itemsCard(ctx, test),
    warnings.length ? card(L('نقاط تحتاج إلى مراجعة', 'Points to check'), countTable(summary.warnings, mizanWarningLabel, L('الملاحظة', 'Point')), {
      note: L('لا تغيّر هذه الملاحظات أي رقم.', 'These points do not change any number.'),
    }) : null,
    recordCard(test),
  );
}

function groupsCard(summary) {
  const target = region();
  const names = {
    emirate: (key) => (key === 'unknown' ? L('غير معروفة', 'Not known') : placeName(key)),
    property_type: mizanTypeLabel,
    zone: (key) => L(`المنطقة ${num(key)}`, `Zone ${num(key)}`),
  };
  const headings = {
    emirate: L('الإمارة', 'Emirate'), property_type: L('نوع العقار', 'Property type'), zone: L('منطقة الفيضان', 'Flood zone'),
  };
  const choice = h('select', { class: 'input toolbar__select', 'aria-label': L('التجميع حسب', 'Group by'), onChange: () => draw() },
    ...Object.entries(headings).map(([key, label]) => h('option', { value: key }, label)));
  const draw = () => {
    const by = choice.value;
    const rows = Object.entries(summary.groups[by]);
    if (by !== 'zone') rows.sort((a, b) => Number(b[1].loss) - Number(a[1].loss));
    target.replaceChildren(table([
      { label: headings[by], cell: ([key]) => names[by](key) },
      { label: L('العقارات', 'Properties'), num: true, cell: ([, line]) => num(line.count) },
      { label: L('القيمة قبل', 'Value before'), num: true, cell: ([, line]) => aed(line.value_before) },
      { label: L('الانخفاض', 'Fall'), num: true, cell: ([, line]) => h('div', {}, aed(line.loss), h('div', { class: 'field__hint' }, pct(line.loss_pct))) },
      { label: L('غير مغطى بعد الصدمة', 'Not covered after'), num: true, cell: ([, line]) => aed(line.uncovered_after) },
    ], rows, L('النتيجة حسب المجموعة', 'Result by group')));
  };
  draw();
  return card(L('أين تتركز الخسارة', 'Where the loss is'), target, {
    actions: [choice], note: L('مجموع كل جدول يساوي الإجمالي بالفلس.', 'Every table adds up to the total, to the fils.'),
  });
}

function itemsCard(ctx, test) {
  const target = region();
  const paging = { offset: 0 };
  const view = h('select', { class: 'input toolbar__select', 'aria-label': L('عرض', 'View'), onChange: () => { paging.offset = 0; refresh(); } },
    h('option', { value: 'calculated' }, L('كل العقارات المحسوبة', 'All calculated properties')),
    h('option', { value: 'uncovered' }, L('قروض غير مغطاة بعد الصدمة', 'Loans not covered after the shock')),
    h('option', { value: 'warnings' }, L('تحتاج إلى مراجعة', 'To check')),
    h('option', { value: 'left_out' }, L('مستبعدة من الحساب', 'Left out')));

  const load = () => {
    const part = { limit: LIMIT, offset: paging.offset };
    return view.value === 'uncovered'
      ? mizanApi.uncoveredLoans(ctx.orgId, test.id, part)
      : mizanApi.items(ctx.orgId, test.id, { view: view.value, ...part });
  };
  const refresh = loadInto(target, load, ({ items, total }) => {
    if (!items.length) {
      return emptyState(view.value === 'uncovered'
        ? L('كل القروض مغطاة بعد الصدمة', 'Every loan is covered after the shock')
        : L('لا توجد عقارات في هذا العرض', 'No properties in this view'), null);
    }
    return [
      items[0].properties ? uncoveredTable(items) : items[0].result ? table([
        { label: L('العقار', 'Property'), cell: (item) => h('div', {}, h('bdi', { class: 'code' }, item.reference), h('div', { class: 'field__hint' }, mizanTypeLabel(item.property_type))) },
        { label: L('الموقع', 'Location'), cell: (item) => h('div', {}, item.emirate ? placeName(item.emirate) : '—', h('div', { class: 'field__hint' }, L(`المنطقة ${num(item.zone)}`, `Zone ${num(item.zone)}`))) },
        { label: L('الانخفاض', 'Fall'), num: true, cell: ({ result, shock_pct: shock }) => h('div', {}, aed(result.loss), h('div', { class: 'field__hint' }, pct(shock))) },
        { label: L('القيمة بعد', 'Value after'), num: true, cell: ({ result }) => aed(result.value_after) },
        { label: L('غير مغطى', 'Not covered'), num: true, cell: ({ result }) => aed(result.uncovered_after) },
        { label: L('الشرح', 'Explanation'), actions: true, cell: (item) => h('div', {}, item.warnings.length ? badge(L('راجع', 'Check'), 'warning') : null, button(L('كيف حُسب؟', 'How?'), () => explain(test, item), { 'aria-label': L(`كيف حُسب ${item.reference}؟`, `How was ${item.reference} calculated?`) })) },
      ], items, L('العقارات', 'Properties'), { wide: true }) : leftOutTable(items, test.summary.from_records),
      pager({ offset: paging.offset, limit: LIMIT, total, onChange: (offset) => { paging.offset = offset; refresh(); } }),
    ];
  });

  return card(L('العقارات والقروض', 'Properties and loans'), target, {
    actions: [view], note: L('الأكثر تأثرًا أولًا.', 'The most affected first.'),
  });
}

const uncoveredTable = (loans) => table([
  { label: L('القرض', 'Loan'), cell: (loan) => h('div', {},
    h('bdi', { class: 'code' }, loan.loan_reference || loan.properties[0]),
    h('div', { class: 'field__hint' }, L('العقار: ', 'Property: '), h('bdi', {}, loan.properties.join(', ')))) },
  { label: L('النوع والموقع', 'Type and location'), cell: (loan) => h('div', {},
    loan.property_types.map(mizanTypeLabel).join(L('، ', ', ')),
    h('div', { class: 'field__hint' }, loan.emirates.map(placeName).join(L('، ', ', ')) || '—')) },
  { label: L('رصيد القرض', 'Loan balance'), num: true, cell: (loan) => aed(loan.loan_balance) },
  { label: L('قيمة العقار بعد الصدمة', 'Property value after the shock'), num: true, cell: (loan) => aed(loan.value_after) },
  { label: L('غير مغطى', 'Not covered'), num: true, cell: (loan) => aed(loan.uncovered_after) },
], loans, L('قروض غير مغطاة بعد الصدمة', 'Loans not covered after the shock'), { wide: true });

/** Every step behind one property, with the source of each number. */
function explain(test, item) {
  const { result } = item;
  const ratesSource = test.uses_demo_rates ? L('النسب التجريبية', 'the demo rates') : L('ملف نسب البنك', 'the bank’s rates file');
  const source = test.summary.from_records ? L('مسجل في CCR', 'Recorded in CCR') : L(`من الملف، الصف ${num(item.row_number)}`, `From the file, row ${num(item.row_number)}`);
  const shared = result.loan_amount !== item.loan_balance;
  const steps = [
    ...(item.loan_reference ? [[L('رقم القرض', 'Loan reference'), h('bdi', { class: 'code' }, item.loan_reference), source]] : []),
    [L('القيمة قبل الصدمة', 'Value before the shock'), aed(result.value_before), item.value_is_derived
      ? L('محسوبة: القرض ÷ نسبة القرض إلى القيمة المكتوبة في الملف', 'Worked out: loan ÷ the loan-to-value ratio in the file')
      : `${source}${item.value_date ? L(`، بتاريخ ${day(item.value_date)}`, `, dated ${day(item.value_date)}`) : ''}`],
    [L('نسبة الانخفاض', 'Rate'), pct(item.shock_pct), L(`${mizanTypeLabel(item.property_type)}، المنطقة ${num(item.zone)}، من ${ratesSource}`, `${mizanTypeLabel(item.property_type)}, zone ${num(item.zone)}, from ${ratesSource}`)],
    [L('الانخفاض', 'Fall'), aed(result.loss), L('القيمة × النسبة، مقربة إلى أقرب فلس', 'Value × rate, rounded to the nearest fils')],
    [L('القيمة بعد الصدمة', 'Value after the shock'), aed(result.value_after), L('القيمة − الانخفاض', 'Value − fall')],
    [L('رصيد القرض', 'Loan balance'), aed(item.loan_balance), source],
    ...(shared ? [[L('حصة هذا العقار من القرض', 'This property’s part of the loan'), aed(result.loan_amount), L('القرض مضمون بأكثر من عقار، ووُزع حسب قيمها حتى لا يُحسب مرتين', 'Several properties secure the loan. It is split by their values, so that it counts once')]] : []),
    [L('غير مغطى قبل الصدمة', 'Not covered before'), aed(result.uncovered_before), L('ما يزيد من القرض على القيمة قبل الصدمة', 'The part of the loan above the value before the shock')],
    [L('غير مغطى بعد الصدمة', 'Not covered after'), aed(result.uncovered_after), shared
      ? L('حصة هذا العقار مما يزيد من القرض كله على قيمة عقاراته كلها', 'This property’s part of what the whole loan exceeds all its properties by')
      : L('ما يزيد من القرض على القيمة بعد الصدمة', 'The part of the loan above the value after the shock')],
    [L('القرض إلى القيمة', 'Loan to value'), L(`\u2067${pct(result.ltv_before)} ثم ${pct(result.ltv_after)}\u2069`, `${pct(result.ltv_before)}, then ${pct(result.ltv_after)}`), L('للقرض كله، قبل الصدمة وبعدها', 'For the whole loan, before and after the shock')],
  ];
  openDialog({
    title: L(`كيف حُسب ${item.reference}؟`, `How was ${item.reference} calculated?`), wide: true,
    content: h('div', { class: 'stack' },
      item.warnings.length ? notice(lines(item.warnings.map(mizanWarningLabel)), 'warning') : null,
      table([
        { label: L('الخطوة', 'Step'), cell: (step) => step[0] },
        { label: L('الرقم', 'Number'), num: true, cell: (step) => step[1] },
        { label: L('المصدر أو الطريقة', 'Source or method'), cell: (step) => step[2] },
      ], steps, L('خطوات الحساب', 'Steps'))),
  });
}

const recordCard = (test) => card(L('سجل الاختبار', 'Test record'), h('div', { class: 'stack' },
  facts([
    [L('أجراه', 'Run by'), h('bdi', {}, test.created_by)],
    [L('التاريخ', 'Date'), dateTime(test.created_at)],
    [L('مصدر الضمانات', 'Collateral from'), test.summary.from_records ? L('السجلات الموجودة في CCR', 'The records in CCR') : L('ملف مرفوع', 'An uploaded file')],
    [L('نوع البيانات', 'Data'), test.is_synthetic ? L('تجريبية', 'Demo') : L('حقيقية', 'Real')],
    [L('إصدار طريقة الحساب', 'Method version'), h('bdi', { class: 'code' }, test.method_version)],
    [L('سلامة السجل', 'Record integrity'), test.is_unchanged ? badge(L('مطابق للأصل', 'Unchanged'), 'success') : badge(L('غير مطابق', 'Changed'), 'danger')],
    [L('بصمة المدخلات', 'Input fingerprint'), h('bdi', { class: 'code fingerprint' }, test.input_sha256)],
    [L('بصمة النتيجة', 'Result fingerprint'), h('bdi', { class: 'code fingerprint' }, test.result_sha256)],
  ]),
  h('p', { class: 'field__hint' }, L(
    'حُسب كل رقم بطريقتين مستقلتين وتطابقتا. يطبّق ميزان نسب البنك على سجلات البنك. ليس توقعًا ولا تقييمًا عقاريًا، ولا يحسب احتمال التعثر أو رأس المال.',
    'Every number was calculated in two independent ways that agreed. Mizan applies the bank’s rates to the bank’s records. It is not a forecast or a valuation, and it does not calculate probability of default or capital.',
  ))));
