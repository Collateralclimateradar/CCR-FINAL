// CCR — Loan register, loan detail and collateral allocations.

import { collateralApi, loanApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { navigate } from '../core/router.js';
import {
  badge, button, card, debounce, emptyState, facts, linkButton, loadInto,
  notice, notify, page, pageHeader, pager, region, syntheticBadge, table,
} from '../ui/components.js';
import { FormError, confirmDialog, formDialog } from '../ui/dialog.js';
import {
  L, LOAN_STATUSES, dateTime, day, integrityLabel, loanStatusLabel, money, num, place, placeName,
} from '../ui/text.js';
import { guidanceCard } from '../ui/guidance.js';

const LIMIT = 50;
const filters = { q: '', status: '', offset: 0 };
export const resetLoanFilters = () => Object.assign(filters, { q: '', status: '', offset: 0 });

const ENDED = ['closed', 'paid_off'];
const statusBadge = (status) =>
  badge(loanStatusLabel(status), { active: 'info', defaulted: 'danger' }[status]);

function openLoanForm({ ctx, loan = null, onSaved }) {
  const statuses = LOAN_STATUSES.map((status) => [status, loanStatusLabel(status)]);
  formDialog({
    title: loan ? L('تعديل القرض', 'Edit loan') : L('إضافة قرض', 'Add loan'),
    submitLabel: loan ? L('حفظ التغييرات', 'Save changes') : L('إضافة قرض', 'Add loan'),
    fields: [
      { name: 'external_ref', label: L('مرجع القرض', 'Loan reference'), required: true, maxlength: 100, value: loan?.external_ref },
      { name: 'borrower_reference', label: L('مرجع المقترض', 'Borrower reference'), maxlength: 100, value: loan?.borrower_reference, hint: L('استخدم رمزًا داخليًا، وليس اسم العميل.', 'Use an internal code, not the customer’s name.') },
      { name: 'original_amount', label: L('المبلغ الأصلي', 'Original amount'), type: 'number', min: '0.01', step: '0.01', required: true, value: loan?.original_amount },
      { name: 'outstanding_balance', label: L('الرصيد القائم', 'Outstanding balance'), type: 'number', min: '0', step: '0.01', required: true, value: loan?.outstanding_balance },
      loan ? null : { name: 'currency', label: L('العملة', 'Currency'), required: true, pattern: '[A-Za-z]{3}', maxlength: 3, ltr: true, value: 'AED', hint: L('لا يمكن تغييرها لاحقًا.', 'This cannot be changed later.') },
      loan ? null : { name: 'origination_date', label: L('تاريخ المنح', 'Origination date'), type: 'date', required: true },
      { name: 'maturity_date', label: L('تاريخ الاستحقاق', 'Maturity date'), type: 'date', value: loan?.maturity_date },
      { name: 'status', label: L('الحالة', 'Status'), type: 'select', options: statuses, value: loan?.status || 'active' },
      loan ? null : { name: 'is_synthetic', type: 'checkbox', label: L('سجل اصطناعي للعرض التجريبي', 'Synthetic record for demonstration'), value: true, disabled: ctx.can.platform, hint: L('لا يمكن ربط قرض اصطناعي بضمان حقيقي.', 'A synthetic loan cannot be linked to real collateral.') },
    ].filter(Boolean),
    onSubmit: async (values) => {
      const saved = loan
        ? await loanApi.update(ctx.orgId, loan.id, { ...values, expected_updated_at: loan.updated_at })
        : await loanApi.create(ctx.orgId, { ...values, currency: values.currency.toUpperCase() });
      notify(loan ? L('تم حفظ التغييرات.', 'Changes saved.') : L('تمت إضافة القرض.', 'Loan added.'), 'success');
      onSaved(saved);
    },
  });
}

export function integrityContent(report) {
  if (!report.loan_count) {
    return emptyState(L('لا توجد قروض مسجلة', 'No loans recorded'), null);
  }
  if (!report.issues.length) {
    return notice(L(
      `القروض المفحوصة: ${num(report.loan_count)}. التخصيصات المفحوصة: ${num(report.allocation_count)}. لا توجد مشكلات.`,
      `Loans checked: ${num(report.loan_count)}. Allocations checked: ${num(report.allocation_count)}. No problems found.`,
    ), 'success');
  }
  return h('ul', { class: 'activity' }, ...report.issues.slice(0, 20).map((issue) =>
    h('li', { class: 'activity__item issue' },
      issue.severity === 'error' ? badge(L('خطأ', 'Error'), 'danger') : badge(L('تنبيه', 'Warning'), 'warning'),
      h('span', {},
        h('a', { class: 'code', href: `#/loans/${issue.loan_id}` }, issue.loan_reference),
        issue.collateral_reference ? [' / ', h('a', { class: 'code', href: `#/collaterals/${issue.collateral_id}` }, issue.collateral_reference)] : null,
        ': ', integrityLabel(issue)))),
  report.issues.length > 20 ? h('li', { class: 'activity__item' }, L(`و${num(report.issues.length - 20)} أخرى.`, `And ${num(report.issues.length - 20)} more.`)) : null);
}

export function loansPage(ctx) {
  const results = region();
  const integrity = region();
  const reload = () => { filters.offset = 0; refresh(); };

  const search = h('input', {
    type: 'search', class: 'input toolbar__search', value: filters.q, maxlength: 100,
    placeholder: L('مرجع القرض أو المقترض', 'Loan or borrower reference'),
    'aria-label': L('بحث في القروض', 'Search loans'),
    onInput: debounce(() => { filters.q = search.value.trim(); reload(); }),
  });
  const status = h('select', {
    class: 'input toolbar__select', 'aria-label': L('حالة القرض', 'Loan status'),
    onChange: () => { filters.status = status.value; reload(); },
  },
    h('option', { value: '' }, L('كل الحالات', 'All statuses')),
    ...LOAN_STATUSES.map((value) => h('option', { value, selected: value === filters.status }, loanStatusLabel(value))));

  const refresh = loadInto(results, () => loanApi.list(ctx.orgId, { limit: LIMIT, ...filters }), ({ items, total }) => {
    if (!items.length) {
      return filters.q || filters.status
        ? emptyState(L('لا توجد قروض مطابقة', 'No matching loans'), L('غيّر البحث أو الحالة.', 'Change the search or status.'))
        : emptyState(L('لا توجد قروض بعد', 'No loans yet'), ctx.can.edit ? L('أضف القروض من ملف، أو أضف قرضًا واربطه بضماناته.', 'Add the loans from a file, or add one loan and link its collateral.') : null);
    }
    return [
      table([
        { label: L('المرجع', 'Reference'), cell: (loan) => h('a', { class: 'code', href: `#/loans/${loan.id}` }, loan.external_ref) },
        { label: L('الحالة', 'Status'), cell: (loan) => h('div', { class: 'toolbar' }, statusBadge(loan.status), syntheticBadge(loan.is_synthetic)) },
        { label: L('الرصيد القائم', 'Outstanding balance'), num: true, cell: (loan) => money(loan.outstanding_balance, loan.currency) },
        { label: L('المخصص للضمانات', 'Allocated to collateral'), num: true, cell: (loan) => money(loan.allocated_amount, loan.currency) },
        { label: L('غير المخصص', 'Unallocated'), num: true, cell: (loan) => money(loan.unallocated_amount, loan.currency) },
        { label: L('الضمانات', 'Collateral'), num: true, cell: (loan) => num(loan.allocation_count) },
      ], items, L('سجل القروض', 'Loan register')),
      pager({ offset: filters.offset, limit: LIMIT, total, onChange: (offset) => { filters.offset = offset; refresh(); } }),
    ];
  });
  loadInto(integrity, () => loanApi.integrity(ctx.orgId), integrityContent);

  return page(
    pageHeader(L('القروض', 'Loans'), L('القروض وتخصيص تعرّضها على الضمانات العقارية.', 'Loans and how their exposure is allocated to real estate collateral.'), [
      ctx.can.edit ? linkButton(L('إضافة من ملف', 'Add from a file'), '#/loans/import') : null,
      ctx.can.edit ? button(L('إضافة قرض', 'Add loan'), () => openLoanForm({ ctx, onSaved: (loan) => navigate(`loans/${loan.id}`) }), { variant: 'primary' }) : null,
    ]),
    card(L('سجل القروض', 'Loan register'), [
      h('div', { class: 'toolbar filters no-print' }, search, status), results,
    ]),
    card(L('سلامة الربط بين القروض والضمانات', 'Loan and collateral integrity'), integrity),
  );
}

export function loanDetailPage(ctx) {
  const [loanId] = ctx.params;
  const container = region();

  const load = async () => {
    const [loan, allocations] = await Promise.all([
      loanApi.get(ctx.orgId, loanId),
      loanApi.allocations(ctx.orgId, loanId),
    ]);
    const collaterals = await Promise.all(
      allocations.map((allocation) => collateralApi.get(ctx.orgId, allocation.collateral_id)),
    );
    return { loan, allocations: allocations.map((allocation, index) => ({ ...allocation, collateral: collaterals[index] })) };
  };

  function linkCollateral(loan, reload) {
    const found = new Map();
    const search = debounce(async (input, list) => {
      const { items } = await collateralApi.list(ctx.orgId, { q: input.value.trim(), limit: 20 }).catch(() => ({ items: [] }));
      items.forEach((item) => found.set(item.external_ref, item));
      list.replaceChildren(...items.map((item) => h('option', { value: item.external_ref, label: place(item) })));
    }, 250);

    const dialog = formDialog({
      title: L('ربط ضمان بالقرض', 'Link collateral'),
      intro: L(`المتاح للتخصيص: ${money(loan.unallocated_amount, loan.currency)}`, `Available to allocate: ${money(loan.unallocated_amount, loan.currency)}`),
      submitLabel: L('ربط الضمان', 'Link collateral'),
      fields: [
        { name: 'reference', label: L('مرجع الضمان', 'Collateral reference'), required: true, suggestions: [], onInput: search, hint: L('اكتب للبحث، ثم اختر من القائمة.', 'Type to search, then choose from the list.') },
        { name: 'amount', label: L(`المبلغ (${loan.currency})`, `Amount (${loan.currency})`), type: 'number', min: '0.01', step: '0.01', required: true },
      ],
      onSubmit: async ({ reference, amount }) => {
        let item = found.get(reference);
        if (!item) {
          const { items } = await collateralApi.list(ctx.orgId, { q: reference, limit: 500 });
          item = items.find((entry) => entry.external_ref === reference);
        }
        if (!item) throw new FormError(L('لا يوجد ضمان نشط بهذا المرجع.', 'No active collateral has this reference.'));
        await loanApi.allocate(ctx.orgId, loanId, { collateral_id: item.id, allocated_exposure_amount: amount });
        notify(L('تم ربط الضمان.', 'Collateral linked.'), 'success');
        reload();
      },
    });
    const input = dialog.querySelector('input[name="reference"]');
    search(input, document.getElementById(input.getAttribute('list')));
  }

  const changeAmount = (loan, allocation, reload) => formDialog({
    title: L(`تعديل تخصيص ${allocation.collateral.external_ref}`, `Change allocation for ${allocation.collateral.external_ref}`),
    submitLabel: L('حفظ التغييرات', 'Save changes'),
    fields: [{ name: 'amount', label: L(`المبلغ (${loan.currency})`, `Amount (${loan.currency})`), type: 'number', min: '0.01', step: '0.01', required: true, value: allocation.allocated_exposure_amount }],
    onSubmit: async ({ amount }) => {
      await loanApi.changeAllocation(ctx.orgId, loanId, allocation.id, amount);
      notify(L('تم حفظ التغييرات.', 'Changes saved.'), 'success');
      reload();
    },
  });

  const release = (allocation, reload) => confirmDialog({
    title: L('إزالة التخصيص؟', 'Release this allocation?'),
    message: L(`لن يبقى ${allocation.collateral.external_ref} ضامنًا لهذا القرض. يُحفظ التغيير في سجل التدقيق.`, `${allocation.collateral.external_ref} will no longer secure this loan. The change is kept in the audit log.`),
    confirmLabel: L('إزالة التخصيص', 'Release allocation'), danger: true,
    onConfirm: async () => {
      await loanApi.releaseAllocation(ctx.orgId, loanId, allocation.id);
      notify(L('تمت إزالة التخصيص.', 'Allocation released.'), 'success');
      reload();
    },
  });

  loadInto(container, load, ({ loan, allocations }, reload) => {
    const ended = ENDED.includes(loan.status);
    const canAllocate = ctx.can.edit && !ended;
    return [
      pageHeader(loan.external_ref, loan.borrower_reference ? L(`المقترض ${loan.borrower_reference}`, `Borrower ${loan.borrower_reference}`) : null, [
        ctx.can.edit && (!ended || ctx.can.admin) ? button(L('تعديل', 'Edit'), () => openLoanForm({ ctx, loan, onSaved: reload })) : null,
        canAllocate ? button(L('ربط ضمان', 'Link collateral'), () => linkCollateral(loan, reload), { variant: 'primary', disabled: Number(loan.unallocated_amount) <= 0 }) : null,
      ], [L('كل القروض', 'All loans'), '#/loans']),
      guidanceCard(ctx, 'loans', loan.id),
      card(L('بيانات القرض', 'Loan'), facts([
        [L('الحالة', 'Status'), h('div', { class: 'toolbar' }, statusBadge(loan.status), syntheticBadge(loan.is_synthetic))],
        [L('المبلغ الأصلي', 'Original amount'), money(loan.original_amount, loan.currency)],
        [L('الرصيد القائم', 'Outstanding balance'), money(loan.outstanding_balance, loan.currency)],
        [L('المخصص للضمانات', 'Allocated to collateral'), money(loan.allocated_amount, loan.currency)],
        [L('غير المخصص', 'Unallocated'), money(loan.unallocated_amount, loan.currency)],
        [L('تاريخ المنح', 'Originated'), day(loan.origination_date)],
        [L('تاريخ الاستحقاق', 'Matures'), day(loan.maturity_date)],
        [L('آخر تعديل', 'Last changed'), dateTime(loan.updated_at)],
      ])),
      card(L('الضمانات المرتبطة', 'Linked collateral'), allocations.length
        ? table([
          { label: L('الضمان', 'Collateral'), cell: (row) => h('a', { class: 'code', href: `#/collaterals/${row.collateral_id}` }, row.collateral.external_ref) },
          { label: L('المدينة', 'City'), cell: (row) => placeName(row.collateral.city) },
          { label: L('التعرّض المخصص', 'Allocated exposure'), num: true, cell: (row) => money(row.allocated_exposure_amount, loan.currency) },
          ...(canAllocate ? [{
            label: L('إجراءات', 'Actions'), actions: true,
            cell: (row) => h('div', { class: 'toolbar' },
              button(L('تعديل', 'Edit'), () => changeAmount(loan, row, reload)),
              button(L('إزالة', 'Release'), () => release(row, reload))),
          }] : []),
        ], allocations, L('الضمانات المرتبطة', 'Linked collateral'))
        : emptyState(L('لا يوجد ضمان مرتبط', 'No linked collateral'), canAllocate ? L('اربط ضمانًا ليدخل القرض في تحليل التعرّض المناخي.', 'Link collateral to include this loan in climate exposure.') : null)),
    ];
  });
  return page(container);
}
