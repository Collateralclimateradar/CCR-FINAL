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

/** The API never gives a bank the personal name of CCR staff. */
export const personName = (name) =>
  (name === 'CCR platform administrator' ? L('مسؤول منصة CCR', name) : name);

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
  value_amount: ['قيمة العقار', 'Property value'],
  value_date: ['تاريخ التقييم', 'Valuation date'],
  value_currency: ['عملة القيمة', 'Currency of the value'],
  storm_surge_zone: ['منطقة فيضان البحر (1 إلى 5)', 'Storm surge zone (1 to 5)'],
  rainfall_flood_zone: ['منطقة فيضان الأمطار (1 إلى 5)', 'Rainfall flood zone (1 to 5)'],
});

export const loanFieldLabel = (name) => lookup('', name, {
  external_ref: ['مرجع القرض', 'Loan reference'],
  borrower_reference: ['مرجع المقترض (رمز، وليس اسمًا)', 'Borrower reference (a code, not a name)'],
  original_amount: ['المبلغ الأصلي', 'Original amount'],
  outstanding_balance: ['الرصيد القائم', 'Outstanding balance'],
  currency: ['العملة', 'Currency'],
  origination_date: ['تاريخ المنح', 'Origination date'],
  maturity_date: ['تاريخ الاستحقاق', 'Maturity date'],
  status: ['الحالة', 'Status'],
  collateral_ref: ['مرجع الضمان', 'Collateral reference'],
});

export const importIssueLabel = (issue) => {
  if (!isArabic()) return issue.message;
  return {
    INVALID_FIELD: 'القيمة غير صالحة أو مفقودة.',
    VALUE_NOT_IMPORTED: 'يُستورد العقار دون قيمته، لأن هذا البيان مفقود أو غير صالح.',
    VALUE_DATE_MONTH_FIRST: 'تواريخ هذا الملف تبدأ بالشهر، لذلك لا تُستورد القيمة. اكتبها: سنة-شهر-يوم، مثل 2024-12-25.',
    ZONE_NOT_IMPORTED: 'منطقة الفيضان ليست رقمًا من 1 إلى 5، لذلك تُترك فارغة.',
    NOT_REAL_ESTATE: 'هذا الضمان ليس عقارًا، لذلك لن يُستورد.',
    EXTRA_VALUES: 'يحتوي الصف على قيم أكثر من الأعمدة.',
    DUPLICATE_LOAN: 'مرجع القرض مكرر في الملف. أبقِ صفًا واحدًا لكل قرض.',
    LOAN_ALREADY_EXISTS: 'هذا القرض مسجل من قبل. لا يغيّره الملف.',
    BALANCE_ABOVE_ORIGINAL: 'الرصيد القائم أكبر من المبلغ الأصلي.',
    MATURITY_BEFORE_ORIGINATION: 'تاريخ الاستحقاق قبل تاريخ المنح.',
    STATUS_NOT_KNOWN: 'اكتب: نشط، أو متعثر، أو مغلق، أو مسدد.',
    PAID_OFF_WITH_BALANCE: 'القرض المسدد يجب أن يكون رصيده صفرًا.',
    DATE_UNCLEAR: 'قُرئ التاريخ على أن اليوم أولًا. راجعه.',
    COLLATERAL_NOT_FOUND: 'لا يوجد ضمان نشط بهذا المرجع. استورد الضمانات أولًا.',
    COLLATERAL_DEMO_DIFFERS: 'لا يمكن ربط سجل تجريبي بسجل حقيقي.',
    LOAN_NOT_LINKED: 'القرض منتهٍ أو رصيده صفر، لذلك يُحفظ دون ربطه بالضمان.',
    DUPLICATE_EXTERNAL_REF: 'المرجع مكرر داخل الملف.',
    EXTERNAL_REF_ALREADY_EXISTS: 'المرجع موجود مسبقًا في سجل المؤسسة.',
    MISSING_COORDINATES: 'لا توجد إحداثيات. يمكن استيراد السجل، لكن لا يمكن فحصه مناخيًا حتى تُضاف.',
    COORDINATES_POSSIBLY_SWAPPED: 'يبدو أن خط العرض وخط الطول معكوسان.',
    COORDINATES_OUTSIDE_COUNTRY: 'الإحداثيات خارج دولة الإمارات. راجعها، لأن الفحص المناخي سيعتمد على الإمارة المكتوبة فقط.',
  }[issue.code] || issue.message;
};

const BRIEF_TASKS = {
  loans_not_covered: ['قروض لا يغطيها العقار بعد الصدمة المناخية', 'Loans not covered after the climate shock',
    'هذه نتيجة آخر اختبار في ميزان. راجع القروض الأكبر أولًا.', 'From the latest Mizan test. Review the largest loans first.'],
  loan_above_value: ['قروض أكبر من قيمة العقار', 'Loans above the property value',
    'المبلغ المخصص أكبر من آخر تقييم مسجل.', 'The allocated amount is larger than the latest recorded valuation.'],
  record_errors: ['سجلات متعارضة بين القروض والضمانات', 'Conflicts between loans and collateral',
    'تؤثر هذه التعارضات في كل تقرير حتى تُصحح.', 'These conflicts affect every report until they are corrected.'],
  location_review: ['مواقع لا تطابق الإمارة المكتوبة', 'Locations that do not match the written emirate',
    'قد يكون الفحص المناخي لموقع آخر.', 'The climate screening may be for another place.'],
  screening_needed: ['عقارات تحتاج إلى فحص مناخي', 'Properties that need climate screening',
    'لا توجد لها نتيجة حديثة وكاملة.', 'They have no current and complete result.'],
  location_missing: ['عقارات بلا إحداثيات', 'Properties without coordinates',
    'لا يمكن فحصها حتى تُضاف الإحداثيات.', 'They cannot be screened until coordinates are added.'],
  valuation_needed: ['عقارات تحتاج إلى تقييم حديث', 'Properties that need a current valuation',
    'تضمن قروضًا، ولا يوجد لها تقييم خلال آخر سنة.', 'They secure loans and have no valuation from the last year.'],
  loans_without_collateral: ['قروض بلا ضمان مرتبط', 'Loans without linked collateral',
    'لا يظهر خطرها المناخي في أي تقرير.', 'Their climate risk does not appear in any report.'],
  stress_test_due: ['اختبار الضغط السنوي مستحق', 'The yearly stress test is due',
    'لا يوجد اختبار على بيانات حقيقية خلال آخر سنة.', 'There is no test on real data from the last year.'],
  elevated_hazard: ['عقارات بخطر مناخي مرتفع', 'Properties with a high climate hazard', '', ''],
};
export const briefTaskText = ({ code, count }) => {
  const [ar, en, reasonAr, reasonEn] = BRIEF_TASKS[code];
  const name = L(ar, en);
  return { name, title: code === 'stress_test_due' ? name : `${name}: ${num(count)}`, reason: L(reasonAr, reasonEn) };
};

const GUIDANCE = {
  collaterals: {
    above_value: ['القروض أكبر من قيمة العقار. راجع التغطية أولًا.', 'The loans are larger than the property value. Review the cover first.'],
    add_location: ['أضف الإحداثيات حتى يمكن فحصه مناخيًا.', 'Add coordinates so that it can be screened.'],
    check_location: ['راجع الموقع: الإحداثيات لا تطابق الإمارة المكتوبة.', 'Check the location: the coordinates do not match the written emirate.'],
    screen: ['افحصه مناخيًا: لا توجد نتيجة حديثة وكاملة.', 'Screen it: there is no current and complete result.'],
    add_valuation: ['أضف تقييمًا للعقار.', 'Add a valuation.'],
    renew_valuation: ['حدّث التقييم: مضى عليه أكثر من سنة.', 'Renew the valuation: it is more than a year old.'],
    high_hazard: ['خطر مناخي مرتفع في المنطقة. راجع التأمين وإجراءات الحماية.', 'A high climate hazard in the area. Review insurance and protection.'],
  },
  loans: {
    record_conflict: ['صحّح تعارضًا بين القرض والضمان.', 'Correct a conflict between the loan and its collateral.'],
    defaulted: ['القرض متعثر. راجع ضماناته.', 'The loan is in default. Review its collateral.'],
    no_collateral: ['اربط ضمانًا: لا يوجد عقار مرتبط بالقرض.', 'Link collateral: no property secures this loan.'],
    past_maturity: ['تجاوز تاريخ الاستحقاق ولا يزال قائمًا.', 'The loan is past its maturity date and still open.'],
    matures_soon: ['يستحق خلال 90 يومًا. راجع الضمان قبل التجديد.', 'It matures within 90 days. Review the collateral before a renewal.'],
    above_value: ['القروض على أحد العقارات أكبر من قيمته.', 'The loans on one of the properties are larger than its value.'],
    property_not_screened: ['عقار مرتبط يحتاج إلى فحص مناخي.', 'A linked property needs climate screening.'],
    property_location: ['موقع عقار مرتبط يحتاج إلى مراجعة.', 'The location of a linked property needs a check.'],
    property_valuation: ['عقار مرتبط يحتاج إلى تقييم حديث.', 'A linked property needs a current valuation.'],
    high_hazard: ['عقار مرتبط في منطقة خطرها المناخي مرتفع.', 'A linked property is in an area with a high climate hazard.'],
  },
};
export const guidanceStep = (kind, step) => L(...GUIDANCE[kind][step]);

export const mizanHazardLabel = (hazard) => lookup('', hazard, {
  storm_surge: ['فيضان البحر (العاصفة البحرية)', 'Storm surge'],
  rainfall_flood: ['فيضان الأمطار', 'Rainfall flood'],
});

/** A type that only the bank uses is shown as the bank wrote it. */
export const mizanTypeLabel = (type) => lookup('', type, {
  villa: ['فيلا', 'Villa'],
  apartment: ['شقة', 'Apartment'],
  hotel: ['فندق', 'Hotel'],
  under_construction: ['تحت الإنشاء', 'Under construction'],
  commercial: ['مبنى تجاري', 'Commercial building'],
  warehouse: ['مستودع', 'Warehouse'],
  leisure: ['ترفيهي', 'Leisure'],
});

export const mizanReasonLabel = (code) => lookup('', code, {
  NOT_REAL_ESTATE: ['ليس عقارًا.', 'Not real estate.'],
  REFERENCE_MISSING: ['لا يوجد مرجع للعقار.', 'No property reference.'],
  REFERENCE_REPEATED: ['المرجع مكرر في الملف.', 'The reference is repeated in the file.'],
  CURRENCY_MISSING: ['العملة غير مكتوبة.', 'No currency.'],
  CURRENCY_NOT_AED: ['العملة ليست الدرهم.', 'The currency is not AED.'],
  LOAN_AMOUNT_NOT_VALID: ['مبلغ القرض مفقود أو غير واضح.', 'The loan amount is missing or unclear.'],
  VALUE_MISSING: ['لا توجد قيمة للعقار.', 'No property value.'],
  VALUE_NOT_VALID: ['قيمة العقار غير واضحة.', 'The property value is unclear.'],
  ZONE_MISSING: ['منطقة الفيضان غير مكتوبة.', 'No flood zone.'],
  ZONE_NOT_VALID: ['منطقة الفيضان ليست رقمًا من 1 إلى 5.', 'The flood zone is not a number from 1 to 5.'],
  PROPERTY_TYPE_MISSING: ['نوع العقار غير مكتوب.', 'No property type.'],
  PROPERTY_TYPE_WITHOUT_RATE: ['لا توجد نسبة لهذا النوع في ملف النسب.', 'The rates file has no rate for this type.'],
  NO_RATE_FOR_ZONE: ['لا توجد نسبة لهذا النوع في هذه المنطقة.', 'There is no rate for this type in this zone.'],
  LOAN_BALANCES_DIFFER: ['القرض نفسه مكتوب بأرصدة مختلفة.', 'The same loan has different balances.'],
  OTHER_PROPERTY_OF_LOAN_LEFT_OUT: ['عقار آخر يضمن القرض نفسه مستبعد.', 'Another property of the same loan is left out.'],
  LOAN_NOT_LINKED: ['لا يوجد قرض قائم مرتبط بالعقار.', 'No open loan is linked to the property.'],
  PROPERTY_OF_SEVERAL_LOANS: ['العقار يضمن أكثر من قرض. لا يحسب ميزان هذه الحالة بعد.', 'The property secures more than one loan. Mizan does not calculate this case yet.'],
});

export const mizanWarningLabel = (code) => lookup('', code, {
  VALUE_DERIVED: ['القيمة محسوبة من نسبة القرض إلى القيمة، وليست تقييمًا.', 'The value is worked out from the loan-to-value ratio. It is not a valuation.'],
  VALUATION_OLD: ['مضى على التقييم أكثر من سنة.', 'The valuation is more than a year old.'],
  VALUATION_DATE_MISSING: ['تاريخ التقييم مفقود أو غير واضح.', 'The valuation date is missing or unclear.'],
  VALUATION_DATE_UNCLEAR: ['قد يكون اليوم والشهر معكوسين في تاريخ التقييم.', 'Day and month may be exchanged in the valuation date.'],
  VALUATION_DATE_IN_FUTURE: ['تاريخ التقييم في المستقبل.', 'The valuation date is in the future.'],
  LTV_DOES_NOT_MATCH: ['نسبة القرض إلى القيمة في الملف لا تطابق المبالغ.', 'The loan-to-value ratio in the file does not match the amounts.'],
  LOAN_ABOVE_VALUE: ['القرض أكبر من قيمة العقار قبل أي صدمة.', 'The loan is larger than the value before any shock.'],
  LOAN_PARTLY_LINKED: ['جزء من رصيد القرض غير مخصص لأي عقار. يُحسب الرصيد كله.', 'Part of the loan balance is not allocated to any property. The whole balance is used.'],
  EMIRATE_NOT_KNOWN: ['الإمارة غير مكتوبة أو غير معروفة.', 'The emirate is missing or not known.'],
  LOCATION_NOT_VALID: ['الإحداثيات غير واضحة.', 'The coordinates are unclear.'],
  LOCATION_OUTSIDE_UAE: ['الإحداثيات خارج دولة الإمارات.', 'The coordinates are outside the UAE.'],
  LOCATION_IN_OTHER_EMIRATE: ['الإحداثيات في إمارة غير المكتوبة.', 'The coordinates are in another emirate.'],
});

/** Explain a failed request, with the server's own reason when it has one. */
export function errorMessage(error) {
  const key = `error.${error?.kind || 'unknown'}`;
  const general = t(hasKey(key) ? key : 'error.unknown');
  const detail = error?.detail;
  const explains = ['conflict', 'validation', 'badRequest', 'forbidden', 'notFound', 'unavailable'];

  if (!detail || !explains.includes(error?.kind)) return general;
  if (!isArabic()) return detail;
  if (serverMessagesAr[detail]) return serverMessagesAr[detail];
  const row = /^Row (\d+) of the rates file\b(.*)$/.exec(detail);
  if (row) {
    const problem = /order/.test(row[2]) ? 'النسب الأقل والأساسية والأعلى ليست بالترتيب'
      : /between 0 and 1/.test(row[2]) ? 'النسبة بين 0 و1، وباقي النسب أعلى. اكتب 33 لثلاثة وثلاثين بالمئة، أو \u20660.5%\u2069 لنصف بالمئة'
      : /repeats/.test(row[2]) ? 'هذه النسبة مكررة' : 'البيانات ناقصة أو غير صالحة';
    return `الصف ${num(row[1])} من ملف النسب: ${problem}.`;
  }
  return `${general} (\u2068${detail}\u2069)`;
}
