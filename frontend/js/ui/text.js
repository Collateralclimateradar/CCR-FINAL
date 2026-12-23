// CCR — Localized wording for values that come from the API.

import { getLanguage, hasKey, t } from '../i18n/index.js';
import { formatDateTime, formatNumber, formatPercent } from '../core/formatters.js';
import { serverMessagesAr } from '../i18n/server-messages.js';

export const isArabic = () => getLanguage() === 'ar';

/** Pick the wording for the current language. */
export const L = (ar, en) => (isArabic() ? ar : en);

/** Shown to platform administrators. The API enforces it. */
export const demoOnlyNote = () => L(
  'هذه مساحة تجربة خاصة بمسؤول المنصة. استخدم بيانات تجريبية فقط، ولا ترفع بيانات عملاء حقيقية.',
  'This is the platform administrator’s own trial space. Use demo data only, never real customer data.',
);

const lookup = (prefix, value, table = {}) => {
  if (value === null || value === undefined || value === '') return '—';
  if (table[value]) return L(...table[value]);
  const key = `${prefix}.${value}`;
  return hasKey(key) ? t(key) : String(value);
};

export const text = (value) =>
  value === null || value === undefined || value === '' ? '—' : String(value);

export const num = (value) => formatNumber(value);
export const percent = (ratio, digits = 0) => formatPercent(ratio, digits);

export const dateTime = (value) =>
  formatDateTime(value, { timeZone: 'Asia/Dubai' });

/** Calendar dates have no time zone, so format them in UTC. */
export const day = (value) =>
  formatDateTime(value, { timeStyle: undefined, timeZone: 'UTC' });

// The register stores these names in English.
const PLACES_AR = {
  'Abu Dhabi': 'أبوظبي',
  Dubai: 'دبي',
  Sharjah: 'الشارقة',
  Ajman: 'عجمان',
  'Umm Al Quwain': 'أم القيوين',
  'Ras Al Khaimah': 'رأس الخيمة',
  Fujairah: 'الفجيرة',
  'Al Ain': 'العين',
};

export const placeName = (name) => (isArabic() && PLACES_AR[name]) || text(name);

/** The stored spelling, so that a search for an emirate in Arabic finds it. */
export const placeQuery = (query) =>
  Object.keys(PLACES_AR).find((name) => PLACES_AR[name] === query.trim()) || query;

export const countryName = (code) => {
  if (code === 'AE') return L('الإمارات العربية المتحدة', 'United Arab Emirates');
  return text(code);
};

/** City and region, once when they have the same name. */
export const place = ({ city, region }) =>
  [...new Set([city, region])].filter(Boolean).map(placeName).join(L('، ', ', '));

export function money(value, currency) {
  if (value === null || value === undefined || value === '') return '—';
  const amount = formatNumber(value, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  // The ISO code is unambiguous in both languages. The isolates keep the
  // code and the number in order inside Arabic text.
  return `\u2066${currency || ''} ${amount}\u2069`.replace('\u2066 ', '\u2066');
}

export const currencyName = (code) =>
  new Intl.DisplayNames([getLanguage()], { type: 'currency' }).of(code);

export const roleLabel = (role) => lookup('role', role);
export const actionLabel = (action) => lookup('audit.action', action);
export const entityLabel = (entity) => lookup('audit.entity', entity);
export const hazardLabel = (hazard) => lookup('hazard', hazard);
export const levelLabel = (level) =>
  level === 'not_screened' ? t('level.notScreened') : lookup('level', level);

/** The source rates a whole emirate, so its level is not the property's own. */
export const describesArea = ({ level, assessment_scope: scope }) =>
  scope === 'administrative_area' && level !== 'unknown';

/** The level of a saved result, for display next to one property. */
export const resultLabel = (result) => {
  const label = levelLabel(result.level);
  return describesArea(result) ? L(`${label} على مستوى الإمارة`, `${label} for the emirate`) : label;
};

export const HAZARDS = ['flood', 'coastal', 'extreme_heat'];
export const LEVELS = [
  'low', 'moderate', 'high', 'very_high', 'unknown', 'not_screened',
];

export const PROPERTY_TYPES = {
  residential: ['سكني', 'Residential'],
  villa: ['فيلا', 'Villa'],
  apartment: ['شقة', 'Apartment'],
  office: ['مكتب', 'Office'],
  retail: ['تجزئة', 'Retail'],
  commercial: ['تجاري', 'Commercial'],
  warehouse: ['مستودع', 'Warehouse'],
  industrial: ['صناعي', 'Industrial'],
  hotel: ['فندق', 'Hotel'],
  land: ['أرض', 'Land'],
  mixed_use: ['متعدد الاستخدامات', 'Mixed use'],
};
export const propertyLabel = (type) =>
  lookup('property', type, PROPERTY_TYPES);

export const EMIRATES = [
  'Abu Dhabi', 'Dubai', 'Sharjah', 'Ajman',
  'Umm Al Quwain', 'Ras Al Khaimah', 'Fujairah',
];

const LOAN_STATUS = {
  active: ['نشط', 'Active'],
  closed: ['مغلق', 'Closed'],
  defaulted: ['متعثر', 'Defaulted'],
  paid_off: ['مسدد', 'Paid off'],
};
export const LOAN_STATUSES = Object.keys(LOAN_STATUS);
export const loanStatusLabel = (status) => lookup('', status, LOAN_STATUS);

export const linkageLabel = (status) => lookup('', status, {
  comparable: ['قابل للمقارنة', 'Comparable'],
  missing_valuation: ['لا يوجد تقييم مسجل', 'No valuation recorded'],
  no_allocated_exposure: ['لا يوجد تعرّض مخصص', 'No allocated exposure'],
  currency_mismatch: ['عملة التقييم مختلفة عن القرض', 'Valuation and loan currencies differ'],
  zero_valuation: ['قيمة التقييم صفر', 'Valuation is zero'],
  invalid_input: ['بيانات غير صالحة', 'Invalid data'],
});

export const runReasonLabel = (code) => lookup('', code, {
  MISSING_COORDINATES: ['لا توجد إحداثيات. أضفها ثم أعد الفحص.', 'No coordinates. Add them, then screen again.'],
  COLLATERAL_NOT_ACTIVE: ['الضمان مؤرشف.', 'The collateral is archived.'],
  OUTSIDE_COVERAGE: ['الإحداثيات خارج دولة الإمارات، والإمارة غير مكتوبة أو غير معروفة. صحّح أحدهما ثم أعد الفحص.', 'The coordinates are outside the UAE, and no known emirate is written. Correct either one, then screen again.'],
  STATED_EMIRATE: ['فُحص حسب الإمارة المكتوبة، لأن الإحداثيات خارج دولة الإمارات. راجعها.', 'Screened by the written emirate, because the coordinates are outside the UAE. Check them.'],
  PROVIDER_UNAVAILABLE: ['مصدر البيانات المناخية لم يستجب.', 'The climate data source did not respond.'],
  INVALID_PROVIDER_DATA: ['رُفضت بيانات غير صالحة من المصدر.', 'The source returned invalid data, which was rejected.'],
  LOCATION_CHANGED: ['تغيّر الموقع أثناء الفحص. أعد المحاولة.', 'The location changed during screening. Try again.'],
  INTERNAL_ERROR: ['خطأ غير متوقع. أعد المحاولة.', 'Unexpected error. Try again.'],
});

export const itemStatusLabel = (status) => lookup('', status, {
  pending: ['بالانتظار', 'Waiting'],
  processing: ['قيد الفحص', 'In progress'],
  succeeded: ['اكتمل', 'Screened'],
  failed: ['فشل', 'Failed'],
  skipped: ['تم تخطيه', 'Skipped'],
});

export const runStatusLabel = (status) => lookup('', status, {
  active: ['غير مكتمل', 'Not finished'],
  completed: ['مكتمل', 'Finished'],
  cancelled: ['ملغى', 'Cancelled'],
});

export const integrityLabel = (issue) => lookup('', issue.code, {
  ALLOCATION_ON_ENDED_LOAN: ['قرض مغلق أو مسدد ما زال لديه تعرّض مخصص.', 'A closed or paid-off loan still has allocated exposure.'],
  LOAN_OVER_ALLOCATED: ['التعرّض المخصص يتجاوز الرصيد القائم.', 'Allocated exposure exceeds the outstanding balance.'],
  ACTIVE_LOAN_WITHOUT_COLLATERAL: ['لا يوجد ضمان مرتبط بهذا القرض.', 'This loan has no linked collateral.'],
  ALLOCATION_ON_ARCHIVED_COLLATERAL: ['تعرّض مخصص لضمان مؤرشف.', 'Exposure is allocated to an archived collateral.'],
  SYNTHETIC_MISMATCH: ['سجل اصطناعي مرتبط بسجل حقيقي.', 'A synthetic record is linked to a real record.'],
});

export const importFieldLabel = (name) => lookup('', name, {
  external_ref: ['مرجع الضمان', 'Collateral reference'],
  owner_reference: ['مرجع المالك', 'Owner reference'],
  property_type: ['نوع العقار', 'Property type'],
  description: ['الوصف', 'Description'],
  country_code: ['الدولة', 'Country'],
  region: ['الإمارة', 'Emirate'],
  city: ['المدينة', 'City'],
  latitude: ['خط العرض', 'Latitude'],
  longitude: ['خط الطول', 'Longitude'],
  coordinates: ['الإحداثيات (العرض ثم الطول)', 'Coordinates (latitude, longitude)'],
  collateral_kind: ['تصنيف الضمان (عقار أو غيره)', 'Collateral class (real estate or other)'],
  is_synthetic: ['بيانات تجريبية (نعم أو لا)', 'Demo data (yes or no)'],
});

export const importIssueLabel = (issue) => {
  if (!isArabic()) return issue.message;
  return {
    INVALID_FIELD: 'القيمة غير صالحة أو مفقودة.',
    NOT_REAL_ESTATE: 'هذا الضمان ليس عقارًا، لذلك لن يُستورد.',
    EXTRA_VALUES: 'يحتوي الصف على قيم أكثر من الأعمدة.',
    DUPLICATE_EXTERNAL_REF: 'المرجع مكرر داخل الملف.',
    EXTERNAL_REF_ALREADY_EXISTS: 'المرجع موجود مسبقًا في سجل المؤسسة.',
    MISSING_COORDINATES: 'لا توجد إحداثيات. يمكن استيراد السجل، لكن لا يمكن فحصه مناخيًا حتى تُضاف.',
    COORDINATES_POSSIBLY_SWAPPED: 'يبدو أن خط العرض وخط الطول معكوسان.',
    COORDINATES_OUTSIDE_COUNTRY: 'الإحداثيات خارج دولة الإمارات. راجعها، لأن الفحص المناخي سيعتمد على الإمارة المكتوبة فقط.',
  }[issue.code] || issue.message;
};

/** Explain a failed request, with the server's own reason when it has one. */
export function errorMessage(error) {
  const key = `error.${error?.kind || 'unknown'}`;
  const general = t(hasKey(key) ? key : 'error.unknown');
  const detail = error?.detail;
  const explains = ['conflict', 'validation', 'badRequest', 'forbidden', 'notFound', 'unavailable'];

  if (!detail || !explains.includes(error?.kind)) return general;
  if (!isArabic()) return detail;
  if (serverMessagesAr[detail]) return serverMessagesAr[detail];
  return `${general} (\u2068${detail}\u2069)`;
}
