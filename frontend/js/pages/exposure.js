// CCR — Climate exposure: concentration, per-collateral detail and export.

import { exposureApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  badge, busyButton, card, debounce, emptyState, hazardColumns, levelBar, levelLegend,
  loadInto, notice, page, pageHeader, pager, region, saveFile, table,
} from '../ui/components.js';
import {
  HAZARDS, L, dateTime, hazardLabel, linkageLabel, money, num, place, placeName, placeQuery, propertyLabel, text,
} from '../ui/text.js';
import { t } from '../i18n/index.js';

const LIMIT = 50;

const amounts = (byCurrency) => {
  const entries = Object.entries(byCurrency);
  return entries.length
    ? h('div', {}, ...entries.map(([currency, amount]) => h('div', {}, money(amount, currency))))
    : '—';
};

export const groupName = (group, groupBy) => {
  if (group.name === null) return L('غير مسجل', 'Not recorded');
  return groupBy === 'property_type' ? propertyLabel(group.name) : placeName(group.name);
};

const screeningBadge = (item) => {
  if (!item.has_climate_screening) return badge(L('لم يُفحص', 'Not screened'), 'warning');
  if (item.location_changed_since_screening) return badge(L('تغيّر الموقع', 'Location changed'), 'warning');
  if (item.needs_climate_screening) return badge(L('فحص قديم', 'Expired'), 'warning');
  if (item.missing_hazards.length) return badge(L('غير مكتمل', 'Incomplete'), 'warning');
  if (item.location_review) return badge(L('راجع الموقع', 'Check location'), 'warning');
  return badge(L('مكتمل', 'Complete'), 'success');
};

const yearAgo = () => new Date(Date.now() + (4 - 365 * 24) * 3_600_000).toISOString().slice(0, 10);

const FILTERS = {
  all: () => true,
  elevated: (item) => item.has_elevated_climate_hazard,
  attention: (item) => item.needs_climate_screening || item.missing_hazards.length > 0,
  location: (item) => Boolean(item.location_review),
  'above-value': (item) => Number(item.credit_linkage.exposure_to_value_pct) > 100,
  'no-location': (item) => !item.location_available,
  // The same rule as in the daily brief: a loan depends on the value.
  valuation: (item) => item.loan_allocations.length > 0
    && (!item.credit_linkage.valuation_date || item.credit_linkage.valuation_date < yearAgo()),
  linked: (item) => item.loan_allocations.length > 0,
};

export function exposurePage(ctx) {
  const concentration = region();
  const detail = region();
  const rows = region();
  // Other pages link to one view, for example #/exposure/location. It comes first.
  const linked = Object.hasOwn(FILTERS, ctx.params[0] || '');
  const filters = { q: '', view: linked ? ctx.params[0] : 'all', offset: 0 };
  let report = null;

  const groupBy = h('select', { class: 'input toolbar__select', 'aria-label': L('التجميع حسب', 'Group by'), onChange: () => refreshGroups() },
    h('option', { value: 'region' }, L('حسب المنطقة', 'By region')),
    h('option', { value: 'city' }, L('حسب المدينة', 'By city')),
    h('option', { value: 'property_type' }, L('حسب نوع العقار', 'By property type')));

  const refreshGroups = loadInto(concentration, () => exposureApi.concentration(ctx.orgId, groupBy.value), (data) => {
    if (!data.groups.length) return emptyState(L('لا توجد ضمانات نشطة', 'No active collateral'), null);
    const currencies = new Set(data.groups.flatMap((group) => Object.keys(group.allocated_exposure_by_currency)));
    const share = (group) => Object.entries(group.exposure_share_pct_by_currency)
      .map(([currency, value]) => h('div', { class: 'share' },
        h('span', { class: 'share__bar', 'aria-hidden': 'true' }, h('span', { style: { width: `${Number(value)}%` } })),
        h('span', { class: 'code' }, `${currencies.size > 1 ? `${currency} ` : ''}${num(value)}%`)));
    return h('div', { class: 'stack' },
      table([
        { label: { region: L('المنطقة', 'Region'), city: L('المدينة', 'City'), property_type: L('نوع العقار', 'Property type') }[data.group_by], cell: (group) => groupName(group, data.group_by) },
        { label: L('الضمانات', 'Collateral'), num: true, cell: (group) => num(group.collateral_count) },
        { label: L('خطر مرتفع', 'Elevated hazard'), num: true, cell: (group) => num(group.elevated_collateral_count) },
        { label: L('التعرّض المخصص', 'Allocated exposure'), num: true, cell: (group) => amounts(group.allocated_exposure_by_currency) },
        { label: L('منه بخطر مرتفع', 'Of which elevated'), num: true, cell: (group) => amounts(group.elevated_exposure_by_currency) },
        { label: L('الحصة من التعرّض', 'Share of exposure'), cell: (group) => { const bars = share(group); return bars.length ? h('div', {}, ...bars) : '—'; } },
      ], data.groups, L('تركز التعرّض', 'Exposure concentration')),
      h('h3', {}, L('مستويات الأخطار في كل مجموعة', 'Hazard levels in each group')),
      levelLegend(),
      h('div', { class: 'grid-3' }, ...HAZARDS.map((hazard) => h('div', { class: 'dist' },
        h('h4', {}, hazardLabel(hazard)),
        ...data.groups.slice(0, 8).map((group) => levelBar(group.hazard_levels[hazard] || {}, groupName(group, data.group_by)))))),
      data.groups.length > 8 ? h('p', { class: 'field__hint' }, L('تعرض الأشرطة أكبر 8 مجموعات. يشمل الجدول الجميع.', 'The bars show the 8 largest groups. The table lists all of them.')) : null);
  });

  function drawRows() {
    const query = placeQuery(filters.q).toLowerCase();
    const found = report.items.filter((item) => FILTERS[filters.view](item)
      && (!query || [item.external_reference, item.region, item.city].some((value) => String(value ?? '').toLowerCase().includes(query))));
    if (!found.length) {
      rows.replaceChildren(emptyState(L('لا توجد ضمانات مطابقة', 'No matching collateral'), L('غيّر البحث أو العرض.', 'Change the search or view.')));
      return;
    }
    rows.replaceChildren(...[
      table([
        { label: L('الضمان', 'Collateral'), cell: (item) => h('a', { class: 'code', href: `#/collaterals/${item.collateral_id}` }, item.external_reference) },
        { label: L('الموقع', 'Location'), cell: (item) => text(place(item)) },
        ...hazardColumns((item) => item.hazards),
        { label: L('الفحص', 'Screening'), cell: (item) => h('div', {}, screeningBadge(item), item.last_screened_at ? h('div', { class: 'field__hint' }, dateTime(item.last_screened_at)) : null) },
        { label: L('التعرّض المخصص', 'Allocated exposure'), num: true, cell: (item) => amounts(item.allocated_exposure_by_currency) },
        {
          label: L('التعرّض إلى القيمة', 'Exposure to value'), num: true,
          cell: (item) => {
            const { status, exposure_to_value_pct: ratio } = item.credit_linkage;
            // The exposure column already shows that nothing is allocated.
            if (status === 'no_allocated_exposure') return '—';
            return status === 'comparable' ? `${num(ratio)}%` : linkageLabel(status);
          },
        },
      ], found.slice(filters.offset, filters.offset + LIMIT), L('التعرّض حسب الضمان', 'Exposure by collateral'), { wide: true }),
      pager({ offset: filters.offset, limit: LIMIT, total: found.length, onChange: (offset) => { filters.offset = offset; drawRows(); } }),
    ].filter(Boolean));
  }

  const search = h('input', {
    type: 'search', class: 'input toolbar__search', placeholder: L('المرجع أو المدينة أو المنطقة', 'Reference, city or region'),
    'aria-label': L('بحث في التعرّض', 'Search exposure'),
    onInput: debounce(() => { filters.q = search.value.trim(); filters.offset = 0; if (report) drawRows(); }, 150),
  });
  const view = h('select', {
    class: 'input toolbar__select', 'aria-label': L('عرض', 'View'),
    onChange: () => { filters.view = view.value; filters.offset = 0; if (report) drawRows(); },
  },
    h('option', { value: 'all' }, L('كل الضمانات', 'All collateral')),
    h('option', { value: 'elevated' }, L('خطر مرتفع', 'Elevated hazard')),
    h('option', { value: 'attention' }, L('يحتاج إلى فحص', 'Needs screening')),
    h('option', { value: 'location' }, L('موقعه يحتاج إلى مراجعة', 'Location needs a review')),
    h('option', { value: 'no-location' }, L('بلا إحداثيات', 'No coordinates')),
    h('option', { value: 'valuation' }, L('يحتاج إلى تقييم حديث', 'Needs a current valuation')),
    h('option', { value: 'above-value' }, L('القرض أكبر من القيمة', 'Loan above the value')),
    h('option', { value: 'linked' }, L('مرتبط بقروض', 'Linked to loans')));
  view.value = filters.view;

  loadInto(detail, () => exposureApi.report(ctx.orgId), (data) => {
    report = data;
    if (!data.items.length) return emptyState(L('لا توجد ضمانات نشطة', 'No active collateral'), null);
    drawRows();
    return [h('div', { class: 'toolbar filters no-print' }, search, view), rows];
  });

  const download = (format) => async () => saveFile(await exposureApi.download(ctx.orgId, format));

  const cards = [
    card(L('تركز التعرّض', 'Concentration'), concentration, { actions: [groupBy], note: L('تُحسب الحصص داخل كل عملة على حدة. لا تُجمع العملات المختلفة.', 'Shares are calculated within each currency. Different currencies are never added together.') }),
    card(L('التعرّض حسب الضمان', 'Exposure by collateral'), detail),
  ];

  return page(
    pageHeader(L('التعرّض المناخي', 'Climate exposure'), L('أين يتركز تعرّض القروض، وما مستوى الأخطار المناخية فيه.', 'Where loan exposure is concentrated, and which climate hazards it faces.'), [
      busyButton(L('تنزيل CSV', 'Download CSV'), download('csv')),
      busyButton(L('تنزيل Excel', 'Download Excel'), download('xlsx'), { variant: 'primary' }),
    ]),
    notice(t('overview.notice.text')),
    ...(linked ? cards.reverse() : cards),
  );
}
