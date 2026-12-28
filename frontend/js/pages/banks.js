// CCR — Bank onboarding for CCR platform administrators.

import { platformApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  badge, button, card, loadInto, notify, page, pageHeader, region, table,
} from '../ui/components.js';
import { confirmDialog, formDialog, showTemporaryPassword } from '../ui/dialog.js';
import { L, day, num } from '../ui/text.js';

export function banksPage(ctx) {
  const results = region();
  const email = L('بريد المدير الإلكتروني', 'Administrator email');
  const name = L('اسم المدير', 'Administrator name');

  const onboard = () => formDialog({
    title: L('إضافة بنك', 'Add bank'),
    intro: L('يُنشأ البنك مع مديره الأول، الذي يضيف بقية المستخدمين.', 'This creates the bank with its first administrator, who then adds the other users.'),
    submitLabel: L('إضافة بنك', 'Add bank'),
    fields: [
      { name: 'name', label: L('اسم البنك', 'Bank name'), required: true, maxlength: 200, wide: true },
      { name: 'admin_full_name', label: name, required: true, maxlength: 200 },
      { name: 'admin_email', label: email, type: 'email', required: true, maxlength: 320 },
    ],
    onSubmit: async (values) => {
      const { admin } = await platformApi.onboard(values);
      refresh();
      setTimeout(() => showTemporaryPassword(admin));
    },
  });

  const addAdmin = (bank) => formDialog({
    title: L(`إضافة مدير إلى ${bank.name}`, `Add administrator to ${bank.name}`),
    intro: L('استخدمه عندما يفقد البنك الوصول إلى حساباته. يظهر الإجراء في سجل تدقيق البنك.', 'Use this when a bank has lost access to its accounts. The bank sees it in its audit log.'),
    submitLabel: L('إضافة مدير', 'Add administrator'),
    fields: [
      { name: 'full_name', label: name, required: true, maxlength: 200 },
      { name: 'email', label: email, type: 'email', required: true, maxlength: 320 },
    ],
    onSubmit: async (values) => {
      const admin = await platformApi.addAdmin(bank.id, values);
      refresh();
      setTimeout(() => showTemporaryPassword(admin));
    },
  });

  const renewPassword = (bank) => formDialog({
    title: L(`كلمة مرور مؤقتة جديدة لمدير في ${bank.name}`, `New temporary password for an administrator of ${bank.name}`),
    intro: L('لمدير لم يختر كلمة مروره بعد وانتهت المؤقتة. لا يعمل مع مدير لديه كلمة مرور خاصة به.', 'For an administrator whose temporary password expired before they chose their own. It does not work for an administrator who already has their own password.'),
    submitLabel: L('إصدار كلمة مرور', 'Issue password'),
    fields: [{ name: 'email', label: email, type: 'email', required: true, maxlength: 320, wide: true }],
    onSubmit: async (values) => {
      const admin = await platformApi.renewAdminPassword(bank.id, values);
      setTimeout(() => showTemporaryPassword(admin));
    },
  });

  const resetAdmin = (bank) => formDialog({
    title: L(`هاتف مفقود لمدير في ${bank.name}`, `Lost phone of an administrator of ${bank.name}`),
    intro: L('تأكد أولًا من هوية الشخص عبر قناة تعرفها. ستنتهي جلساته ويُعدّ هاتفًا جديدًا عند الدخول. كلمة المرور لا تتغير، ويظهر الإجراء في سجل تدقيق البنك.', 'First confirm who is asking, through a channel you already know. They are signed out and set up a new phone at the next sign-in. The password stays the same, and the bank sees this in its audit log.'),
    submitLabel: L('إلغاء ربط الهاتف', 'Forget the phone'),
    fields: [{ name: 'email', label: email, type: 'email', required: true, maxlength: 320, wide: true }],
    onSubmit: async (values) => {
      await platformApi.resetAdminTwoStep(bank.id, values);
      notify(L('أُلغي ربط الهاتف.', 'The phone was forgotten.'), 'success');
    },
  });

  const setActive = (bank) => confirmDialog({
    title: bank.is_active ? L(`إيقاف ${bank.name}؟`, `Suspend ${bank.name}?`) : L(`إعادة تفعيل ${bank.name}؟`, `Reactivate ${bank.name}?`),
    message: bank.is_active
      ? L('ينتهي وصول كل مستخدميه فورًا. تبقى بياناته محفوظة.', 'All of its users lose access immediately. Its data is kept.')
      : L('يستعيد مستخدموه النشطون الوصول.', 'Its active users regain access.'),
    confirmLabel: bank.is_active ? L('إيقاف البنك', 'Suspend bank') : L('إعادة التفعيل', 'Reactivate bank'),
    danger: bank.is_active,
    onConfirm: async () => { await platformApi.setActive(bank.id, !bank.is_active); refresh(); },
  });

  const refresh = loadInto(results, () => platformApi.banks(), (banks) => table([
    { label: L('الاسم', 'Name'), cell: (bank) => bank.name },
    {
      label: L('الحالة', 'Status'),
      cell: (bank) => {
        if (bank.is_internal) return badge(L('داخلي', 'Internal'), 'info');
        return bank.is_active ? badge(L('نشط', 'Active'), 'success') : badge(L('موقوف', 'Suspended'), 'danger');
      },
    },
    { label: L('المستخدمون النشطون', 'Active users'), num: true, cell: (bank) => num(bank.active_user_count) },
    { label: L('أُضيف', 'Added'), cell: (bank) => day(bank.created_at) },
    {
      label: L('إجراءات', 'Actions'), actions: true,
      cell: (bank) => (bank.is_internal ? '—' : h('div', { class: 'toolbar' },
        button(L('إضافة مدير', 'Add administrator'), () => addAdmin(bank)),
        button(L('كلمة مرور جديدة', 'New password'), () => renewPassword(bank)),
        ctx.user.mfa_available ? button(L('هاتف مفقود', 'Lost phone'), () => resetAdmin(bank)) : null,
        button(bank.is_active ? L('إيقاف', 'Suspend') : L('إعادة التفعيل', 'Reactivate'), () => setActive(bank)))),
    },
  ], banks, L('البنوك', 'Banks'), { wide: true }));

  return page(
    pageHeader(L('البنوك', 'Banks'), L('المؤسسات التي تستخدم CCR. لا تتيح هذه الصفحة الاطلاع على محافظها.', 'Institutions that use CCR. This page gives no access to their portfolios.'), [
      button(L('إضافة بنك', 'Add bank'), onboard, { variant: 'primary' }),
    ]),
    card(L('المؤسسات', 'Institutions'), results),
  );
}
