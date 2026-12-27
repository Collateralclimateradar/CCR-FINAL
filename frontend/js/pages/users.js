// CCR — User management for bank administrators.

import { userApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  badge, button, card, code, loadInto, notify, page, pageHeader, region, table,
} from '../ui/components.js';
import { confirmDialog, formDialog, showTemporaryPassword } from '../ui/dialog.js';
import { L, day, roleLabel } from '../ui/text.js';
import { t } from '../i18n/index.js';

const roles = () => ['viewer', 'analyst', 'admin'].map((role) => [role, roleLabel(role)]);
const ROLE_HINT = () => L(
  'المشاهد يطّلع فقط. المحلل يعدّل السجلات ويشغّل الفحص. المدير يدير المستخدمين والسياسة أيضًا.',
  'Viewers only read. Analysts edit records and run screening. Administrators also manage users and policy.',
);

export function usersPage(ctx) {
  const results = region();

  const add = () => formDialog({
    title: L('إضافة مستخدم', 'Add user'),
    submitLabel: L('إضافة مستخدم', 'Add user'),
    fields: [
      { name: 'full_name', label: L('الاسم الكامل', 'Full name'), required: true, maxlength: 200 },
      { name: 'email', label: t('login.email'), type: 'email', required: true, maxlength: 320 },
      { name: 'role', label: L('الدور', 'Role'), type: 'select', options: roles(), value: 'viewer', hint: ROLE_HINT(), wide: true },
    ],
    onSubmit: async (values) => {
      const created = await userApi.create(ctx.orgId, values);
      refresh();
      setTimeout(() => showTemporaryPassword(created));
    },
  });

  const edit = (user) => {
    const self = user.id === ctx.user.id;
    formDialog({
      title: L('تعديل المستخدم', 'Edit user'),
      submitLabel: L('حفظ التغييرات', 'Save changes'),
      fields: [
        { name: 'full_name', label: L('الاسم الكامل', 'Full name'), required: true, maxlength: 200, value: user.full_name },
        { name: 'role', label: L('الدور', 'Role'), type: 'select', options: roles(), value: user.role, disabled: self, hint: self ? L('لا يمكنك تغيير دورك.', 'You cannot change your own role.') : ROLE_HINT(), wide: true },
      ],
      onSubmit: async (values) => {
        await userApi.update(ctx.orgId, user.id, values);
        notify(L('تم حفظ التغييرات.', 'Changes saved.'), 'success');
        refresh();
      },
    });
  };

  const setActive = (user, isActive) => confirmDialog({
    title: isActive ? L('تفعيل الحساب؟', 'Activate this account?') : L('تعطيل الحساب؟', 'Deactivate this account?'),
    message: isActive
      ? L(`سيتمكن ${user.full_name} من تسجيل الدخول مجددًا.`, `${user.full_name} will be able to sign in again.`)
      : L(`ستنتهي جلسات ${user.full_name} فورًا ولن يتمكن من تسجيل الدخول.`, `${user.full_name} is signed out immediately and cannot sign in.`),
    confirmLabel: isActive ? L('تفعيل الحساب', 'Activate account') : L('تعطيل الحساب', 'Deactivate account'),
    danger: !isActive,
    onConfirm: async () => { await userApi.update(ctx.orgId, user.id, { is_active: isActive }); refresh(); },
  });

  const reset = (user) => confirmDialog({
    title: L('إعادة تعيين كلمة المرور؟', 'Reset this password?'),
    message: L(`ستنتهي جلسات ${user.full_name} وستظهر لك كلمة مرور مؤقتة جديدة.`, `${user.full_name} is signed out, and you get a new temporary password to pass on.`),
    confirmLabel: L('إعادة التعيين', 'Reset password'),
    onConfirm: async () => {
      const result = await userApi.resetPassword(ctx.orgId, user.id);
      refresh();
      setTimeout(() => showTemporaryPassword(result));
    },
  });

  const resetTwoStep = (user) => confirmDialog({
    title: L('إلغاء ربط الهاتف؟', 'Forget this phone?'),
    message: L(`استخدمه إذا فقد ${user.full_name} هاتفه وأكواد الاسترداد. تأكد من هويته أولًا. ستنتهي جلساته، ولا تتغير كلمة المرور.`, `Use this if ${user.full_name} lost their phone and recovery codes. Confirm who is asking first. They are signed out, and the password stays the same.`),
    confirmLabel: L('إلغاء ربط الهاتف', 'Forget the phone'),
    danger: true,
    onConfirm: async () => { await userApi.resetTwoStep(ctx.orgId, user.id); refresh(); },
  });

  const policy = region();
  if (ctx.user.mfa_available) {
    const refreshPolicy = loadInto(policy, () => userApi.policy(ctx.orgId), ({ require_two_step: required }) => h('div', { class: 'two-step' },
      h('p', {}, required
        ? L('مطلوب من جميع المستخدمين.', 'Required for all users.')
        : L('مطلوب من المديرين فقط. ويمكن لأي مستخدم تفعيله لحسابه.', 'Required for administrators only. Any user can turn it on for their own account.')),
      button(required ? L('اشتراطه على المديرين فقط', 'Require it for administrators only') : L('اشتراطه على الجميع', 'Require it for everyone'), () => confirmDialog({
        title: L('تغيير سياسة الدخول؟', 'Change the sign-in policy?'),
        message: required
          ? L('لن يُطلب التحقق بخطوتين من المحللين والمشاهدين الجدد. من فعّله يبقى عنده.', 'Analysts and viewers no longer have to set it up. It stays on for those who have it.')
          : L('من لم يفعّله لن يصل إلى بيانات المؤسسة حتى يُعدّ هاتفه.', 'Users who have not set it up cannot reach the data until they do.'),
        confirmLabel: L('تغيير السياسة', 'Change policy'),
        onConfirm: async () => {
          await userApi.setPolicy(ctx.orgId, !required);
          refreshPolicy();
        },
      }))));
  }

  const refresh = loadInto(results, () => userApi.list(ctx.orgId), (users) => table([
    { label: L('الاسم', 'Name'), cell: (user) => user.full_name },
    { label: t('login.email'), cell: (user) => code(user.email) },
    { label: L('الدور', 'Role'), cell: (user) => roleLabel(user.role) },
    {
      label: L('الحالة', 'Status'),
      cell: (user) => {
        if (!user.is_active) return badge(L('معطّل', 'Deactivated'), 'danger');
        return user.must_change_password ? badge(L('لم يغيّر كلمة المرور المؤقتة', 'Temporary password'), 'warning') : badge(L('نشط', 'Active'), 'success');
      },
    },
    ctx.user.mfa_available ? {
      label: L('التحقق بخطوتين', 'Two-step sign-in'),
      cell: (user) => (user.mfa_enabled ? badge(L('مفعّل', 'On'), 'success') : badge(L('غير مفعّل', 'Off'))),
    } : null,
    { label: L('أُضيف', 'Added'), cell: (user) => day(user.created_at) },
    {
      label: L('إجراءات', 'Actions'), actions: true,
      cell: (user) => h('div', { class: 'toolbar' },
        button(L('تعديل', 'Edit'), () => edit(user)),
        user.id === ctx.user.id ? null : [
          user.is_active ? button(L('إعادة تعيين كلمة المرور', 'Reset password'), () => reset(user)) : null,
          user.mfa_enabled ? button(L('هاتف مفقود', 'Lost phone'), () => resetTwoStep(user)) : null,
          button(user.is_active ? L('تعطيل', 'Deactivate') : L('تفعيل', 'Activate'), () => setActive(user, !user.is_active)),
        ]),
    },
  ].filter(Boolean), users, L('المستخدمون', 'Users'), { wide: true }));

  return page(
    pageHeader(L('المستخدمون', 'Users'), L('من يمكنه الدخول إلى بيانات مؤسستك وما الذي يمكنه فعله.', 'Who can access your institution’s data, and what they can do.'), [
      button(L('إضافة مستخدم', 'Add user'), add, { variant: 'primary' }),
    ]),
    card(L('حسابات المؤسسة', 'Accounts'), results),
    ctx.user.mfa_available ? card(L('التحقق بخطوتين', 'Two-step sign-in'), policy) : null,
  );
}
