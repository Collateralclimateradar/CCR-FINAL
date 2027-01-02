// CCR — Add many loans from one file: check it, then save it.

import { loanApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  button, card, field, linkButton, loadInto, notice, page, pageHeader, region, saveFile, table,
} from '../ui/components.js';
import { L, currencyName, demoOnlyNote, loanFieldLabel, money, num } from '../ui/text.js';
import { issueTable } from './import.js';

const REQUIRED = ['external_ref', 'original_amount', 'outstanding_balance', 'currency', 'origination_date'];
const FIELDS = [...REQUIRED, 'maturity_date', 'status', 'borrower_reference', 'collateral_ref'];
const TEMPLATE = [
  ['loan_reference', 'original_amount', 'outstanding_balance', 'currency', 'origination_date', 'maturity_date', 'status', 'borrower_reference', 'collateral_reference'],
  ['LOAN-0001', '1000000.00', '750000.00', 'AED', '2024-01-31', '2044-01-31', 'active', 'CUST-0001', ''],
];

export function loanImportPage(ctx) {
  const outcome = region();
  const kind = h('select', { class: 'input', id: 'ccr-loan-kind', onChange: () => check() },
    ctx.can.platform ? null : h('option', { value: '' }, L('اختر', 'Choose')),
    ctx.can.platform ? null : h('option', { value: 'real' }, L('بيانات حقيقية', 'Real data')),
    h('option', { value: 'demo' }, L('بيانات تجريبية', 'Demo data')));
  const input = h('input', {
    id: 'ccr-loan-file', type: 'file', class: 'input',
    accept: '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    onChange: () => check(),
  });

  /** Every request draws in its own region, so a late answer cannot replace a newer one. */
  const show = (load, draw) => {
    const target = region();
    outcome.replaceChildren(target);
    loadInto(target, load, draw);
  };

  const check = (columns) => {
    const [file] = input.files;
    if (!file) { outcome.replaceChildren(); return; }
    if (!kind.value) {
      outcome.replaceChildren(notice(L('حدد هل البيانات حقيقية أم تجريبية.', 'Say whether the data is real or for a demo.'), 'warning'));
      return;
    }
    const upload = { file, isSynthetic: kind.value === 'demo', columns };
    show(() => loanApi.importPreview(ctx.orgId, upload), (report) => drawCheck(upload, report));
  };

  function drawCheck(upload, report) {
    if (report.missing.length) {
      return card(L('نتيجة قراءة الملف', 'File check'), h('div', { class: 'stack' },
        notice(L('لم نتعرف على بعض الأعمدة. اختر العمود الصحيح لكل معلومة.', 'Some columns were not recognized. Choose the right column for each detail.'), 'warning'),
        columnChoice(report)));
    }
    return card(L('نتيجة قراءة الملف', 'File check'), h('div', { class: 'stack' },
      notice(L(
        `القروض الجاهزة للإضافة: ${num(report.valid_rows)} من ${num(report.total_rows)}. الصفوف التي بها أخطاء ولن تُضاف: ${num(report.invalid_rows)}. لم يُحفظ شيء بعد.`,
        `Loans ready to add: ${num(report.valid_rows)} of ${num(report.total_rows)}. Rows with errors that will not be added: ${num(report.invalid_rows)}. Nothing is saved yet.`,
      ), report.invalid_rows ? 'warning' : 'success'),
      totals(report),
      h('div', { class: 'toolbar' }, button(L(`إضافة القروض (${num(report.valid_rows)})`, `Add the loans (${num(report.valid_rows)})`), (event) => {
        // Saving replaces this card, so a second click is not possible.
        event.currentTarget.disabled = true;
        save({ ...upload, columns: report.columns });
      }, { variant: 'primary', disabled: !report.valid_rows })),
      h('details', { class: 'disclosure' },
        h('summary', {}, L('مراجعة الأعمدة', 'Review the columns')), columnChoice(report)),
      issueTable(report.issues, loanFieldLabel)));
  }

  const totals = (report) => (report.valid_rows ? [
    table([
      { label: L('العملة', 'Currency'), cell: (total) => currencyName(total.currency) },
      { label: L('القروض', 'Loans'), num: true, cell: (total) => num(total.loans) },
      { label: L('الرصيد القائم', 'Outstanding balance'), num: true, cell: (total) => money(total.outstanding_balance, total.currency) },
    ], report.totals, L('إجمالي القروض الجاهزة', 'Total of the loans that are ready')),
    h('p', { class: 'field__hint' }, L(
      `قروض ستُربط بضماناتها: ${num(report.linked_rows)}.`, `Loans that will be linked to their collateral: ${num(report.linked_rows)}.`,
    )),
  ] : null);

  function columnChoice(report) {
    const failure = h('div', { class: 'form-error', role: 'alert', hidden: true });
    const controls = FIELDS.map((name) => [name, h('select', { class: 'input', id: `ccr-loan-column-${name}` },
      h('option', { value: '' }, REQUIRED.includes(name) ? L('اختر العمود', 'Choose the column') : L('غير موجود في الملف', 'Not in the file')),
      ...report.header.map((title, index) => (title
        ? h('option', { value: String(index), selected: report.columns[name] === index }, title) : null)))]);
    const apply = () => {
      const chosen = controls.filter(([, control]) => control.value);
      const empty = controls.find(([name, control]) => REQUIRED.includes(name) && !control.value);
      const repeated = chosen.find(([, control], index) => chosen.findIndex(([, other]) => other.value === control.value) !== index);
      if (empty || repeated) {
        failure.textContent = empty
          ? L(`اختر عمود: ${loanFieldLabel(empty[0])}.`, `Choose the column for: ${loanFieldLabel(empty[0])}.`)
          : L(`العمود المختار لـ«${loanFieldLabel(repeated[0])}» مستخدم لمعلومة أخرى.`, `The column chosen for “${loanFieldLabel(repeated[0])}” is used for another detail.`);
        failure.hidden = false;
        (empty || repeated)[1].focus();
        return;
      }
      check(Object.fromEntries(chosen.map(([name, control]) => [name, Number(control.value)])));
    };
    return h('div', { class: 'stack' },
      h('div', { class: 'form-grid' }, ...controls.map(([name, control]) => field(loanFieldLabel(name), control))),
      failure,
      h('div', { class: 'toolbar' }, button(L('تأكيد الأعمدة', 'Confirm the columns'), apply)));
  }

  const save = (upload) => show(() => loanApi.importExecute(ctx.orgId, upload), (report) => {
    input.value = '';
    return card(L('نتيجة الإضافة', 'Result'), h('div', { class: 'stack' },
      notice(L(
        `القروض التي أُضيفت: ${num(report.valid_rows)} من ${num(report.total_rows)}. المربوطة بضماناتها: ${num(report.linked_rows)}.`,
        `Loans added: ${num(report.valid_rows)} of ${num(report.total_rows)}. Linked to their collateral: ${num(report.linked_rows)}.`,
      ), report.invalid_rows ? 'warning' : 'success'),
      h('div', { class: 'toolbar' }, linkButton(L('عرض القروض', 'View the loans'), '#/loans')),
      issueTable(report.issues, loanFieldLabel)));
  });

  const template = () => saveFile({
    filename: 'ccr-loans-template.csv',
    blob: new Blob([`\ufeff${TEMPLATE.map((row) => row.join(',')).join('\r\n')}\r\n`], { type: 'text/csv' }),
  });

  return page(
    pageHeader(L('إضافة قروض من ملف', 'Add loans from a file'), L('ارفع ملف القروض: Excel ‏(xlsx) أو CSV، حتى 10 ميجابايت و10,000 صف.', 'Upload the loan file: Excel (.xlsx) or CSV, up to 10 MB and 10,000 rows.'), [], [L('كل القروض', 'All loans'), '#/loans']),
    ctx.can.platform ? notice(demoOnlyNote()) : null,
    card(L('الملف', 'File'), h('div', { class: 'stack' },
      h('div', { class: 'form-grid' },
        field(L('هل بيانات الملف حقيقية أم تجريبية؟', 'Is the data in this file real or for a demo?'), kind),
        field(L('ملف القروض', 'Loan file'), input, L('صف واحد لكل قرض. لا تُرسل البيانات إلى الذكاء الاصطناعي.', 'One row for each loan. The data is not sent to the AI.'))),
      h('p', { class: 'field__hint' }, L(
        'إذا كان في الملف عمود لمرجع الضمان، يُربط كل قرض بعقاره بكامل رصيده القائم. استورد الضمانات أولًا. وإذا كان للقرض أكثر من عقار، فاترك العمود فارغًا واربطه من صفحة القرض.',
        'If the file has a collateral reference column, each loan is linked to its property with its whole outstanding balance. Import the collateral first. If a loan has more than one property, leave the cell empty and link them on the page of the loan.',
      )),
      h('div', { class: 'toolbar' }, button(L('تنزيل نموذج', 'Download template'), template)))),
    outcome,
  );
}
