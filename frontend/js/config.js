
// CCR — Central Frontend Configuration
//
// Central source for API settings, application defaults,
// request timeouts and browser storage keys.
//
// API base URL is configured through:
// <meta name="ccr-api-base" content="https://api.example.com/api/v1">

// ---------- API configuration ----------

const DEFAULT_API_BASE_URL =
  'http://127.0.0.1:8000/api/v1';

function readApiBaseUrl() {
  // Allows this module to be imported in non-browser environments.
  if (typeof document === 'undefined') {
    return DEFAULT_API_BASE_URL;
  }

  const meta = document.querySelector(
    'meta[name="ccr-api-base"]',
  );

  const configured = meta
    ?.getAttribute('content')
    ?.trim();

  const value = configured || DEFAULT_API_BASE_URL;

  return value.replace(/\/+$/, '');
}

export const API_BASE_URL = readApiBaseUrl();

// ---------- Request timeouts ----------

export const REQUEST_TIMEOUT_MS = 30_000;

// Reports, imports and screening batches can take longer than one record.
export const BATCH_TIMEOUT_MS = 120_000;

// AI analysis may require additional provider processing time.
export const AI_TIMEOUT_MS = 90_000;

// ---------- Application defaults ----------

export const DEFAULT_LANG = 'ar';

export const DEFAULT_THEME = 'light';

// ---------- Browser storage keys ----------
//
// Keep these keys synchronized with the pre-paint script
// in index.html.
//
// session: sessionStorage (tab-scoped)
// lang: localStorage
// theme: localStorage

export const STORAGE = Object.freeze({
  session: 'ccr.session',
  lang: 'ccr.lang',
  theme: 'ccr.theme',
});

// ---------- Configuration validation ----------

if (
  !Number.isFinite(REQUEST_TIMEOUT_MS) ||
  REQUEST_TIMEOUT_MS <= 0
) {
  throw new Error('Invalid API request timeout configuration.');
}

if (
  !Number.isFinite(AI_TIMEOUT_MS) ||
  AI_TIMEOUT_MS <= 0
) {
  throw new Error('Invalid AI request timeout configuration.');
}
