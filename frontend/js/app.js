
/**
 * CCR — Main Frontend Application
 *
 * Application entry point.
 * Connects authentication, API services, application state,
 * routing, translations and the enterprise interface.
 *
 * Platform: Collateral Climate Radar
 * AI engine: Climate Guard AI 1.0
 */

import { h } from './core/dom.js';
import { mountCollateralMap } from './maps/satellite-map.js';

import {
  getState,
  subscribe,
  setState,
  setLang,
  setTheme,
} from './core/store.js';

import {
  startRouter,
} from './core/router.js';

import {
  formatNumber,
  formatDateTime,
} from './core/formatters.js';

import {
  getLanguage,
  setLanguage,
  hasKey,
  t,
} from './i18n/index.js';

import {
  signIn,
  signOut,
  restoreSession,
} from './auth/auth.js';

import {
  collateralApi,
  exposureApi,
  auditApi,
} from './api/endpoints.js';

// ---------------------------------------------------------
// DOM references
// ---------------------------------------------------------

const root = document.getElementById('app');

const toastRegion = document.getElementById('toast-region');

if (!root) {
  throw new Error('CCR application root element was not found.');
}

// ---------------------------------------------------------
// Application-local state
// ---------------------------------------------------------

const model = {
  loading: false,
  refreshing: false,
  loginSubmitting: false,
  error: null,

  report: null,
  collaterals: [],
  auditLogs: [],

  search: '',
  addCollateralOpen: false,
  addCollateralSubmitting: false,
  screeningInProgress: new Set(),
  mobileNavigationOpen: false,

  lastUpdated: null,
};

const routes = {
  overview: true,
  collaterals: true,
  exposure: true,
  audit: true,
};

let stopRouter = null;
let unsubscribeStore = null;
let requestVersion = 0;
let cleanupCollateralMap = null;

// ---------------------------------------------------------
// Translation helpers
// ---------------------------------------------------------

function label(key, fallback, params) {
  if (hasKey(key)) {
    return t(key, params);
  }

  return fallback;
}

function currentLanguage() {
  return getLanguage();
}

function isArabic() {
  return currentLanguage() === 'ar';
}

function localized(ar, en) {
  return isArabic() ? ar : en;
}

function roleLabel(role) {
  const key = `role.${role}`;

  return label(
    key,
    role || localized('غير محدد', 'Not specified'),
  );
}

function errorMessage(error) {
  const kind = error?.kind || 'unknown';

  const messages = {
    network: 'error.network',
    timeout: 'error.timeout',
    unauthorized: 'error.unauthorized',
    forbidden: 'error.forbidden',
    notFound: 'error.notFound',
    conflict: 'error.conflict',
    validation: 'error.validation',
    unavailable: 'error.unavailable',
    server: 'error.server',
    unknown: 'error.unknown',
  };

  const key = messages[kind] || messages.unknown;

  return label(
    key,
    error?.detail ||
      localized('حدث خطأ غير متوقع.', 'An unexpected error occurred.'),
  );
}

// ---------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------

function safeText(value, fallback = '—') {
  if (value === null || value === undefined || value === '') {
    return fallback;
  }

  return String(value);
}

function number(value) {
  return formatNumber(value);
}

function date(value) {
  return formatDateTime(value, {
    timeZone: 'Asia/Dubai',
  });
}

function money(value, currency) {
  if (value === null || value === undefined || value === '') {
    return '—';
  }

  const numeric = Number(value);

  if (!Number.isFinite(numeric)) {
    return '—';
  }

  try {
    return new Intl.NumberFormat(
      isArabic() ? 'ar-AE-u-nu-latn' : 'en-GB',
      {
        style: 'currency',
        currency: currency || 'AED',
        maximumFractionDigits: 2,
      },
    ).format(numeric);
  } catch {
    return `${number(numeric)} ${safeText(currency, '')}`.trim();
  }
}

function hazardLabel(hazard) {
  const normalized = String(hazard || '').toLowerCase();

  const keys = {
    flood: 'hazard.flood',
    flooding: 'hazard.flood',
    coastal: 'hazard.coastal',
    coastal_hazards: 'hazard.coastal',
    extreme_heat: 'hazard.extreme_heat',
  };

  const key = keys[normalized];

  return key
    ? label(key, hazard)
    : safeText(hazard);
}

function levelLabel(level) {
  const normalized = String(level || '').toLowerCase();

  const key = `level.${normalized}`;

  return label(key, safeText(level));
}

function element(tag, className, ...children) {
  return h(
    tag,
    className ? { class: className } : {},
    ...children,
  );
}

function button(text, onClick, variant = 'secondary') {
  return h(
    'button',
    {
      type: 'button',
      class: `btn btn--${variant}`,
      onClick,
    },
    text,
  );
}

function pageHeader(title, description, actions = []) {
  return h(
    'header',
    { class: 'page-header' },

    h(
      'div',
      {},

      h('h1', {}, title),

      h(
        'p',
        { class: 'page-header__desc' },
        description,
      ),
    ),

    h(
      'div',
      { class: 'page-header__actions' },
      ...actions,
    ),
  );
}

function card(title, content, description = null) {
  return h(
    'section',
    { class: 'card' },

    h(
      'div',
      { class: 'card__header' },

      h('h2', {}, title),

      description
        ? h('p', { class: 'muted' }, description)
        : null,
    ),

    h(
      'div',
      { class: 'card__body' },
      content,
    ),
  );
}

function emptyState(title, description, error = false) {
  return h(
    'div',
    {
      class: `state${error ? ' state--error' : ''}`,
      role: error ? 'alert' : 'status',
    },

    h('div', { class: 'state__title' }, title),

    h('p', { class: 'state__text' }, description),
  );
}

function statusBadge(text, type = 'info') {
  const allowed = [
    'success',
    'warning',
    'danger',
    'info',
  ];

  const variant = allowed.includes(type) ? type : 'info';

  return h(
    'span',
    { class: `badge badge--${variant}` },
    text,
  );
}

// ---------------------------------------------------------
// Notifications
// ---------------------------------------------------------

function notify(message, type = 'info') {
  if (!toastRegion) return;

  const allowed = [
    'success',
    'error',
    'warning',
    'info',
  ];

  const variant = allowed.includes(type) ? type : 'info';

  const toast = h(
    'div',
    {
      class: `toast toast--${variant}`,
      role: 'status',
    },

    h('span', {}, message),

    h(
      'button',
      {
        type: 'button',
        class: 'btn btn--secondary',
        'aria-label': label('common.close', 'Close'),
        onClick: () => toast.remove(),
      },
      '×',
    ),
  );

  toastRegion.replaceChildren(toast);
}

// ---------------------------------------------------------
// Preferences
// ---------------------------------------------------------

function applyPreferences() {
  const state = getState();

  setLanguage(state.lang);

  document.documentElement.dataset.theme = state.theme;
  document.documentElement.lang = state.lang;

  document.documentElement.dir =
    state.lang === 'ar' ? 'rtl' : 'ltr';
}

function toggleLanguage() {
  const next = isArabic() ? 'en' : 'ar';

  setLang(next);
  setLanguage(next);

  render();
}

function toggleTheme() {
  const next =
    getState().theme === 'dark'
      ? 'light'
      : 'dark';

  setTheme(next);

  render();
}

// ---------------------------------------------------------
// Authentication screen
// ---------------------------------------------------------

function renderLogin() {
  const state = getState();

  const loginError = state.authNotice
    ? state.authNotice === 'expired'
      ? label('login.expired', 'Your session has expired.')
      : label('login.network', 'Connection unavailable.')
    : null;

  const emailInput = h(
    'input',
    {
      id: 'ccr-email',
      name: 'email',
      type: 'email',
      autocomplete: 'username',
      required: true,
      maxlength: 320,
    },
  );

  const passwordInput = h(
    'input',
    {
      id: 'ccr-password',
      name: 'password',
      type: 'password',
      autocomplete: 'current-password',
      required: true,
      maxlength: 256,
    },
  );

  const errorBox = h(
    'div',
    {
      class: 'state state--error',
      role: 'alert',
      hidden: !loginError,
    },
    loginError || '',
  );

  const submitButton = h(
    'button',
    {
      type: 'submit',
      class: 'btn btn--primary',
    },
    label('login.submit', 'Sign in'),
  );

  const form = h(
    'form',
    {
      class: 'auth__card',
      onSubmit: async (event) => {
        event.preventDefault();

        errorBox.hidden = true;

        const email = emailInput.value.trim();
        const password = passwordInput.value;

        if (!email || !password) {
          errorBox.textContent = label(
            'login.required',
            'Complete all required fields.',
          );

          errorBox.hidden = false;
          return;
        }

        // Keep the login screen mounted while authentication
        // updates the application store.
        model.loginSubmitting = true;

        submitButton.disabled = true;

        submitButton.textContent = label(
          'login.submitting',
          'Signing in…',
        );

        try {
          await signIn(email, password);

          passwordInput.value = '';

          model.error = null;
          model.search = '';

          window.location.hash = '#/overview';

          await loadWorkspaceData();

          render();
        } catch (error) {
          errorBox.textContent = errorMessage(error);
          errorBox.hidden = false;
        } finally {
          // Re-enable normal rendering after the login attempt.
          model.loginSubmitting = false;

          submitButton.disabled = false;

          submitButton.textContent = label(
            'login.submit',
            'Sign in',
          );
        }
      },
    },

    h(
      'div',
      { class: 'auth__logo' },

      h(
        'strong',
        {},
        label('app.name', 'Collateral Climate Radar'),
      ),
    ),

    h(
      'h1',
      {},
      label('login.title', 'Sign in'),
    ),

    h(
      'p',
      { class: 'auth__sub' },
      label(
        'login.subtitle',
        'Use your institution credentials to access the platform.',
      ),
    ),

    h(
      'div',
      { class: 'field' },

      h(
        'label',
        { for: 'ccr-email' },
        label('login.email', 'Email address'),
      ),

      emailInput,
    ),

    h(
      'div',
      { class: 'field' },

      h(
        'label',
        { for: 'ccr-password' },
        label('login.password', 'Password'),
      ),

      passwordInput,
    ),

    errorBox,

    submitButton,

    h(
      'p',
      { class: 'auth__note' },
      label(
        'login.authorizedOnly',
        'For authorized users of the institution only.',
      ),
    ),
  );

  return h(
    'section',
    { class: 'auth' },

    h(
      'div',
      { class: 'auth__brand' },

      h(
        'div',
        { class: 'auth__logo' },
        h('strong', {}, 'CCR'),
      ),

      h(
        'div',
        {},

        h(
          'p',
          { class: 'auth__tagline' },
          label(
            'app.tagline',
            'Making Climate Risk Visible Across Real Estate Collateral.',
          ),
        ),

        h(
          'p',
          { class: 'auth__brand-note' },
          label(
            'login.brandNote',
            'Climate risk intelligence for real estate collateral.',
          ),
        ),
      ),
    ),

    h(
      'div',
      { class: 'auth__panel' },

      h(
        'div',
        { class: 'auth__prefs' },

        button(
          localized('English', 'العربية'),
          toggleLanguage,
        ),

        button(
          getState().theme === 'dark'
            ? label('prefs.lightMode', 'Light mode')
            : label('prefs.darkMode', 'Dark mode'),
          toggleTheme,
        ),
      ),

      form,
    ),
  );
}

// ---------------------------------------------------------
// Application navigation
// ---------------------------------------------------------

function navigationItem(route, title) {
  const active = getState().route === route;

  return h(
    'a',
    {
      href: `#/${route}`,
      class: 'nav__link',
      'aria-current': active ? 'page' : null,
      onClick: () => {
        model.mobileNavigationOpen = false;
      },
    },
    title,
  );
}

function renderSidebar() {
  const state = getState();

  const user = state.user || {};

  return h(
    'aside',
    { class: 'sidebar' },

    h(
      'div',
      { class: 'brand' },

      h(
        'span',
        { class: 'brand__mark', 'aria-hidden': 'true' },
        '◉',
      ),

      h(
        'span',
        { class: 'brand__text' },
        'CCR',
      ),
    ),

    h(
      'nav',
      {
        class: 'nav',
        'aria-label': label('nav.primary', 'Primary navigation'),
      },

      h(
        'ul',
        { class: 'nav__list' },

        h('li', {}, navigationItem(
          'overview',
          label('nav.overview', 'Overview'),
        )),

        h('li', {}, navigationItem(
          'collaterals',
          localized('الضمانات', 'Collaterals'),
        )),

        h('li', {}, navigationItem(
          'exposure',
          localized('التعرّض المناخي', 'Climate exposure'),
        )),

        h('li', {}, navigationItem(
          'audit',
          localized('سجل التدقيق', 'Audit log'),
        )),
      ),
    ),

    h(
      'div',
      { class: 'sidebar__footer' },

      h(
        'span',
        { class: 'sidebar__label' },
        label('shell.organization', 'Organization ID'),
      ),

      h(
        'span',
        { class: 'sidebar__value' },
        safeText(user.organization_id),
      ),
    ),
  );
}

function renderTopbar() {
  const state = getState();

  const user = state.user || {};

  const menuButton = button(
    '☰',
    () => {
      model.mobileNavigationOpen = !model.mobileNavigationOpen;
      render();
    },
  );

  menuButton.classList.add('topbar__menu');

  return h(
    'header',
    { class: 'topbar' },

    menuButton,

    h(
      'div',
      { class: 'user' },

      h(
        'span',
        { class: 'avatar', 'aria-hidden': 'true' },
        safeText(user.full_name, 'CCR').slice(0, 1).toUpperCase(),
      ),

      h(
        'div',
        { class: 'user__text' },

        h(
          'span',
          { class: 'user__name' },
          safeText(user.full_name),
        ),

        h(
          'span',
          { class: 'user__role' },
          roleLabel(user.role),
        ),
      ),
    ),

    h('div', { class: 'topbar__spacer' }),

    h(
      'div',
      { class: 'prefs' },

      button(
        localized('English', 'العربية'),
        toggleLanguage,
      ),

      button(
        state.theme === 'dark'
          ? label('prefs.lightMode', 'Light mode')
          : label('prefs.darkMode', 'Dark mode'),
        toggleTheme,
      ),

      button(
        label('common.refresh', 'Refresh'),
        refreshWorkspace,
      ),

      button(
        label('common.signOut', 'Sign out'),
        () => {
          signOut();
          model.report = null;
          model.collaterals = [];
          model.auditLogs = [];
          model.error = null;
          model.addCollateralOpen = false;
          model.addCollateralSubmitting = false;
          render();
        },
      ),
    ),
  );
}

// ---------------------------------------------------------
// Data loading
// ---------------------------------------------------------

async function loadWorkspaceData() {
  const user = getState().user;

  if (!user?.organization_id) {
    return;
  }

  const version = ++requestVersion;

  model.loading = true;
  model.error = null;

  render();

  const organizationId = user.organization_id;

  const results = await Promise.allSettled([
    exposureApi.report(organizationId),

    collateralApi.list(
      organizationId,
      {
        limit: 500,
        offset: 0,
      },
    ),

    auditApi.list(
      organizationId,
      {
        limit: 8,
        offset: 0,
      },
    ),
  ]);

  if (version !== requestVersion) {
    return;
  }

  const [reportResult, collateralResult, auditResult] = results;

  if (reportResult.status === 'fulfilled') {
    model.report = reportResult.value;
  } else {
    model.report = null;
  }

  if (collateralResult.status === 'fulfilled') {
    model.collaterals = Array.isArray(collateralResult.value)
      ? collateralResult.value
      : [];
  } else {
    model.collaterals = [];
  }

  if (auditResult.status === 'fulfilled') {
    model.auditLogs = Array.isArray(auditResult.value)
      ? auditResult.value
      : [];
  } else {
    model.auditLogs = [];
  }

  model.loading = false;
  model.lastUpdated = new Date();

  const failures = results.filter(
    (result) => result.status === 'rejected',
  );

  if (failures.length === results.length) {
    model.error = errorMessage(failures[0].reason);
  } else if (failures.length > 0) {
    model.error = localized(
      'تعذّر تحميل بعض البيانات. يمكنك إعادة المحاولة.',
      'Some data could not be loaded. You can retry.',
    );
  } else {
    model.error = null;
  }

  render();
}

async function refreshWorkspace() {
  if (model.refreshing) return;

  model.refreshing = true;

  await loadWorkspaceData();

  model.refreshing = false;

  if (!model.error) {
    notify(
      localized('تم تحديث البيانات.', 'Data refreshed.'),
      'success',
    );
  }
}

// ---------------------------------------------------------
// Overview page
// ---------------------------------------------------------

function statCard(title, value, description) {
  return h(
    'article',
    { class: 'stat' },

    h(
      'div',
      { class: 'stat__label' },
      title,
    ),

    h(
      'div',
      { class: 'stat__value' },
      safeText(value, '0'),
    ),

    h(
      'p',
      { class: 'stat__note' },
      description,
    ),
  );
}

function renderCurrencyExposure(report) {
  const totals = report?.allocated_exposure_by_currency || {};

  const entries = Object.entries(totals);

  if (!entries.length) {
    return emptyState(
      localized('لا توجد تخصيصات قروض مسجلة.', 'No loan allocations recorded.'),
      localized(
        'ستظهر البيانات عند توفر تخصيصات مرتبطة بالضمانات.',
        'Data will appear when collateral loan allocations are available.',
      ),
    );
  }

  return h(
    'dl',
    { class: 'amounts' },

    ...entries.map(([currency, amount]) =>
      h(
        'div',
        { class: 'amounts__row' },

        h('dt', {}, currency),

        h(
          'dd',
          {},
          money(amount, currency),
        ),
      ),
    ),
  );
}

function renderHazardSummary(report) {
  const counts = new Map();

  for (const item of report?.items || []) {
    for (const hazard of item.hazards || []) {
      const key = `${hazard.hazard}:${hazard.level}`;

      counts.set(key, (counts.get(key) || 0) + 1);
    }
  }

  if (!counts.size) {
    return emptyState(
      localized('لا توجد نتائج فحص محفوظة.', 'No saved screening results.'),
      localized(
        'عدم وجود نتيجة لا يعني انخفاض المخاطر.',
        'No result does not mean low risk.',
      ),
    );
  }

  return h(
    'div',
    { class: 'dist' },

    ...Array.from(counts.entries()).map(([key, count]) => {
      const [hazard, level] = key.split(':');

      return h(
        'div',
        { class: 'dist__row' },

        h(
          'div',
          { class: 'dist__label' },
          `${hazardLabel(hazard)} — ${levelLabel(level)}`,
        ),

        h(
          'div',
          { class: 'dist__summary' },
          number(count),
        ),
      );
    }),
  );
}

function renderRecentActivity() {
  if (!model.auditLogs.length) {
    return emptyState(
      localized('لا يوجد نشاط مسجل بعد.', 'No recent activity recorded.'),
      localized(
        'ستظهر هنا أحداث التدقيق المسجلة في النظام.',
        'Recorded audit events will appear here.',
      ),
    );
  }

  return h(
    'ul',
    { class: 'activity' },

    ...model.auditLogs.slice(0, 8).map((event) => {
      const actionKey = `audit.action.${event.action}`;

      const action = label(
        actionKey,
        safeText(event.action),
      );

      return h(
        'li',
        { class: 'activity__item' },

        h(
          'div',
          { class: 'activity__main' },
          action,
        ),

        h(
          'div',
          { class: 'activity__meta' },
          `${safeText(event.entity_type)} · ${date(event.created_at)}`,
        ),
      );
    }),
  );
}

function renderOverview() {
  const report = model.report;

  const total = report?.collateral_count ?? 0;
  const screened = report?.screened_collateral_count ?? 0;
  const needs = report?.collaterals_needing_screening ?? 0;

  const elevated = (report?.items || []).filter(
    (item) => item.has_elevated_climate_hazard,
  ).length;

  const coverage = total > 0
    ? Math.round((screened / total) * 100)
    : 0;

  const actions = [
    button(
      label('common.refresh', 'Refresh'),
      refreshWorkspace,
    ),
  ];

  return h(
    'div',
    { class: 'page' },

    pageHeader(
      label('overview.title', 'Overview'),
      label(
        'overview.subtitle',
        'Climate screening coverage and allocated loan exposure across your collateral portfolio.',
      ),
      actions,
    ),

    model.error
      ? emptyState(
          localized('تنبيه البيانات', 'Data notice'),
          model.error,
          true,
        )
      : null,

    model.loading
      ? emptyState(
          label('common.loading', 'Loading…'),
          localized('يتم تحميل بيانات المؤسسة.', 'Loading organization data.'),
        )
      : null,

    h(
      'section',
      { class: 'stat-strip' },

      statCard(
        label('overview.stat.collaterals', 'Collaterals'),
        number(total),
        label('overview.stat.collaterals.def', 'Collateral records included in the report.'),
      ),

      statCard(
        label('overview.stat.screened', 'With saved screening'),
        number(screened),
        label('overview.stat.screened.def', 'Collaterals with saved climate screening.'),
      ),

      statCard(
        label('overview.stat.needs', 'Needs screening'),
        number(needs),
        label('overview.stat.needs.def', 'Collaterals requiring screening.'),
      ),

      statCard(
        label('overview.stat.elevated', 'Elevated hazard indicator'),
        number(elevated),
        label('overview.stat.elevated.def', 'Collaterals with at least one elevated hazard classification.'),
      ),
    ),

    h(
      'div',
      { class: 'grid-2' },

      card(
        label('overview.coverage.title', 'Screening coverage'),

        h(
          'div',
          {},

          h(
            'progress',
            {
              class: 'meter',
              max: 100,
              value: coverage,
              'aria-label': localized('نسبة تغطية الفحص', 'Screening coverage'),
            },
          ),

          h(
            'p',
            { class: 'meter-text' },
            `${number(screened)} / ${number(total)} · ${number(coverage)}%`,
          ),

          h(
            'p',
            { class: 'meter-note' },
            label(
              'overview.coverage.note',
              'Screening coverage reflects saved assessments only.',
            ),
          ),
        ),
      ),

      card(
        label('overview.exposure.title', 'Allocated loan exposure'),

        renderCurrencyExposure(report),

        label(
          'overview.exposure.def',
          'Allocated loan exposure is not collateral value or an estimate of climate-related loss.',
        ),
      ),

      card(
        label('overview.hazards.title', 'Hazard classifications'),

        renderHazardSummary(report),

        label(
          'overview.hazards.def',
          'Counts are based on the latest saved screening results.',
        ),
      ),

      card(
        label('overview.activity.title', 'Recent activity'),

        renderRecentActivity(),
      ),
    ),

    h(
      'section',
      { class: 'card ccr-map-card' },

      h(
        'div',
        { class: 'card__header' },
        h(
          'h2',
          {},
          localized('خريطة مواقع الضمانات', 'Collateral locations map'),
        ),
        h(
          'p',
          { class: 'muted' },
          localized(
            'تعرض الخريطة الضمانات التي تتوفر لها إحداثيات محفوظة.',
            'The map displays collateral records with saved coordinates.',
          ),
        ),
      ),

      h(
        'div',
        { class: 'card__body' },

        h(
          'div',
          {
            id: 'ccr-collateral-map',
            class: 'ccr-map-container',
          },
        ),

        h(
          'div',
          { class: 'ccr-map-legend' },

          h(
            'span',
            { class: 'ccr-map-legend__item' },
            h('span', { class: 'ccr-map-legend__dot ccr-map-legend__dot--elevated' }),
            localized('مؤشر مخاطر مرتفعة', 'Elevated hazard indicator'),
          ),

          h(
            'span',
            { class: 'ccr-map-legend__item' },
            h('span', { class: 'ccr-map-legend__dot ccr-map-legend__dot--screened' }),
            localized('تم حفظ الفحص', 'Screening saved'),
          ),

          h(
            'span',
            { class: 'ccr-map-legend__item' },
            h('span', { class: 'ccr-map-legend__dot ccr-map-legend__dot--unassessed' }),
            localized('لم يتم الفحص', 'Not screened'),
          ),
        ),
      ),
    ),

    report?.assessment_notice
      ? h(
          'div',
          { class: 'notice' },
          safeText(report.assessment_notice),
        )
      : null,

    h(
      'p',
      { class: 'page-header__meta' },

      model.lastUpdated
        ? `${label('common.lastUpdated', 'Last updated: {time}', {
            time: date(model.lastUpdated),
          })}`
        : '',
    ),
  );
}

// ---------------------------------------------------------
// Collateral creation
// ---------------------------------------------------------

function canCreateCollateral() {
  const role = String(getState().user?.role || '').toUpperCase();
  return role === 'ADMIN' || role === 'ANALYST' || role === 'PLATFORM_ADMIN';
}

function isPlatformAdmin() {
  return String(getState().user?.role || '').toUpperCase() === 'PLATFORM_ADMIN';
}

function canRunClimateScreening() {
  const role = String(getState().user?.role || '').toUpperCase();
  return role === 'ADMIN' || role === 'ANALYST' || role === 'PLATFORM_ADMIN';
}

async function runClimateScreening(item) {
  const user = getState().user || {};
  const organizationId = user.organization_id;
  const collateralId = item?.id;
  const requestKey = String(collateralId ?? '');

  if (!canRunClimateScreening()) {
    notify(localized('ليست لديك صلاحية تشغيل الفحص المناخي.', 'You are not authorized to run climate screening.'), 'error');
    return;
  }
  if (!organizationId || !collateralId) {
    notify(localized('بيانات المؤسسة أو الضمان غير مكتملة.', 'Organization or collateral information is missing.'), 'error');
    return;
  }
  if (item.latitude == null || item.longitude == null) {
    notify(localized('إحداثيات الضمان مطلوبة قبل الفحص.', 'Collateral coordinates are required before screening.'), 'warning');
    return;
  }
  if (model.screeningInProgress.has(requestKey)) return;

  model.screeningInProgress.add(requestKey);
  render();
  try {
    await collateralApi.screen(organizationId, collateralId);
    notify(localized('اكتمل الفحص المناخي وحُفظت نتائجه.', 'Climate screening completed and results were saved.'), 'success');
    await loadWorkspaceData();
  } catch (error) {
    notify(errorMessage(error), 'error');
  } finally {
    model.screeningInProgress.delete(requestKey);
    render();
  }
}

function renderAddCollateralForm() {
  if (!model.addCollateralOpen || !canCreateCollateral()) {
    return null;
  }

  const platformAdmin = isPlatformAdmin();

  const externalRefInput = h('input', {
    id: 'ccr-new-external-ref',
    name: 'external_ref',
    type: 'text',
    maxlength: 100,
    required: true,
    autocomplete: 'off',
  });

  const ownerReferenceInput = h('input', {
    id: 'ccr-new-owner-reference',
    name: 'owner_reference',
    type: 'text',
    maxlength: 100,
    autocomplete: 'off',
  });

  const propertyTypeInput = h('input', {
    id: 'ccr-new-property-type',
    name: 'property_type',
    type: 'text',
    maxlength: 50,
    required: true,
    placeholder: localized('مثال: residential', 'Example: residential'),
  });

  const countryCodeInput = h('input', {
    id: 'ccr-new-country-code',
    name: 'country_code',
    type: 'text',
    value: 'AE',
    maxlength: 2,
    minlength: 2,
    pattern: '[A-Za-z]{2}',
    required: true,
    autocomplete: 'country',
  });

  const regionInput = h('input', {
    id: 'ccr-new-region',
    name: 'region',
    type: 'text',
    maxlength: 100,
    autocomplete: 'address-level1',
  });

  const cityInput = h('input', {
    id: 'ccr-new-city',
    name: 'city',
    type: 'text',
    maxlength: 100,
    autocomplete: 'address-level2',
  });

  const latitudeInput = h('input', {
    id: 'ccr-new-latitude',
    name: 'latitude',
    type: 'number',
    step: 'any',
    min: '-90',
    max: '90',
    placeholder: localized('اختياري', 'Optional'),
  });

  const longitudeInput = h('input', {
    id: 'ccr-new-longitude',
    name: 'longitude',
    type: 'number',
    step: 'any',
    min: '-180',
    max: '180',
    placeholder: localized('اختياري', 'Optional'),
  });

  const descriptionInput = h('textarea', {
    id: 'ccr-new-description',
    name: 'description',
    rows: 3,
    maxlength: 2000,
  });

  const syntheticInput = h('input', {
    id: 'ccr-new-is-synthetic',
    name: 'is_synthetic',
    type: 'checkbox',
    checked: true,
    disabled: platformAdmin,
  });

  const submitButton = h(
    'button',
    {
      type: 'submit',
      class: 'btn btn--primary',
      disabled: model.addCollateralSubmitting,
    },
    localized('حفظ الضمان', 'Save collateral'),
  );

  const form = h(
    'form',
    {
      class: 'form-grid',
      onSubmit: async (event) => {
        event.preventDefault();

        if (model.addCollateralSubmitting) return;

        const externalRef = externalRefInput.value.trim();
        const propertyType = propertyTypeInput.value.trim();
        const countryCode = countryCodeInput.value.trim().toUpperCase();
        const latitudeText = latitudeInput.value.trim();
        const longitudeText = longitudeInput.value.trim();

        if (!externalRef || !propertyType) {
          notify(
            localized('أدخل المرجع ونوع العقار.', 'Enter the reference and property type.'),
            'warning',
          );
          return;
        }

        if (!/^[A-Z]{2}$/.test(countryCode)) {
          notify(
            localized('رمز الدولة يجب أن يتكون من حرفين.', 'Country code must contain two letters.'),
            'warning',
          );
          countryCodeInput.focus();
          return;
        }

        if ((latitudeText === '') !== (longitudeText === '')) {
          notify(
            localized('أدخل خط العرض وخط الطول معًا، أو اتركهما فارغين.', 'Enter both coordinates or leave both blank.'),
            'warning',
          );
          return;
        }

        const latitude = latitudeText === '' ? null : Number(latitudeText);
        const longitude = longitudeText === '' ? null : Number(longitudeText);

        if (
          (latitude !== null && (!Number.isFinite(latitude) || latitude < -90 || latitude > 90)) ||
          (longitude !== null && (!Number.isFinite(longitude) || longitude < -180 || longitude > 180))
        ) {
          notify(
            localized('الإحداثيات خارج النطاق الصحيح.', 'The coordinates are outside the valid range.'),
            'warning',
          );
          return;
        }

        const organizationId = getState().user?.organization_id;

        if (!organizationId) {
          notify(
            localized('لم يتم العثور على المؤسسة الحالية.', 'The current organization could not be found.'),
            'error',
          );
          return;
        }

        const payload = {
          external_ref: externalRef,
          owner_reference: ownerReferenceInput.value.trim() || null,
          property_type: propertyType,
          description: descriptionInput.value.trim() || null,
          country_code: countryCode,
          region: regionInput.value.trim() || null,
          city: cityInput.value.trim() || null,
          latitude,
          longitude,
          is_synthetic: platformAdmin ? true : syntheticInput.checked,
        };

        model.addCollateralSubmitting = true;
        submitButton.disabled = true;
        submitButton.textContent = localized('جارٍ الحفظ…', 'Saving…');

        try {
          await collateralApi.create(organizationId, payload);
          model.addCollateralOpen = false;
          model.search = '';
          notify(
            localized('تم تسجيل الضمان بنجاح.', 'Collateral created successfully.'),
            'success',
          );
          await loadWorkspaceData();
        } catch (error) {
          notify(errorMessage(error), 'error');
        } finally {
          model.addCollateralSubmitting = false;
          if (model.addCollateralOpen) {
            render();
          }
        }
      },
    },

    h('div', { class: 'grid-2' },
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-external-ref' }, localized('مرجع الضمان *', 'Collateral reference *')),
        externalRefInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-property-type' }, localized('نوع العقار *', 'Property type *')),
        propertyTypeInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-owner-reference' }, localized('مرجع المالك', 'Owner reference')),
        ownerReferenceInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-country-code' }, localized('رمز الدولة *', 'Country code *')),
        countryCodeInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-region' }, localized('الإمارة / المنطقة', 'Emirate / region')),
        regionInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-city' }, localized('المدينة', 'City')),
        cityInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-latitude' }, localized('خط العرض', 'Latitude')),
        latitudeInput,
      ),
      h('div', { class: 'field' },
        h('label', { for: 'ccr-new-longitude' }, localized('خط الطول', 'Longitude')),
        longitudeInput,
      ),
    ),

    h('div', { class: 'field' },
      h('label', { for: 'ccr-new-description' }, localized('الوصف', 'Description')),
      descriptionInput,
    ),

    h('div', { class: 'field' },
      h('label', { class: 'checkbox-label', for: 'ccr-new-is-synthetic' },
        syntheticInput,
        localized('سجل تجريبي / بيانات اصطناعية', 'Synthetic demo record'),
      ),
      h('p', { class: 'muted' },
        localized(
          'يُفضّل إبقاء هذا الخيار مفعّلًا أثناء التجربة. لا تدخل بيانات عملاء أو بيانات مصرفية حقيقية في بيئة العرض.',
          'Keep this enabled for demos. Do not enter real customer or bank data in the demo environment.',
        ),
      ),
    ),

    h('div', { class: 'toolbar' },
      submitButton,
      button(
        localized('إلغاء', 'Cancel'),
        () => {
          model.addCollateralOpen = false;
          render();
        },
      ),
    ),
  );

  return card(
    localized('إضافة ضمان عقاري', 'Add real estate collateral'),
    form,
    platformAdmin
      ? localized(
          'يمكن لمسؤول المنصة إنشاء سجلات تجريبية اصطناعية فقط داخل المؤسسة الحالية. لا تمنحه هذه الصلاحية تعديل السجلات أو استيرادها أو إنشاء تقييمات.',
          'Platform administrators can create synthetic demo records only within the current organization. This does not grant record editing, imports or valuation permissions.',
        )
      : localized(
          'أدخل بيانات الأصل. الإحداثيات اختيارية، لكن يلزم إدخال خط العرض والطول معًا.',
          'Enter the asset details. Coordinates are optional, but latitude and longitude must be provided together.',
        ),
  );
}

// ---------------------------------------------------------
// Collateral page
// ---------------------------------------------------------

function renderCollaterals() {
  const query = model.search.trim().toLowerCase();

  const filtered = model.collaterals.filter((item) => {
    if (!query) return true;

    return [
      item.external_ref,
      item.owner_reference,
      item.property_type,
      item.region,
      item.city,
    ].some((value) =>
      String(value ?? '').toLowerCase().includes(query),
    );
  });

  const searchInput = h(
    'input',
    {
      type: 'search',
      value: model.search,
      placeholder: localized(
        'ابحث بالمرجع أو المنطقة أو المدينة',
        'Search by reference, region or city',
      ),
      'aria-label': localized('بحث في الضمانات', 'Search collaterals'),
      onInput: (event) => {
        model.search = event.target.value;

        const position = event.target.selectionStart;

        render();

        const next = root.querySelector('input[type="search"]');

        if (next) {
          next.focus();
          next.setSelectionRange(position, position);
        }
      },
    },
  );

  const table = filtered.length
    ? h(
        'div',
        { class: 'table-wrap' },

        h(
          'table',
          { class: 'table' },

          h(
            'thead',
            {},

            h(
              'tr',
              {},

              h('th', {}, localized('المرجع', 'Reference')),
              h('th', {}, localized('نوع العقار', 'Property type')),
              h('th', {}, localized('المنطقة', 'Region')),
              h('th', {}, localized('المدينة', 'City')),
              h('th', {}, localized('الفحص', 'Screening')),
              h('th', {}, localized('مصدر البيانات', 'Data type')),
              ...(canRunClimateScreening() ? [h('th', {}, localized('الإجراء', 'Action'))] : []),
            ),
          ),

          h(
            'tbody',
            {},

            ...filtered.map((item) => {
              const reportItem = (model.report?.items || []).find(
                (entry) => entry.collateral_id === item.id,
              );

              return h(
                'tr',
                {},

                h(
                  'td',
                  { class: 'code' },
                  safeText(item.external_ref),
                ),

                h('td', {}, safeText(item.property_type)),
                h('td', {}, safeText(item.region)),
                h('td', {}, safeText(item.city)),

                h(
                  'td',
                  {},
                  reportItem?.has_climate_screening
                    ? statusBadge(
                        localized('تم الفحص', 'Screened'),
                        'success',
                      )
                    : statusBadge(
                        localized('لم يتم الفحص', 'Not screened'),
                        'warning',
                      ),
                ),

                h(
                  'td',
                  {},
                  item.is_synthetic
                    ? statusBadge(
                        localized('اصطناعي', 'Synthetic'),
                        'warning',
                      )
                    : statusBadge(
                        localized('مسجل', 'Recorded'),
                        'info',
                      ),
                ),
                ...(canRunClimateScreening()
                  ? [
                      h(
                        'td',
                        {},
                        h(
                          'button',
                          {
                            type: 'button',
                            class: 'btn btn--secondary',
                            disabled:
                              model.screeningInProgress.has(String(item.id)) ||
                              item.latitude == null || item.longitude == null,
                            title: item.latitude == null || item.longitude == null
                              ? localized('الإحداثيات مطلوبة للفحص', 'Coordinates are required')
                              : localized('تشغيل الفحص المناخي', 'Run climate screening'),
                            onClick: () => runClimateScreening(item),
                          },
                          model.screeningInProgress.has(String(item.id))
                            ? localized('جارٍ الفحص…', 'Screening…')
                            : localized('فحص مناخي', 'Climate screening'),
                        ),
                      ),
                    ]
                  : []),
              );
            }),
          ),
        ),
      )
    : emptyState(
        localized('لا توجد ضمانات مطابقة.', 'No matching collaterals.'),
        localized(
          'جرّب تغيير عبارة البحث.',
          'Try changing your search.',
        ),
      );

  return h(
    'div',
    { class: 'page' },

    pageHeader(
      localized('الضمانات العقارية', 'Real estate collaterals'),
      localized(
        'سجلات الضمانات المرتبطة بمؤسستك.',
        'Collateral records belonging to your organization.',
      ),
      [
        ...(canCreateCollateral()
          ? [
              button(
                model.addCollateralOpen
                  ? localized('إغلاق النموذج', 'Close form')
                  : localized('إضافة ضمان', 'Add collateral'),
                () => {
                  model.addCollateralOpen = !model.addCollateralOpen;
                  render();
                },
                model.addCollateralOpen ? 'secondary' : 'primary',
              ),
            ]
          : []),
        button(
          label('common.refresh', 'Refresh'),
          refreshWorkspace,
        ),
      ],
    ),

    renderAddCollateralForm(),

    h(
      'div',
      { class: 'toolbar' },
      searchInput,
    ),

    card(
      localized('سجل الضمانات', 'Collateral register'),
      model.loading
        ? emptyState(
            label('common.loading', 'Loading…'),
            localized('يتم تحميل السجلات.', 'Loading records.'),
          )
        : table,
    ),
  );
}

// ---------------------------------------------------------
// Climate exposure page
// ---------------------------------------------------------

function renderExposure() {
  const items = model.report?.items || [];

  const rows = items.length
    ? h(
        'div',
        { class: 'table-wrap' },

        h(
          'table',
          { class: 'table' },

          h(
            'thead',
            {},

            h(
              'tr',
              {},

              h('th', {}, localized('الضمان', 'Collateral')),
              h('th', {}, localized('المنطقة', 'Region')),
              h('th', {}, localized('حالة الفحص', 'Screening status')),
              h('th', {}, localized('الأخطار', 'Hazards')),
              h('th', {}, localized('التعرّض المخصص', 'Allocated exposure')),
            ),
          ),

          h(
            'tbody',
            {},

            ...items.map((item) => {
              const hazards = (item.hazards || []).map((hazard) => {
                const metadata = [
                  hazard.source || item.source
                    ? `${localized('المصدر', 'Source')}: ${safeText(hazard.source || item.source)}`
                    : null,
                  hazard.retrieved_at || item.retrieved_at
                    ? `${localized('تاريخ البيانات', 'Retrieved')}: ${date(hazard.retrieved_at || item.retrieved_at)}`
                    : null,
                  hazard.assessment_scope || item.assessment_scope
                    ? `${localized('نطاق التقييم', 'Scope')}: ${safeText(hazard.assessment_scope || item.assessment_scope)}`
                    : null,
                  hazard.administrative_area || item.administrative_area
                    ? `${localized('النطاق الإداري', 'Area')}: ${safeText(hazard.administrative_area || item.administrative_area)}`
                    : null,
                  hazard.administrative_level || item.administrative_level
                    ? `${localized('المستوى الإداري', 'Admin level')}: ${safeText(hazard.administrative_level || item.administrative_level)}`
                    : null,
                ].filter(Boolean);
                return h(
                  'div',
                  { class: 'hazard-detail' },
                  h('span', { class: 'badge' }, `${hazardLabel(hazard.hazard)}: ${levelLabel(hazard.level)}`),
                  ...(metadata.length ? [h('small', { class: 'muted' }, metadata.join(' · '))] : []),
                );
              });

              const allocations = Object.entries(
                item.allocated_exposure_by_currency || {},
              ).map(([currency, amount]) =>
                h(
                  'div',
                  {},
                  money(amount, currency),
                ),
              );

              return h(
                'tr',
                {},

                h(
                  'td',
                  { class: 'code' },
                  safeText(item.external_reference),
                ),

                h(
                  'td',
                  {},
                  `${safeText(item.region)} / ${safeText(item.city)}`,
                ),

                h(
                  'td',
                  {},
                  item.needs_climate_screening
                    ? statusBadge(
                        localized('يحتاج فحصًا', 'Needs screening'),
                        'warning',
                      )
                    : item.has_climate_screening
                      ? statusBadge(
                          localized('لديه فحص', 'Screened'),
                          'success',
                        )
                      : statusBadge(
                          localized('غير مفحوص', 'Not screened'),
                          'info',
                        ),
                ),

                h(
                  'td',
                  {},
                  hazards.length
                    ? h('div', { class: 'toolbar' }, ...hazards)
                    : '—',
                ),

                h(
                  'td',
                  {},
                  allocations.length
                    ? h('div', {}, ...allocations)
                    : '—',
                ),
              );
            }),
          ),
        ),
      )
    : emptyState(
        localized('لا توجد بيانات تعرّض متاحة.', 'No exposure data available.'),
        localized(
          'لم يُرجع النظام سجلات ضمانات في تقرير التعرّض.',
          'The exposure report returned no collateral records.',
        ),
      );

  return h(
    'div',
    { class: 'page' },

    pageHeader(
      localized('التعرّض المناخي', 'Climate exposure'),
      localized(
        'مؤشرات الأخطار المناخية وحالة الفحص والتعرّض المخصص للقروض.',
        'Climate hazard indicators, screening status and allocated loan exposure.',
      ),
      [
        button(
          label('common.refresh', 'Refresh'),
          refreshWorkspace,
        ),
      ],
    ),

    model.report?.assessment_notice
      ? h(
          'div',
          { class: 'notice' },
          safeText(model.report.assessment_notice),
        )
      : null,

    card(
      localized('تفاصيل الضمانات', 'Collateral exposure details'),
      model.loading
        ? emptyState(
            label('common.loading', 'Loading…'),
            localized('يتم تحميل البيانات.', 'Loading data.'),
          )
        : rows,
    ),
  );
}

// ---------------------------------------------------------
// Audit log page
// ---------------------------------------------------------

function renderAudit() {
  const rows = model.auditLogs.length
    ? h(
        'div',
        { class: 'table-wrap' },

        h(
          'table',
          { class: 'table' },

          h(
            'thead',
            {},

            h(
              'tr',
              {},

              h('th', {}, localized('الإجراء', 'Action')),
              h('th', {}, localized('نوع السجل', 'Entity type')),
              h('th', {}, localized('معرّف السجل', 'Record ID')),
              h('th', {}, localized('التاريخ', 'Date')),
            ),
          ),

          h(
            'tbody',
            {},

            ...model.auditLogs.map((event) =>
              h(
                'tr',
                {},

                h(
                  'td',
                  {},
                  label(
                    `audit.action.${event.action}`,
                    safeText(event.action),
                  ),
                ),

                h('td', {}, safeText(event.entity_type)),

                h(
                  'td',
                  { class: 'code' },
                  safeText(event.entity_id),
                ),

                h('td', {}, date(event.created_at)),
              ),
            ),
          ),
        ),
      )
    : emptyState(
        localized('لا توجد أحداث تدقيق.', 'No audit events.'),
        localized(
          'ستظهر هنا الأحداث المسجلة للمؤسسة.',
          'Organization audit events will appear here.',
        ),
      );

  return h(
    'div',
    { class: 'page' },

    pageHeader(
      localized('سجل التدقيق', 'Audit log'),
      localized(
        'الأحداث المسجلة على سجلات المؤسسة.',
        'Recorded events associated with your organization.',
      ),
      [
        button(
          label('common.refresh', 'Refresh'),
          refreshWorkspace,
        ),
      ],
    ),

    card(
      localized('الأحداث الأخيرة', 'Recent events'),
      rows,
    ),
  );
}

// ---------------------------------------------------------
// Main application rendering
// ---------------------------------------------------------

function renderCurrentPage() {
  const route = getState().route;

  if (model.loading && !model.report && !model.collaterals.length) {
    return emptyState(
      label('common.loading', 'Loading…'),
      localized(
        'يتم الاتصال بخدمات CCR.',
        'Connecting to CCR services.',
      ),
    );
  }

  switch (route) {
    case 'collaterals':
      return renderCollaterals();

    case 'exposure':
      return renderExposure();

    case 'audit':
      return renderAudit();

    case 'overview':
    default:
      return renderOverview();
  }
}

function renderApplication() {
  applyPreferences();

  const shell = h(
    'div',
    {
      class: `app-shell${model.mobileNavigationOpen ? ' is-nav-open' : ''}`,
    },

    h(
      'a',
      {
        class: 'skip-link',
        href: '#main-content',
      },
      label('a11y.skipToContent', 'Skip to content'),
    ),

    renderSidebar(),

    h(
      'button',
      {
        type: 'button',
        class: 'sidebar-backdrop',
        'aria-label': label('common.close', 'Close navigation'),
        onClick: () => {
          model.mobileNavigationOpen = false;
          render();
        },
      },
    ),

    h(
      'div',
      { class: 'workspace' },

      renderTopbar(),

      h(
        'main',
        {
          id: 'main-content',
          class: 'main',
          tabindex: '-1',
        },

        renderCurrentPage(),
      ),
    ),
  );

  if (cleanupCollateralMap) {
    cleanupCollateralMap();
    cleanupCollateralMap = null;
  }

  root.replaceChildren(shell);

  if (getState().route === 'overview') {
    const mapContainer = root.querySelector('#ccr-collateral-map');

    if (mapContainer) {
      cleanupCollateralMap = mountCollateralMap(
        mapContainer,
        model.collaterals,
        model.report?.items || [],
        currentLanguage(),
      );
    }
  }
}

function render() {
  applyPreferences();

  if (!getState().user) {
    if (cleanupCollateralMap) {
      cleanupCollateralMap();
      cleanupCollateralMap = null;
    }

    root.replaceChildren(renderLogin());
    return;
  }

  renderApplication();
}

// ---------------------------------------------------------
// Router
// ---------------------------------------------------------

function initializeRouter() {
  if (stopRouter) {
    stopRouter();
  }

  stopRouter = startRouter(routes, (route) => {
    setState({ route });

    model.mobileNavigationOpen = false;

    if (getState().user && !model.lastUpdated) {
      loadWorkspaceData();
    }
  });
}

// ---------------------------------------------------------
// Application initialization
// ---------------------------------------------------------

async function initialize() {
  applyPreferences();

  // Do not rebuild the login form while a login attempt is
  // updating session state. This preserves the entered values
  // and keeps the error message attached to the visible form.
  unsubscribeStore = subscribe((state) => {
    if (model.loginSubmitting && !state.user) {
      return;
    }

    render();
  });

  initializeRouter();

  render();

  const restored = await restoreSession();

  if (restored && getState().user) {
    render();

    await loadWorkspaceData();
  } else {
    render();
  }

  window.addEventListener('online', () => {
    if (getState().user) {
      refreshWorkspace();
    }
  });
}

// ---------------------------------------------------------
// Start
// ---------------------------------------------------------

initialize().catch((error) => {
  console.error('CCR application initialization failed:', error);

  root.replaceChildren(
    emptyState(
      localized('تعذّر تشغيل المنصة.', 'The platform could not start.'),
      errorMessage(error),
      true,
    ),
  );
});

// ---------------------------------------------------------
// Cleanup support
// ---------------------------------------------------------

export function destroyApplication() {
  if (cleanupCollateralMap) {
    cleanupCollateralMap();
    cleanupCollateralMap = null;
  }

  if (stopRouter) {
    stopRouter();
    stopRouter = null;
  }

  if (unsubscribeStore) {
    unsubscribeStore();
    unsubscribeStore = null;
  }

  window.removeEventListener('online', refreshWorkspace);
}
