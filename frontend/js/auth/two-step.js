// CCR — Two-step sign-in: the code at sign-in, and setting up the phone.
//
// The codes come from any authenticator app. The QR picture is made by the CCR
// server, so the secret is not sent to another company.

import { authApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { getState, setState } from '../core/store.js';
import { t } from '../i18n/index.js';
import { button, notify } from '../ui/components.js';
import { L, num } from '../ui/text.js';
import { adoptToken, signIn, signOut } from './auth.js';

export const CODE_NEEDED = 'Enter the code from your authenticator app.';
const WRONG_CODE = 'The code is incorrect or was already used.';

const codeField = (hint) => ({
  name: 'code', label: L('الكود', 'Code'), autocomplete: 'one-time-code', maxlength: 32, ltr: true, hint,
});
const passwordField = () => ({
  name: 'password', type: 'password', label: L('كلمة المرور الحالية', 'Current password'), autocomplete: 'current-password', maxlength: 256,
});

async function copy(value, status) {
  try {
    await navigator.clipboard.writeText(value);
    status.textContent = L('تم النسخ', 'Copied');
  } catch {
    status.textContent = L('تعذّر النسخ. انسخها يدويًا.', 'Copy failed. Select and copy it manually.');
  }
}

/** authScreen builds a page with a form. redraw shows the current page again. */
export function createTwoStep({ authScreen, redraw }) {
  let open = false;
  // The secret for the phone, and later the recovery codes. Never stored.
  let phone = null;
  let recoveryCodes = null;

  const close = () => { open = false; phone = null; redraw(); };

  /** After the password, when the account has a second step. */
  const codeScreen = ({ email, password }) => authScreen({
    title: L('كود التحقق', 'Verification code'),
    subtitle: L('افتح تطبيق المصادقة على هاتفك واكتب الكود المكوّن من 6 أرقام.', 'Open the authenticator app on your phone and enter the 6-digit code.'),
    fields: [codeField(L('هاتفك ليس معك؟ اكتب أحد أكواد الاسترداد.', 'No phone? Enter one of your recovery codes.'))],
    submitLabel: t('login.submit'),
    busyLabel: t('login.submitting'),
    onSubmit: async ({ code }) => {
      try {
        await signIn(email, password, code);
      } catch (error) {
        if (error?.kind === 'unauthorized') {
          error.userMessage = error.detail === WRONG_CODE
            ? L('الكود غير صحيح أو سبق استخدامه. انتظر الكود التالي ثم حاول.', 'The code is incorrect or was already used. Wait for the next code and try again.')
            : t('login.invalidCredentials');
        }
        throw error;
      }
    },
    footer: h('div', { class: 'toolbar auth__note' }, button(L('رجوع', 'Back'), redraw)),
  });

  const leave = (forced) => h('div', { class: 'toolbar auth__note' },
    forced ? button(t('common.signOut'), signOut) : button(L('إلغاء', 'Cancel'), close));

  const passwordScreen = (forced) => authScreen({
    title: L('التحقق بخطوتين', 'Two-step sign-in'),
    subtitle: forced
      ? L('حسابك يحتاج إلى خطوة ثانية عند الدخول: كود من تطبيق مصادقة على هاتفك. اكتب كلمة المرور لبدء الإعداد.', 'Your account needs a second step at sign-in: a code from an authenticator app on your phone. Enter your password to set it up.')
      : L('بعد كلمة المرور، سيطلب CCR كودًا من تطبيق مصادقة على هاتفك. ستنتهي جلساتك على الأجهزة الأخرى.', 'After your password, CCR will ask for a code from an authenticator app on your phone. You will be signed out on your other devices.'),
    fields: [passwordField()],
    submitLabel: L('متابعة', 'Continue'),
    busyLabel: L('جارٍ التحضير…', 'Preparing…'),
    onSubmit: async ({ password }) => {
      const result = await authApi.setUpTwoStep(password);
      if (!getState().user) return;
      phone = result;
      redraw();
    },
    footer: leave(forced),
  });

  const phoneScreen = (forced) => {
    const copied = h('span', { role: 'status' });
    return authScreen({
      title: L('أضف CCR إلى هاتفك', 'Add CCR to your phone'),
      subtitle: L('افتح تطبيق مصادقة، مثل Google Authenticator أو Microsoft Authenticator، وصوّر المربع.', 'Open an authenticator app, such as Google Authenticator or Microsoft Authenticator, and scan the square.'),
      content: h('div', { class: 'two-step' },
        h('img', { class: 'two-step__qr', src: phone.qr, width: 200, height: 200, alt: L('رمز QR لتطبيق المصادقة', 'QR code for the authenticator app') }),
        h('p', {}, h('a', { href: phone.uri }, L('التطبيق على هذا الجهاز؟ افتحه من هنا', 'App on this device? Open it here'))),
        h('p', { class: 'field__hint' }, L('أو اكتب هذا المفتاح في التطبيق:', 'Or type this key into the app:')),
        h('p', {}, h('span', { class: 'code', dataset: { testid: 'two-step-secret' } }, phone.secret)),
        h('div', { class: 'toolbar' }, button(L('نسخ المفتاح', 'Copy key'), () => copy(phone.secret, copied)), copied)),
      fields: [codeField(L('الكود الذي يظهر في التطبيق الآن.', 'The code that the app shows now.'))],
      submitLabel: L('تفعيل', 'Turn on'),
      busyLabel: L('جارٍ التحقق…', 'Checking…'),
      onSubmit: async ({ code }) => {
        const result = await authApi.enableTwoStep(code);
        // Kept until the user has saved them, even if loading the account fails.
        recoveryCodes = result.recovery_codes;
        open = false;
        phone = null;
        redraw();
        await adoptToken(result).catch(() => {});
      },
      footer: leave(forced),
    });
  };

  const recoveryScreen = () => {
    const copied = h('span', { role: 'status' });
    return authScreen({
      title: L('احفظ أكواد الاسترداد', 'Save your recovery codes'),
      subtitle: L('كل كود يُدخلك مرة واحدة إذا فقدت هاتفك. لن تظهر مرة أخرى، فاحفظها في مكان آمن بعيدًا عن هاتفك.', 'Each code signs you in once if you lose your phone. They will not be shown again, so keep them somewhere safe and not on that phone.'),
      content: h('div', { class: 'two-step' },
        h('ul', { class: 'two-step__codes', dataset: { testid: 'recovery-codes' } }, ...recoveryCodes.map((code) => h('li', { class: 'code' }, code))),
        h('div', { class: 'toolbar' }, button(L('نسخ الأكواد', 'Copy codes'), () => copy(recoveryCodes.join('\n'), copied)), copied)),
      fields: [],
      submitLabel: L('حفظتها', 'I saved them'),
      busyLabel: t('common.loading'),
      onSubmit: async () => {
        recoveryCodes = null;
        redraw();
        notify(L('تم تفعيل التحقق بخطوتين.', 'Two-step sign-in is on.'), 'success');
      },
    });
  };

  const disableScreen = (user) => authScreen({
    title: L('التحقق بخطوتين مفعّل', 'Two-step sign-in is on'),
    subtitle: L(`أكواد الاسترداد المتبقية: ${num(user.recovery_codes_left)}. لنقل الحساب إلى هاتف جديد أو للحصول على أكواد جديدة، أوقفه ثم فعّله من جديد.`, `Recovery codes left: ${num(user.recovery_codes_left)}. To move to a new phone or get new codes, turn it off and set it up again.`),
    fields: [passwordField(), codeField(L('من التطبيق، أو أحد أكواد الاسترداد.', 'From the app, or a recovery code.'))],
    submitLabel: L('إيقاف وإعادة الإعداد', 'Turn off and set up again'),
    busyLabel: L('جارٍ الإيقاف…', 'Turning off…'),
    onSubmit: async ({ password, code }) => {
      await authApi.disableTwoStep(password, code);
      setState({ user: await authApi.me() });
    },
    footer: leave(false),
  });

  return {
    codeScreen,
    open: () => { open = true; redraw(); },
    /** The page that must be shown now, or null. */
    screen(user) {
      if (recoveryCodes) return recoveryScreen();
      if (!user) { open = false; phone = null; return null; }
      if (user.must_change_password) return null;
      const forced = Boolean(user.mfa_setup_required);
      if (!forced && !open) return null;
      if (user.mfa_enabled) return disableScreen(user);
      return phone ? phoneScreen(forced) : passwordScreen(forced);
    },
  };
}
