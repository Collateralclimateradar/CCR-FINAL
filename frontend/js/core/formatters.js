
// CCR — Locale-aware Formatting Utilities
//
// Formats numbers, percentages and dates consistently
// across Arabic and English interfaces.

import { getLanguage } from '../i18n/index.js';

// Use Latin digits for consistent financial reporting.
const localeTag = () =>
  getLanguage() === 'ar'
    ? 'ar-AE-u-nu-latn'
    : 'en-GB';

// ---------- Number formatting ----------

function toFiniteNumber(value) {
  if (
    value === null ||
    value === undefined ||
    value === '' ||
    typeof value === 'boolean'
  ) {
    return null;
  }

  const number = Number(value);

  return Number.isFinite(number) ? number : null;
}

export function formatNumber(value, options = {}) {
  const number = toFiniteNumber(value);

  if (number === null) {
    return '—';
  }

  try {
    return new Intl.NumberFormat(
      localeTag(),
      options,
    ).format(number);
  } catch {
    return '—';
  }
}

// ---------- Percentage formatting ----------

export function formatPercent(ratio, digits = 0) {
  const number = toFiniteNumber(ratio);

  if (number === null) {
    return '—';
  }

  const fractionDigits =
    Number.isInteger(digits) && digits >= 0 && digits <= 20
      ? digits
      : 0;

  try {
    return new Intl.NumberFormat(localeTag(), {
      style: 'percent',
      maximumFractionDigits: fractionDigits,
    }).format(number);
  } catch {
    return '—';
  }
}

// ---------- Date and time formatting ----------

export function formatDateTime(value, options = {}) {
  if (
    value === null ||
    value === undefined ||
    value === ''
  ) {
    return '—';
  }

  const date =
    value instanceof Date
      ? value
      : new Date(value);

  if (Number.isNaN(date.getTime())) {
    return '—';
  }

  try {
    return new Intl.DateTimeFormat(localeTag(), {
      dateStyle: 'medium',
      timeStyle: 'short',
      ...options,
    }).format(date);
  } catch {
    return '—';
  }
}
