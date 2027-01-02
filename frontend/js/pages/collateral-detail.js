// CCR — One collateral: location, climate screening, loans and valuations.

import { collateralApi, exposureApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { getLanguage } from '../i18n/index.js';
import { mountCollateralMap } from '../maps/satellite-map.js';
import {
  badge, busyButton, button, card, code, emptyState, facts, hazardColumns,
  hazardList, loadInto, notice, notify, page, pageHeader, region,
  syntheticBadge, table,
} from '../ui/components.js';
import { confirmDialog, formDialog, openDialog } from '../ui/dialog.js';
import {
  L, countryName, dateTime, day, errorMessage, hazardLabel, levelLabel, linkageLabel,
  loanStatusLabel, money, num, place, placeName, propertyLabel, text,
} from '../ui/text.js';
import { guidanceCard } from '../ui/guidance.js';
import { renderAnalysis } from '../ui/analysis.js';
import { openCollateralForm } from './collateral-form.js';

const HISTORY_SIZE = 5;

// The server took the area from the record, not from the coordinates.
const statedArea = (hazards) => hazards.find((item) => item.administrative_level === 'stated_admin1')?.administrative_area;

function screeningNotices(report) {
  const notices = [];
  if (!report.location_available) {
    notices.push(notice(L('أضف الإحداثيات لتتمكن من فحص هذا الضمان مناخيًا.', 'Add coordinates to screen this collateral for climate hazards.'), 'warning'));
  } else if (report.location_changed_since_screening) {
    notices.push(notice(L('تغيّر الموقع بعد آخر فحص. النتائج أدناه تخص الموقع السابق.', 'The location changed after the last screening. The results below are for the previous location.'), 'warning'));
  } else if (report.screening_freshness === 'stale') {
    notices.push(notice(L(`عمر الفحص ${num(report.screening_age_days)} يومًا، وتجاوز سياسة مؤسستك.`, `This screening is ${num(report.screening_age_days)} days old, which is past your institution’s policy.`), 'warning'));
  }
  if (report.location_review === 'outside_coverage') {
    const area = placeName(statedArea(report.hazards));
    notices.push(notice(L(`الإحداثيات المسجلة خارج دولة الإمارات، لذلك اعتمد هذا الفحص على الإمارة المكتوبة في السجل: ${area}. صحّح الإحداثيات ثم أعد الفحص.`, `The recorded coordinates are outside the UAE, so this screening uses the emirate written in the record: ${area}. Correct the coordinates, then screen again.`), 'warning'));
  } else if (report.location_review === 'emirate_mismatch') {
    const area = placeName(report.hazards[0].administrative_area);
    notices.push(notice(L(`الإحداثيات تقع في ${area}، والإمارة المكتوبة في السجل هي ${placeName(report.region)}. اعتمد هذا الفحص على الإحداثيات. راجع أيهما الصحيح.`, `The coordinates are in ${area}, but the record says ${placeName(report.region)}. This screening uses the coordinates. Check which one is right.`), 'warning'));
  }
  if (report.has_climate_screening && report.missing_hazards.length) {
    const names = report.missing_hazards.map(hazardLabel).join(L('، ', ', '));
    notices.push(notice(L(`الفحص غير مكتمل. لا توجد نتيجة لـ: ${names}.`, `This screening is incomplete. No result for: ${names}.`), 'warning'));
  }
  return notices;
}

/** The coastal map gives a depth in metres, or one of two fixed texts. */
function coastalText(category) {
  const depth = /^([\d.]+) m deep$/.exec(category || '');
  if (depth) return L(`مياه بعمق ${num(Number(depth[1]))} متر`, `Water ${num(Number(depth[1]))} m deep`);
  return category === 'Dry' ? L('لا تصل المياه إلى هذه النقطة', 'Water does not reach this point')
    : L('قريب من المياه أو أرض منخفضة', 'Near water, or low land');
}

/** What a level covers, and how old its data is. */
function hazardBasis(item) {
  let words = item.source;
  if (item.source === 'deltares') {
    words = L(
      `${coastalText(item.raw_category)}، في عاصفة متوقعة مرة كل 250 سنة بمستوى البحر في 2050. لنحو 90 مترًا حول الإحداثيات، من خرائط Deltares لعام 2021. لا تشمل الحواجز البحرية ولا الأمواج ولا الأمطار.`,
      `${coastalText(item.raw_category)}, in a storm expected once in 250 years at the sea level of 2050. For about 90 m around the coordinates, from the Deltares maps of 2021. Sea walls, waves and rain are not included.`,
    );
  } else if (item.source === 'thinkhazard') {
    words = L(
      `لإمارة ${placeName(item.administrative_area)} كلها، وليس لهذا العقار. بيانات ThinkHazard! المنشورة في 2020.`,
      `For the whole emirate of ${placeName(item.administrative_area)}, not for this property. ThinkHazard! data published in 2020.`,
    );
  }
  return h('p', { class: 'field__hint' }, words);
}

export function collateralDetailPage(ctx) {
  const [collateralId] = ctx.params;
  const container = region();
  const history = region();
  const valuations = region();
  // Shown once the record itself has loaded.
  const records = h('div', { class: 'stack', hidden: true });
  let unmountMap = null;
  let refreshHistory = null;
  let refreshValuations = null;

  const load = async () => {
    const item = await collateralApi.get(ctx.orgId, collateralId);
    const report = item.is_archived ? null : await exposureApi.one(ctx.orgId, collateralId);
    return { item, report };
  };

  async function screen(refresh) {
    await collateralApi.screen(ctx.orgId, collateralId);
    notify(L('اكتمل الفحص المناخي وحُفظت النتائج.', 'Climate screening finished and the results were saved.'), 'success');
    await refresh();
  }

  function analyze(screeningId) {
    const body = region();
    openDialog({
      title: L('تحليل Climate Guard AI 1.0', 'Climate Guard AI 1.0 analysis'),
      content: body, wide: true,
    });
    loadInto(body, () => collateralApi.analyze(ctx.orgId, collateralId, screeningId, getLanguage()), (result) => [
      renderAnalysis(result.analysis),
      notice(L('نص مُنشأ آليًا يشرح نتائج الفحص المحفوظة فقط. راجعه قبل استخدامه، وهو لا يغيّر أي تصنيف.', 'Generated text that explains the saved screening only. Review it before use. It does not change any classification.')),
      h('p', { class: 'field__hint' }, `${L('النموذج', 'Model')}: `, code(result.model)),
    ]);
  }

  function drawHistory({ items, total, pages, page: current }) {
    if (!items.length) return emptyState(L('لا توجد فحوصات محفوظة', 'No saved screenings'), L('عدم وجود نتيجة لا يعني انخفاض المخاطر.', 'No result does not mean low risk.'));
    return [
      table([
        { label: L('تاريخ الفحص', 'Screened'), cell: (item) => dateTime(item.screened_at) },
        { label: L('الموقع', 'Location'), cell: (item) => {
          const area = statedArea(item.results);
          return h('div', {}, code(`${item.latitude}, ${item.longitude}`),
            area ? h('div', { class: 'field__hint' }, L(`حسب الإمارة المكتوبة: ${placeName(area)}`, `By the written emirate: ${placeName(area)}`)) : null);
        } },
        ...hazardColumns((item) => item.results),
        {
          label: L('المرجع', 'Reference'),
          cell: (item) => {
            const links = item.results.filter((result) => /^https:\/\//.test(result.reference_url || ''));
            return links.length ? h('ul', { class: 'hazards' }, ...links.map((result) =>
              h('li', {}, h('a', { href: result.reference_url, target: '_blank', rel: 'noopener noreferrer' }, hazardLabel(result.hazard))))) : '—';
          },
        },
        ...(ctx.can.edit ? [{
          label: L('تحليل', 'Analysis'), actions: true,
          cell: (item) => button(L('شرح بالذكاء الاصطناعي', 'Explain with AI'), () => analyze(item.screening_id)),
        }] : []),
      ], items, L('سجل الفحص', 'Screening history'), { wide: true }),
      pages > 1 ? h('nav', { class: 'pager' },
        button(L('السابق', 'Previous'), () => { historyPage -= 1; refreshHistory(); }, { disabled: current <= 1 }),
        h('span', {}, `${num(current)} / ${num(pages)} (${num(total)})`),
        button(L('التالي', 'Next'), () => { historyPage += 1; refreshHistory(); }, { disabled: current >= pages })) : null,
    ];
  }
  let historyPage = 1;

  function addValuation() {
    formDialog({
      title: L('إضافة تقييم', 'Add valuation'),
      submitLabel: L('إضافة تقييم', 'Add valuation'),
      fields: [
        { name: 'value_amount', label: L('القيمة', 'Value'), type: 'number', min: '0', step: '0.01', required: true },
        { name: 'currency', label: L('العملة', 'Currency'), value: 'AED', pattern: '[A-Za-z]{3}', maxlength: 3, required: true, ltr: true },
        { name: 'valuation_date', label: L('تاريخ التقييم', 'Valuation date'), type: 'date', required: true },
        { name: 'source', label: L('المُقيِّم أو المصدر', 'Valuer or source'), maxlength: 100 },
        { name: 'is_synthetic', type: 'checkbox', label: L('سجل اصطناعي للعرض التجريبي', 'Synthetic record for demonstration'), value: true, disabled: ctx.can.platform },
      ],
      onSubmit: async (values) => {
        await collateralApi.addValuation(ctx.orgId, collateralId, { ...values, currency: values.currency.toUpperCase() });
        notify(L('تمت إضافة التقييم.', 'Valuation added.'), 'success');
        refresh();
      },
    });
  }

  const refresh = loadInto(container, load, ({ item, report }, reload) => {
    unmountMap?.();
    unmountMap = null;
    historyPage = 1;
    if (records.hidden) startRecords();
    else {
      refreshHistory();
      refreshValuations();
    }
    records.hidden = false;

    const canEdit = ctx.can.edit && !item.is_archived;
    const map = h('div', { class: 'ccr-map-container ccr-map-container--small' });
    if (item.latitude !== null) {
      queueMicrotask(() => {
        if (map.isConnected) unmountMap = mountCollateralMap(map, [report || { ...item, external_reference: item.external_ref, hazards: [] }], getLanguage());
      });
    }

    return [
      pageHeader(item.external_ref, [propertyLabel(item.property_type), place(item)].filter(Boolean).join(L('، ', ', ')), [
        canEdit ? button(L('تعديل', 'Edit'), () => openCollateralForm({ ctx, item, onSaved: reload })) : null,
        ctx.can.archive && !item.is_archived ? button(L('أرشفة', 'Archive'), () => confirmDialog({
          title: L('أرشفة الضمان؟', 'Archive this collateral?'),
          message: L('سيختفي من التقارير والفحص، ويبقى سجله وتاريخه محفوظين. يمكن للمدير استعادته.', 'It leaves reports and screening. Its record and history are kept, and an administrator can restore it.'),
          confirmLabel: L('أرشفة', 'Archive'), danger: true,
          onConfirm: async () => {
            await collateralApi.archive(ctx.orgId, collateralId);
            notify(L('تمت أرشفة الضمان.', 'Collateral archived.'), 'success');
            reload();
          },
        })) : null,
        ctx.can.archive && item.is_archived ? busyButton(L('استعادة', 'Restore'), async () => {
          await collateralApi.restore(ctx.orgId, collateralId);
          notify(L('تمت استعادة الضمان.', 'Collateral restored.'), 'success');
          reload();
        }, { variant: 'primary' }) : null,
        !item.is_archived && ctx.can.edit ? busyButton(L('تشغيل الفحص المناخي', 'Run climate screening'), () => screen(reload), {
          variant: 'primary', disabled: item.latitude === null,
        }) : null,
      ], [L('كل الضمانات', 'All collateral'), '#/collaterals']),

      item.is_archived ? notice(L('هذا الضمان مؤرشف ولا يدخل في التقارير.', 'This collateral is archived and excluded from reports.'), 'warning') : null,
      item.is_archived ? null : guidanceCard(ctx, 'collaterals', item.id),

      h('div', { class: 'grid-2' },
        report ? card(L('آخر فحص مناخي', 'Latest climate screening'), h('div', { class: 'stack' },
          ...screeningNotices(report),
          hazardList(report.hazards, hazardBasis),
          facts([[L('تاريخ الفحص', 'Screened'), report.last_screened_at ? dateTime(report.last_screened_at) : L('لم يُفحص', 'Not screened')]]),
          h('p', { class: 'card__def' }, L('هذا فرز أولي، وليس تقييمًا هندسيًا للعقار.', 'This is a first screening. It is not an engineering assessment of the property.')),
        )) : null,
        card(L('الموقع', 'Location'), item.latitude === null
          ? emptyState(L('لا توجد إحداثيات', 'No coordinates'), canEdit ? L('عدّل الضمان لإضافتها.', 'Edit the collateral to add them.') : null)
          : h('div', { class: 'stack' }, map, facts([[L('الإحداثيات', 'Coordinates'), code(`${item.latitude}, ${item.longitude}`)]]))),
        card(L('بيانات السجل', 'Record'), facts([
          [L('مرجع المالك', 'Owner reference'), text(item.owner_reference)],
          [L('الدولة', 'Country'), countryName(item.country_code)],
          [L('منطقة فيضان البحر', 'Storm surge zone'), item.storm_surge_zone ? num(item.storm_surge_zone) : L('غير مسجلة', 'Not recorded')],
          [L('منطقة فيضان الأمطار', 'Rainfall flood zone'), item.rainfall_flood_zone ? num(item.rainfall_flood_zone) : L('غير مسجلة', 'Not recorded')],
          [L('نوع البيانات', 'Data type'), syntheticBadge(item.is_synthetic) || L('سجل فعلي', 'Real record')],
          [L('آخر تعديل', 'Last changed'), dateTime(item.updated_at)],
          [L('الوصف', 'Description'), text(item.description)],
        ])),
        report ? card(L('القروض والتغطية', 'Loans and coverage'), h('div', { class: 'stack' },
          report.loan_allocations.length
            ? table([
              { label: L('القرض', 'Loan'), cell: (row) => h('a', { class: 'code', href: `#/loans/${row.loan_id}` }, row.loan_reference) },
              { label: L('الحالة', 'Status'), cell: (row) => loanStatusLabel(row.loan_status) },
              { label: L('التعرّض المخصص', 'Allocated exposure'), num: true, cell: (row) => money(row.allocated_exposure_amount, row.currency) },
            ], report.loan_allocations, L('القروض المرتبطة', 'Linked loans'))
            : emptyState(L('لا يوجد قرض مرتبط', 'No linked loan'), ctx.can.edit ? L('اربط الضمان من صفحة القرض.', 'Link this collateral from the loan’s page.') : null),
          facts([
            [L('آخر تقييم', 'Latest valuation'), report.credit_linkage.valuation_amount === null ? '—' : money(report.credit_linkage.valuation_amount, report.credit_linkage.valuation_currency)],
            [L('التعرّض إلى القيمة', 'Exposure to value'), report.credit_linkage.status === 'comparable' ? `${num(report.credit_linkage.exposure_to_value_pct)}%` : linkageLabel(report.credit_linkage.status)],
          ]),
        )) : null,
      ),
    ].filter(Boolean);
  });

  function startRecords() {
    refreshHistory = loadInto(history, () => collateralApi.screeningHistory(ctx.orgId, collateralId, { page: historyPage, pageSize: HISTORY_SIZE }), drawHistory);
    refreshValuations = loadInto(valuations, () => collateralApi.valuations(ctx.orgId, collateralId), (items) => (items.length
      ? table([
        { label: L('التاريخ', 'Date'), cell: (item) => day(item.valuation_date) },
        { label: L('القيمة', 'Value'), num: true, cell: (item) => money(item.value_amount, item.currency) },
        { label: L('المصدر', 'Source'), cell: (item) => text(item.source) },
        { label: L('نوع البيانات', 'Data type'), cell: (item) => syntheticBadge(item.is_synthetic) || L('سجل فعلي', 'Real record') },
      ], items, L('التقييمات', 'Valuations'))
      : emptyState(L('لا توجد تقييمات', 'No valuations'), null)));
  }

  records.append(
    card(L('سجل الفحص', 'Screening history'), history),
    card(L('التقييمات', 'Valuations'), valuations, {
      actions: ctx.can.edit ? [button(L('إضافة تقييم', 'Add valuation'), addValuation)] : [],
    }),
  );
  const root = page(container, records);
  ctx.onLeave(() => unmountMap?.());
  return root;
}
