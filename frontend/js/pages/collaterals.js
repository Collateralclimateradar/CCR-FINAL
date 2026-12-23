// CCR — Collateral register.

import { collateralApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { navigate } from '../core/router.js';
import {
  badge, button, card, debounce, emptyState, linkButton, loadInto, page,
  pageHeader, pager, region, syntheticBadge, table,
} from '../ui/components.js';
import { L, place, placeQuery, propertyLabel, text } from '../ui/text.js';
import { openCollateralForm } from './collateral-form.js';

const LIMIT = 50;
// Kept while the user opens a record and comes back.
const filters = { q: '', includeArchived: false, offset: 0 };
export const resetCollateralFilters = () =>
  Object.assign(filters, { q: '', includeArchived: false, offset: 0 });

export function collateralsPage(ctx) {
  const results = region();

  const search = h('input', {
    type: 'search', class: 'input toolbar__search', value: filters.q, maxlength: 100,
    placeholder: L('المرجع أو النوع أو المدينة', 'Reference, type or city'),
    'aria-label': L('بحث في الضمانات', 'Search collateral'),
    onInput: debounce(() => { filters.q = search.value.trim(); filters.offset = 0; refresh(); }),
  });
  const archived = h('input', {
    type: 'checkbox', checked: filters.includeArchived,
    onChange: () => { filters.includeArchived = archived.checked; filters.offset = 0; refresh(); },
  });

  const refresh = loadInto(
    results,
    () => collateralApi.list(ctx.orgId, { limit: LIMIT, ...filters, q: placeQuery(filters.q) }),
    ({ items, total }) => {
      if (!items.length) {
        return filters.q
          ? emptyState(L('لا توجد نتائج مطابقة', 'No matching collateral'), L('جرّب مرجعًا أو مدينة أخرى.', 'Try another reference or city.'))
          : emptyState(
            L('لا توجد ضمانات بعد', 'No collateral yet'),
            ctx.can.edit ? L('أضف ضمانًا، أو استورد ملف CSV أو Excel.', 'Add a record, or import a CSV or Excel file.') : null,
          );
      }
      return [
        table([
          { label: L('المرجع', 'Reference'), cell: (item) => h('a', { class: 'code', href: `#/collaterals/${item.id}` }, item.external_ref) },
          { label: L('نوع العقار', 'Property type'), cell: (item) => propertyLabel(item.property_type) },
          { label: L('الموقع', 'Location'), cell: (item) => text(place(item)) },
          {
            label: L('الإحداثيات', 'Coordinates'),
            cell: (item) => (item.latitude === null
              ? badge(L('غير مسجلة', 'Missing'), 'warning')
              : L('مسجلة', 'Recorded')),
          },
          {
            label: L('الحالة', 'Status'),
            cell: (item) => h('div', { class: 'toolbar' },
              item.is_archived ? badge(L('مؤرشف', 'Archived')) : L('نشط', 'Active'),
              syntheticBadge(item.is_synthetic)),
          },
        ], items, L('سجل الضمانات', 'Collateral register')),
        pager({ offset: filters.offset, limit: LIMIT, total, onChange: (offset) => { filters.offset = offset; refresh(); } }),
      ];
    },
  );

  return page(
    pageHeader(L('الضمانات العقارية', 'Real estate collateral'), L('سجل العقارات الضامنة لقروض مؤسستك.', 'The properties that secure your institution’s loans.'), [
      ctx.can.edit ? linkButton(L('استيراد ملف', 'Import file'), '#/collaterals/import') : null,
      ctx.can.create ? button(L('إضافة ضمان', 'Add collateral'), () =>
        openCollateralForm({ ctx, onSaved: (saved) => navigate(`collaterals/${saved.id}`) }), { variant: 'primary' }) : null,
    ]),
    ctx.can.platform ? h('div', { class: 'notice' }, L('استيراد ملف متاح لحسابات البنوك فقط. أضف بنكًا، ثم ادخل بحساب مديره. ', 'Importing a file is for bank accounts only. Add a bank, then sign in as its administrator. '), h('a', { href: '#/banks' }, L('فتح البنوك', 'Open banks'))) : null,
    card(L('سجل الضمانات', 'Collateral register'), [
      h('div', { class: 'toolbar filters no-print' }, search,
        h('label', { class: 'checkbox' }, archived, h('span', {}, L('إظهار المؤرشف', 'Show archived')))),
      results,
    ]),
  );
}
