// CCR — Portfolio climate screening and the screening age policy.

import { screeningApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  badge, busyButton, button, card, emptyState, loadInto, notice, notify, page,
  pageHeader, pager, region, table,
} from '../ui/components.js';
import { FormError, confirmDialog, formDialog } from '../ui/dialog.js';
import {
  L, dateTime, errorMessage, itemStatusLabel, num, runReasonLabel, runStatusLabel,
} from '../ui/text.js';
import { continueRun, onRunner, runnerState } from '../services/screening-runner.js';

const LIMIT = 50;
const ITEM_STATUSES = ['failed', 'skipped', 'pending', 'processing', 'succeeded'];
const ITEM_BADGES = { succeeded: 'success', failed: 'danger', skipped: 'warning' };

const done = (run) => run.counts.succeeded + run.counts.failed + run.counts.skipped;

function progress(run) {
  const finished = done(run);
  return h('div', {},
    h('progress', { class: 'meter', max: run.total_count, value: finished, 'aria-label': L('تقدم الفحص', 'Screening progress') }),
    h('p', { class: 'meter-text' }, L(`${num(finished)} من ${num(run.total_count)} ضمانًا`, `${num(finished)} of ${num(run.total_count)} collateral records`)),
    h('p', { class: 'dist__summary' }, ['succeeded', 'failed', 'skipped', 'pending']
      .map((status) => `${itemStatusLabel(status)}: ${num(run.counts[status])}`).join(L('، ', ', '))));
}

function runnerMessage({ state, error }) {
  if (state === 'running') return notice(L('الفحص جارٍ. أبقِ هذه الصفحة مفتوحة، ويمكنك التنقل داخل المنصة.', 'Screening is in progress. Keep this browser tab open. You can move around the platform.'));
  if (state === 'waiting') return notice(L('مصدر البيانات المناخية لا يستجيب. ستُعاد المحاولة خلال 30 ثانية.', 'The climate data source is not responding. The next attempt is in 30 seconds.'), 'warning');
  if (state === 'stopped') {
    return notice(error
      ? L(`توقف الفحص: ${errorMessage(error)} النتائج المكتملة محفوظة.`, `Screening stopped: ${errorMessage(error)} Finished results are saved.`)
      : L('توقف الفحص لأن مصدر البيانات لا يستجيب. النتائج المكتملة محفوظة، ويمكنك المتابعة لاحقًا.', 'Screening stopped because the data source is not responding. Finished results are saved, and you can continue later.'), 'warning');
  }
  return null;
}

export function screeningPage(ctx) {
  const latest = region();
  const items = region();
  const policy = region();
  const live = h('div', { class: 'stack', role: 'status' });
  const filters = { status: 'failed', offset: 0 };
  let run = null;
  let previous = [];
  let refreshItems = () => {};

  const start = async (scope) => {
    const started = await screeningApi.start(ctx.orgId, scope);
    continueRun(ctx.orgId, started.id);
    await refresh();
  };

  const startButtons = () => [
    busyButton(L('فحص ما يحتاج فقط', 'Screen what needs it'), () => start('needing'), { variant: 'primary' }),
    button(L('إعادة فحص الكل', 'Screen everything again'), () => confirmDialog({
      title: L('إعادة فحص كل الضمانات؟', 'Screen all collateral again?'),
      message: L('سيُفحص كل ضمان نشط من جديد. تبقى النتائج السابقة في السجل.', 'Every active collateral is screened again. Earlier results stay in the history.'),
      confirmLabel: L('إعادة فحص الكل', 'Screen everything again'),
      onConfirm: () => start('all'),
    })),
  ];

  function drawLive() {
    const runner = runnerState();
    const mine = runner.runId === run?.id;
    const shown = (mine && runner.run) || run;
    if (!shown) return;
    const driving = mine && ['running', 'waiting'].includes(runner.state);
    const active = shown.status === 'active';

    live.replaceChildren(...[
      progress(shown),
      shown.stated_emirate_count ? notice([
        L(`${num(shown.stated_emirate_count)} منها إحداثياتها خارج دولة الإمارات، ففُحصت حسب الإمارة المكتوبة في السجل. `, `${num(shown.stated_emirate_count)} of them have coordinates outside the UAE, so they were screened by the emirate written in the record. `),
        h('a', { href: '#/exposure/location' }, L('مراجعة هذه المواقع', 'Review these locations')),
      ], 'warning') : null,
      mine ? runnerMessage(runner) : null,
      active && !driving && !(mine && runner.state === 'stopped')
        ? notice(L('هذا الفحص غير مكتمل. تابعه لإنهاء بقية الضمانات.', 'This screening is not finished. Continue it to screen the remaining collateral.'), 'warning') : null,
      ctx.can.edit ? h('div', { class: 'toolbar' },
        active && !driving ? button(L('متابعة الفحص', 'Continue screening'), () => { continueRun(ctx.orgId, shown.id); }, { variant: 'primary' }) : null,
        active ? button(L('إلغاء الفحص', 'Cancel screening'), () => confirmDialog({
          title: L('إلغاء الفحص؟', 'Cancel this screening?'),
          message: L('تبقى النتائج المكتملة محفوظة، ولن تُفحص بقية الضمانات.', 'Finished results are kept. The remaining collateral is not screened.'),
          confirmLabel: L('إلغاء الفحص', 'Cancel screening'), danger: true,
          onConfirm: async () => { await screeningApi.cancel(ctx.orgId, shown.id); await refresh(); },
        })) : null,
        ...(active ? [] : startButtons()),
        shown.status === 'completed' && shown.counts.failed > 0
          ? busyButton(L('إعادة محاولة ما فشل', 'Retry failed'), async () => {
            await screeningApi.retry(ctx.orgId, shown.id);
            continueRun(ctx.orgId, shown.id);
            await refresh();
          }) : null) : null,
    ].filter(Boolean));
  }

  const drawItems = ({ items: rows, total }) => (rows.length ? [
    table([
      { label: L('الضمان', 'Collateral'), cell: (row) => h('a', { class: 'code', href: `#/collaterals/${row.collateral_id}` }, row.external_ref) },
      { label: L('الحالة', 'Status'), cell: (row) => badge(itemStatusLabel(row.status), ITEM_BADGES[row.status]) },
      { label: L('السبب', 'Reason'), cell: (row) => (row.status === 'succeeded' && !row.reason_code ? L('لا توجد ملاحظات', 'No remarks') : runReasonLabel(row.reason_code)) },
      { label: L('المحاولات', 'Attempts'), num: true, cell: (row) => num(row.attempts) },
      { label: L('وقت الانتهاء', 'Finished'), cell: (row) => dateTime(row.finished_at) },
    ], rows, L('نتائج كل ضمان', 'Result per collateral')),
    pager({ offset: filters.offset, limit: LIMIT, total, onChange: (offset) => { filters.offset = offset; refreshItems(); } }),
  ] : emptyState(L('لا توجد سجلات بهذه الحالة', 'No collateral with this status'), null));

  const statusSelect = h('select', {
    class: 'input toolbar__select', 'aria-label': L('تصفية حسب الحالة', 'Filter by status'),
    onChange: () => { filters.status = statusSelect.value; filters.offset = 0; refreshItems(); },
  }, ...ITEM_STATUSES.map((status) => h('option', { value: status }, itemStatusLabel(status))));

  const refresh = loadInto(latest, () => screeningApi.runs(ctx.orgId), (runs) => {
    [run, ...previous] = runs;
    if (!run) {
      return emptyState(
        L('لم تُفحص المحفظة بعد', 'The portfolio has not been screened yet'),
        L('يبحث الفحص عن كل ضمان نشط بلا نتيجة كاملة وحديثة، ويسجل سبب أي ضمان لم يُفحص.', 'Screening covers every active collateral without a complete, current result, and records the reason for any it could not screen.'),
        ctx.can.edit ? h('div', { class: 'toolbar' }, ...startButtons()) : null,
      );
    }
    drawLive();
    refreshItems = loadInto(items, () => screeningApi.items(ctx.orgId, run.id, { ...filters, limit: LIMIT }), drawItems);
    return h('div', { class: 'stack' },
      h('p', { class: 'dist__summary' }, `${L('بدأ', 'Started')} ${dateTime(run.created_at)}`),
      live,
      h('div', { class: 'toolbar filters' }, h('h3', {}, L('نتيجة كل ضمان', 'Result per collateral')), statusSelect),
      items,
      previous.length ? h('details', { class: 'disclosure' },
        h('summary', {}, L('الفحوصات السابقة', 'Earlier screenings')),
        table([
          { label: L('بدأ', 'Started'), cell: (row) => dateTime(row.created_at) },
          { label: L('الحالة', 'Status'), cell: (row) => runStatusLabel(row.status) },
          { label: L('العدد', 'Total'), num: true, cell: (row) => num(row.total_count) },
          { label: itemStatusLabel('succeeded'), num: true, cell: (row) => num(row.counts.succeeded) },
          { label: itemStatusLabel('failed'), num: true, cell: (row) => num(row.counts.failed) },
          { label: itemStatusLabel('skipped'), num: true, cell: (row) => num(row.counts.skipped) },
        ], previous, L('الفحوصات السابقة', 'Earlier screenings'))) : null);
  });

  let lastState = runnerState().state;
  ctx.onLeave(onRunner((runner) => {
    drawLive();
    if (runner.state !== lastState && ['finished', 'stopped'].includes(runner.state)) refresh();
    lastState = runner.state;
  }));

  const refreshPolicy = loadInto(policy, () => screeningApi.policy(ctx.orgId), ({ max_age_days: days }) => h('div', { class: 'stack' },
    h('p', {}, days === null
      ? L('لا يوجد حد زمني. لا تُعد الفحوصات قديمة بمرور الوقت.', 'No age limit. Screenings never expire with time.')
      : L(`يُعد الفحص قديمًا بعد ${num(days)} يومًا، ثم يحتاج الضمان إلى فحص جديد.`, `A screening expires after ${num(days)} days. The collateral then needs a new one.`)),
    ctx.can.admin ? h('div', { class: 'toolbar' }, button(L('تغيير السياسة', 'Change policy'), () => formDialog({
      title: L('مدة صلاحية الفحص', 'Screening age limit'),
      submitLabel: L('حفظ السياسة', 'Save policy'),
      fields: [{ name: 'days', label: L('عدد الأيام', 'Days'), type: 'number', min: '1', max: '3650', step: '1', value: days, hint: L('اتركه فارغًا لإزالة الحد.', 'Leave empty for no limit.') }],
      onSubmit: async ({ days: value }) => {
        const next = value === null ? null : Number(value);
        if (next !== null && !Number.isInteger(next)) throw new FormError(L('أدخل عددًا صحيحًا.', 'Enter a whole number.'));
        await screeningApi.setPolicy(ctx.orgId, next);
        notify(L('تم حفظ السياسة.', 'Policy saved.'), 'success');
        refreshPolicy();
      },
    }))) : null));

  return page(
    pageHeader(L('الفحص المناخي للمحفظة', 'Portfolio climate screening'), L('فحص الفيضانات والمخاطر الساحلية والحرارة الشديدة لكل الضمانات، مع سبب واضح لكل ضمان لم يُفحص.', 'Screen all collateral for flooding, coastal hazards and extreme heat, with a clear reason for any that could not be screened.')),
    card(L('آخر فحص', 'Latest screening'), latest),
    card(L('مدة صلاحية الفحص', 'Screening age limit'), policy),
  );
}
