// CCR — Create and edit a collateral record.

import { collateralApi } from '../api/endpoints.js';
import { FormError, formDialog } from '../ui/dialog.js';
import { notify } from '../ui/components.js';
import { EMIRATES, L, PROPERTY_TYPES, demoOnlyNote, num } from '../ui/text.js';

const inUae = (latitude, longitude) =>
  latitude >= 22.4 && latitude <= 26.6 && longitude >= 50.9 && longitude <= 56.7;

/** Mirrors the server's import warnings. It informs and never blocks. */
function coordinateWarning({ country_code: country, latitude, longitude }) {
  if (latitude === null || (country && country !== 'AE')) return null;
  const point = [Number(latitude), Number(longitude)];
  if (inUae(...point)) return null;
  return inUae(point[1], point[0])
    ? L('يبدو أن خط العرض وخط الطول معكوسان. صحّحهما، أو احفظ مرة أخرى للمتابعة.', 'Latitude and longitude look swapped. Correct them, or save again to continue.')
    : L('الإحداثيات خارج دولة الإمارات، وسيعتمد الفحص المناخي على الإمارة المكتوبة فقط. صحّحها، أو احفظ مرة أخرى للمتابعة.', 'The coordinates are outside the UAE, so climate screening can only use the written emirate. Correct them, or save again to continue.');
}

export function openCollateralForm({ ctx, item = null, onSaved }) {
  const zoneField = (name, label) => ({
    name, label, type: 'select', value: String(item?.[name] ?? ''),
    options: [['', L('غير مسجلة', 'Not recorded')], ...['1', '2', '3', '4', '5'].map((zone) => [zone, num(Number(zone))])],
    hint: L('رقم المنطقة عند البنك. يستخدمه ميزان، ولا يخمّنه CCR.', 'The bank’s zone number, used by Mizan. CCR never guesses it.'),
  });
  let acceptedWarning = null;

  formDialog({
    title: item ? L('تعديل الضمان', 'Edit collateral') : L('إضافة ضمان', 'Add collateral'),
    intro: ctx.can.platform ? demoOnlyNote() : null,
    submitLabel: item ? L('حفظ التغييرات', 'Save changes') : L('إضافة ضمان', 'Add collateral'),
    fields: [
      { name: 'external_ref', label: L('مرجع الضمان', 'Collateral reference'), required: true, maxlength: 100, value: item?.external_ref },
      {
        name: 'property_type', label: L('نوع العقار', 'Property type'), required: true, maxlength: 50, value: item?.property_type,
        suggestions: Object.entries(PROPERTY_TYPES).map(([value, names]) => [value, L(...names)]),
      },
      { name: 'owner_reference', label: L('مرجع المالك', 'Owner reference'), maxlength: 100, value: item?.owner_reference, hint: L('استخدم رمزًا داخليًا، وليس اسم العميل.', 'Use an internal code, not the customer’s name.') },
      { name: 'country_code', label: L('رمز الدولة', 'Country code'), required: true, minlength: 2, maxlength: 2, pattern: '[A-Za-z]{2}', ltr: true, value: item ? item.country_code : 'AE' },
      { name: 'region', label: L('الإمارة أو المنطقة', 'Emirate or region'), maxlength: 100, value: item?.region, suggestions: EMIRATES.map((name) => [name, name]) },
      { name: 'city', label: L('المدينة', 'City'), maxlength: 100, value: item?.city },
      { name: 'latitude', label: L('خط العرض', 'Latitude'), type: 'number', min: '-90', max: '90', step: '0.000001', value: item?.latitude, hint: L('مثال: 25.204800', 'Example: 25.204800') },
      { name: 'longitude', label: L('خط الطول', 'Longitude'), type: 'number', min: '-180', max: '180', step: '0.000001', value: item?.longitude, hint: L('مثال: 55.270800', 'Example: 55.270800') },
      zoneField('storm_surge_zone', L('منطقة فيضان البحر', 'Storm surge zone')),
      zoneField('rainfall_flood_zone', L('منطقة فيضان الأمطار', 'Rainfall flood zone')),
      { name: 'description', label: L('الوصف', 'Description'), type: 'textarea', maxlength: 5000, value: item?.description },
      {
        name: 'is_synthetic', type: 'checkbox', label: L('سجل اصطناعي للعرض التجريبي', 'Synthetic record for demonstration'),
        value: item ? item.is_synthetic : true, disabled: ctx.can.platform,
        hint: L('لا تدخل بيانات عملاء حقيقية في بيئة العرض.', 'Do not enter real customer data in a demo environment.'),
      },
    ],
    onSubmit: async (values) => {
      values.country_code = values.country_code.toUpperCase();
      if ((values.latitude === null) !== (values.longitude === null)) {
        throw new FormError(L('أدخل خط العرض وخط الطول معًا، أو اتركهما فارغين.', 'Enter both latitude and longitude, or leave both empty.'));
      }
      const warning = coordinateWarning(values);
      const point = `${values.latitude},${values.longitude}`;
      if (warning && acceptedWarning !== point) {
        acceptedWarning = point;
        throw new FormError(warning);
      }
      const saved = item
        ? await collateralApi.update(ctx.orgId, item.id, { ...values, expected_updated_at: item.updated_at })
        : await collateralApi.create(ctx.orgId, values);
      notify(item ? L('تم حفظ التغييرات.', 'Changes saved.') : L('تمت إضافة الضمان.', 'Collateral added.'), 'success');
      onSaved(saved);
    },
  });
}
