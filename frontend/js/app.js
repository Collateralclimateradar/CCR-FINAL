/**
 * CCR — Main Frontend Application
 *
 * Application entry point: session, shell, navigation and routing.
 * Each page lives in js/pages and loads its own data.
 *
 * Platform: Collateral Climate Radar
 * AI engine: Climate Guard AI 1.0
 */

import { h, svg } from './core/dom.js';
import { getState, setLang, setState, setTheme, subscribe } from './core/store.js';
import { currentRoute, startRouter } from './core/router.js';
import { setLanguage, t } from './i18n/index.js';
import { adoptToken, restoreSession, signIn, signOut } from './auth/auth.js';
import { CODE_NEEDED, createTwoStep } from './auth/two-step.js';
import { authApi } from './api/endpoints.js';
import { button, emptyState, linkButton, notify } from './ui/components.js';
import { icon } from './ui/icons.js';
import { closeAllDialogs, createControl } from './ui/dialog.js';
import { L, errorMessage, isArabic, num, roleLabel, text } from './ui/text.js';
import { onRunner, runnerState, stopRunner } from './services/screening-runner.js';
import { overviewPage } from './pages/overview.js';
import { collateralsPage, resetCollateralFilters } from './pages/collaterals.js';
import { collateralDetailPage } from './pages/collateral-detail.js';
import { importPage } from './pages/import.js';
import { loanImportPage } from './pages/loan-import.js';
import { loanDetailPage, loansPage, resetLoanFilters } from './pages/loans.js';
import { screeningPage } from './pages/screening.js';
import { exposurePage } from './pages/exposure.js';
import { mizanPage } from './pages/mizan.js';
import { auditPage } from './pages/audit.js';
import { usersPage } from './pages/users.js';
import { banksPage } from './pages/banks.js';

const root = document.getElementById('app');

if (!root) {
  throw new Error('CCR application root element was not found.');
}

// ---------- Access ----------
//
// This only decides what to show. The API enforces every permission.

function permissions(role) {
  const admin = role === 'admin';
  // Platform administrators try the bank tools with demo data only.
  const platform = role === 'platform_admin';
  return {
    edit: admin || platform || role === 'analyst',
    archive: admin || platform,
    admin,
    audit: !platform,
    platform,
  };
}

const routes = {
  overview: { render: overviewPage },
  collaterals: {
    render: (ctx) => {
      const [first] = ctx.params;
      if (!first) return collateralsPage(ctx);
      if (first === 'import') return ctx.can.edit ? importPage(ctx) : notAllowed();
      return collateralDetailPage(ctx);
    },
  },
  loans: {
    render: (ctx) => {
      const [first] = ctx.params;
      if (!first) return loansPage(ctx);
      if (first === 'import') return ctx.can.edit ? loanImportPage(ctx) : notAllowed();
      return loanDetailPage(ctx);
    },
  },
  screening: { render: screeningPage },
  exposure: { render: exposurePage },
  mizan: { render: mizanPage },
  audit: { render: auditPage, allowed: (can) => can.audit },
  users: { render: usersPage, allowed: (can) => can.admin },
  banks: { render: banksPage, allowed: (can) => can.platform },
};

const notAllowed = () => emptyState(
  L('لا تملك صلاحية هذه الصفحة', 'You do not have access to this page'),
  t('error.forbidden'),
  linkButton(t('nav.overview'), '#/overview'),
);

// ---------- Preferences ----------

function applyPreferences() {
  const { lang, theme } = getState();
  setLanguage(lang);
  document.documentElement.dataset.theme = theme;
}

const preferenceButtons = () => {
  const theme = button(themeLabel(), () => {
    setTheme(getState().theme === 'dark' ? 'light' : 'dark');
    theme.textContent = themeLabel();
  });
  return [
    button(t('prefs.otherLanguage'), () => setLang(isArabic() ? 'en' : 'ar'), {
      lang: isArabic() ? 'en' : 'ar',
    }),
    theme,
  ];
};
const themeLabel = () =>
  t(getState().theme === 'dark' ? 'prefs.lightMode' : 'prefs.darkMode');

const brandMark = () =>
  svg('svg', { class: 'brand__mark', viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    svg('rect', { width: 24, height: 24, rx: 5, fill: '#101D2B' }),
    svg('path', {
      d: 'M5 13c2.2-1.8 4.3-1.8 7 0s4.8 1.8 7 0', fill: 'none',
      stroke: '#D4B77A', 'stroke-width': 2, 'stroke-linecap': 'round',
    }));

// ---------- Signed-out screens ----------

function authScreen({ title, subtitle, fields, submitLabel, busyLabel, onSubmit, message, content, footer }) {
  const controls = fields.map((spec) => [spec.name, createControl({ ...spec, required: true })]);
  const failure = h('div', { class: 'form-error', role: 'alert', hidden: !message }, message || '');
  const submit = h('button', { type: 'submit', class: 'btn btn--primary btn--block' }, submitLabel);

  return h('main', { class: 'auth' },
    h('div', { class: 'auth__brand' },
      h('div', { class: 'auth__logo' }, brandMark(), h('strong', {}, 'CCR')),
      h('div', {},
        h('p', { class: 'auth__tagline', dir: 'ltr', lang: 'en' }, t('app.tagline')),
        h('p', { class: 'auth__brand-note' }, t('login.brandNote')))),
    h('div', { class: 'auth__panel' },
      h('div', { class: 'auth__prefs' }, ...preferenceButtons()),
      h('form', {
        class: 'auth__card',
        onSubmit: async (event) => {
          event.preventDefault();
          failure.hidden = true;
          submit.disabled = true;
          submit.textContent = busyLabel;
          try {
            await onSubmit(Object.fromEntries(controls.map(([name, control]) => [name, control.read()])));
          } catch (error) {
            failure.textContent = error?.userMessage || errorMessage(error);
            failure.hidden = false;
            submit.disabled = false;
            submit.textContent = submitLabel;
          }
        },
      },
        h('p', { class: 'auth__product' }, t('app.name')),
        h('h1', {}, title),
        h('p', { class: 'auth__sub' }, subtitle),
        failure,
        content,
        ...controls.map(([, control]) => control.element),
        submit,
        footer)));
}

function loginScreen() {
  const reason = getState().authNotice;
  return authScreen({
    title: t('login.title'),
    subtitle: t('login.subtitle'),
    message: reason ? t('login.expired') : null,
    fields: [
      { name: 'email', type: 'email', label: t('login.email'), autocomplete: 'username', maxlength: 320 },
      { name: 'password', type: 'password', label: t('login.password'), autocomplete: 'current-password', maxlength: 256 },
    ],
    submitLabel: t('login.submit'),
    busyLabel: t('login.submitting'),
    onSubmit: async ({ email, password }) => {
      try {
        await signIn(email, password);
      } catch (error) {
        if (error?.detail === CODE_NEEDED) {
          root.replaceChildren(twoStep.codeScreen({ email, password }));
          return;
        }
        if (error?.detail === PASSWORD_EXPIRED) {
          error.userMessage = L('انتهت صلاحية كلمة المرور المؤقتة. اطلب واحدة جديدة من المدير.', PASSWORD_EXPIRED);
        } else if (error?.kind === 'unauthorized') error.userMessage = t('login.invalidCredentials');
        throw error;
      }
    },
    footer: h('p', { class: 'auth__note' }, t('login.authorizedOnly')),
  });
}

function passwordScreen({ forced }) {
  return authScreen({
    title: L('تغيير كلمة المرور', 'Change password'),
    subtitle: forced
      ? L('سجّلت الدخول بكلمة مرور مؤقتة. اختر كلمة مرور خاصة بك للمتابعة.', 'You signed in with a temporary password. Choose your own to continue.')
      : L('ستنتهي جلساتك على الأجهزة الأخرى.', 'You will be signed out on your other devices.'),
    fields: [
      { name: 'current', type: 'password', label: forced ? L('كلمة المرور المؤقتة', 'Temporary password') : L('كلمة المرور الحالية', 'Current password'), autocomplete: 'current-password', maxlength: 256 },
      { name: 'next', type: 'password', label: L('كلمة المرور الجديدة', 'New password'), autocomplete: 'new-password', minlength: 12, maxlength: 256, hint: L('12 حرفًا على الأقل.', 'At least 12 characters.') },
      { name: 'repeat', type: 'password', label: L('أعد كتابة كلمة المرور الجديدة', 'Repeat the new password'), autocomplete: 'new-password', maxlength: 256 },
    ],
    submitLabel: L('حفظ كلمة المرور', 'Save password'),
    busyLabel: L('جارٍ الحفظ…', 'Saving…'),
    onSubmit: async ({ current, next, repeat }) => {
      if (next !== repeat) {
        throw Object.assign(new Error('mismatch'), { userMessage: L('كلمتا المرور غير متطابقتين.', 'The new passwords do not match.') });
      }
      const token = await authApi.changePassword(current, next);
      changingPassword = false;
      await adoptToken(token);
      notify(L('تم تغيير كلمة المرور.', 'Password changed.'), 'success');
    },
    footer: h('div', { class: 'toolbar auth__note' },
      forced
        ? button(t('common.signOut'), signOut)
        : button(L('إلغاء', 'Cancel'), () => { changingPassword = false; render(); })),
  });
}

// ---------- Shell ----------

const PASSWORD_EXPIRED = 'This temporary password has expired. Ask your administrator for a new one.';
let changingPassword = false;
const twoStep = createTwoStep({ authScreen, redraw: () => render() });
let leaveCallbacks = [];
let activeSection = null;

function leavePage() {
  leaveCallbacks.forEach((callback) => callback());
  leaveCallbacks = [];
}

function navigation(can, current) {
  const groups = [
    [L('المحفظة', 'Portfolio'), ['overview', 'collaterals', 'loans']],
    [L('المخاطر المناخية', 'Climate risk'), ['screening', 'exposure', 'mizan']],
    [L('الحوكمة', 'Governance'), ['audit', 'users', 'banks']],
  ];
  return h('nav', { class: 'nav', 'aria-label': t('nav.primary') }, ...groups.map(([title, names]) => {
    const visible = names.filter((name) => !routes[name].allowed || routes[name].allowed(can));
    return visible.length ? h('div', { class: 'nav__group' },
      h('p', { class: 'nav__title' }, title),
      h('ul', { class: 'nav__list' }, ...visible.map((name) => h('li', {},
        h('a', { href: `#/${name}`, class: 'nav__link', dataset: { route: name }, 'aria-current': name === current ? 'page' : null }, t(`nav.${name}`)))))) : null;
  }));
}

/** A short status in the top bar while screening runs in the background. */
function screeningStatus() {
  const link = h('a', { class: 'run-status', href: '#/screening', hidden: true });
  const draw = ({ state, run }) => {
    link.hidden = !['running', 'waiting'].includes(state);
    if (!run) link.textContent = L('الفحص المناخي جارٍ', 'Screening in progress');
    else {
      const finished = run.counts.succeeded + run.counts.failed + run.counts.skipped;
      link.textContent = L(`الفحص: ${num(finished)} من ${num(run.total_count)}`, `Screening: ${num(finished)} of ${num(run.total_count)}`);
    }
  };
  draw(runnerState());
  return { link, stop: onRunner(draw) };
}

let stopStatus = null;

function shell(user, can) {
  const container = h('div', { class: 'app-shell' });
  const menu = button(icon('menu'), () => toggle(), { variant: 'secondary', 'aria-label': t('nav.openMenu'), 'aria-expanded': 'false' });
  menu.classList.add('topbar__menu');
  const toggle = (open = !container.classList.contains('is-nav-open')) => {
    container.classList.toggle('is-nav-open', open);
    menu.setAttribute('aria-expanded', String(open));
    menu.setAttribute('aria-label', t(open ? 'nav.closeMenu' : 'nav.openMenu'));
    if (open) container.querySelector('.nav__link')?.focus();
  };
  const account = h('details', { class: 'account' },
    // The title names the button on phones, where the text is hidden.
    h('summary', { title: L('الحساب', 'Account') },
      h('span', { class: 'avatar', 'aria-hidden': 'true' }, text(user.full_name).slice(0, 1).toUpperCase()),
      h('span', { class: 'user__text' },
        h('span', { class: 'user__name' }, user.full_name),
        h('span', { class: 'user__role' }, roleLabel(user.role)))),
    h('div', { class: 'account__menu' },
      h('p', {}, h('strong', {}, user.full_name), h('br'), h('span', { class: 'code' }, user.email), h('br'), roleLabel(user.role)),
      button(L('تغيير كلمة المرور', 'Change password'), () => { changingPassword = true; render(); }),
      user.mfa_available ? button(L('التحقق بخطوتين', 'Two-step sign-in'), twoStep.open) : null,
      button(t('common.signOut'), signOut)));

  container.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (account.open) { account.open = false; account.querySelector('summary').focus(); }
    if (container.classList.contains('is-nav-open')) { toggle(false); menu.focus(); }
  });
  container.addEventListener('click', (event) => {
    if (account.open && !account.contains(event.target)) account.open = false;
  });

  stopStatus?.();
  const status = screeningStatus();
  stopStatus = status.stop;

  container.append(
    h('a', { class: 'skip-link', href: '#main-content', onClick: (event) => { event.preventDefault(); document.getElementById('main-content').focus(); } }, t('a11y.skipToContent')),
    h('aside', { class: 'sidebar' },
      h('div', { class: 'brand' }, brandMark(), h('span', { class: 'brand__text' }, 'CCR', h('span', { class: 'brand__name' }, t('app.name')))),
      navigation(can, activeSection),
      h('div', { class: 'sidebar__footer' },
        h('span', { class: 'sidebar__label' }, t('shell.organization')),
        h('bdi', { class: 'sidebar__org' }, user.organization_name))),
    h('button', { type: 'button', class: 'sidebar-backdrop', 'aria-label': t('nav.closeMenu'), onClick: () => toggle(false) }),
    h('div', { class: 'workspace' },
      h('header', { class: 'topbar' }, menu, h('div', { class: 'topbar__spacer' }), status.link,
        h('div', { class: 'prefs' }, ...preferenceButtons()), account),
      h('main', { id: 'main-content', class: 'main', tabindex: '-1' })));
  return container;
}

function renderPage({ focus = false } = {}) {
  const { user } = getState();
  // Another screen is shown in place of the pages.
  if (!user || !root.querySelector('.app-shell')) return;

  leavePage();
  closeAllDialogs();
  const can = permissions(user.role);
  const { name, params } = currentRoute(routes);
  const route = routes[name];
  const main = document.getElementById('main-content');

  activeSection = name;
  root.querySelectorAll('.nav__link').forEach((link) => {
    if (link.dataset.route === name) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  root.querySelector('.app-shell').classList.remove('is-nav-open');
  document.title = `${t(`nav.${name}`)} | CCR`;

  main.replaceChildren(route.allowed && !route.allowed(can) ? notAllowed() : route.render({
    user, can, params, role: user.role, orgId: user.organization_id,
    onLeave: (callback) => leaveCallbacks.push(callback),
  }));

  if (focus) {
    window.scrollTo(0, 0);
    main.focus({ preventScroll: true });
  }
}

function render() {
  applyPreferences();
  leavePage();
  closeAllDialogs();

  const { user } = getState();
  const step = twoStep.screen(user);
  if (step) {
    root.replaceChildren(step);
  } else if (!user) {
    changingPassword = false;
    document.title = t('app.name');
    root.replaceChildren(loginScreen());
  } else if (user.must_change_password || changingPassword) {
    root.replaceChildren(passwordScreen({ forced: user.must_change_password }));
  } else {
    root.replaceChildren(shell(user, permissions(user.role)));
    renderPage();
  }
}

// ---------- Start ----------

// The server gives no answer yet. Nothing is lost, and CCR keeps trying.
const waitingScreen = (retry) =>
  h('div', { class: 'boot', role: 'status' },
    brandMark(),
    h('span', { class: 'spinner', 'aria-hidden': 'true' }),
    h('strong', {}, t('waiting.title')),
    h('p', {}, t('waiting.text')),
    h('div', { class: 'toolbar' },
      button(t('waiting.retry'), retry),
      button(t('common.signOut'), () => { signOut(); retry(); })));

async function initialize() {
  applyPreferences();

  // Another website could show CCR in a frame and trick people into clicking.
  if (window.top !== window.self) {
    root.replaceChildren(emptyState(
      L('افتح CCR في نافذة مستقلة', 'Open CCR in its own window'),
      L('حمايةً لحسابك، لا يمكن فتح CCR داخل صفحة أخرى.', 'To protect your account, CCR cannot be opened inside another page.'),
    ));
    return;
  }

  root.replaceChildren(h('div', { class: 'boot', role: 'status' }, brandMark(), t('common.loading')));

  let retry = null;
  await restoreSession({
    onWaiting: (next) => {
      const first = !retry;
      retry = next;
      if (first) root.replaceChildren(waitingScreen(() => retry()));
    },
  });
  render();

  let shownUser = getState().user;
  subscribe((state, changed) => {
    if (changed.includes('user') && state.user !== shownUser) {
      const signedOut = shownUser && !state.user;
      if (signedOut) {
        // Nothing of this account may remain for the next one.
        stopRunner();
        resetCollateralFilters();
        resetLoanFilters();
        if (!state.authNotice) window.history.replaceState(null, '', '#/overview');
      }
      shownUser = state.user;
      render();
    } else if (changed.includes('lang')) {
      render();
    } else if (changed.includes('theme')) {
      applyPreferences();
    }
  });

  startRouter(() => renderPage({ focus: true }));
}

initialize().catch((error) => {
  console.error('CCR application initialization failed:', error);
  root.replaceChildren(emptyState(
    L('تعذّر تشغيل المنصة', 'The platform could not start'),
    errorMessage(error),
    button(t('common.retry'), () => window.location.reload()),
  ));
});
