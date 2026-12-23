// CCR — Import collateral from CSV or Excel: check first, then save.

import { collateralApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import {
  badge, busyButton, button, card, code, field, linkButton, loadInto, notice,
  page, pageHeader, region, saveFile, table,
} from '../ui/components.js';
import { L, importIssueLabel, num } from '../ui/text.js';

const COLUMNS = [
  'external_ref', 'owner_reference', 'property_type', 'description', 'country_code',
  'region', 'city', 'latitude', 'longitude', 'is_synthetic',
];
const EXAMPLE = [
  'COL-0001', 'OWN-0001', 'villa', 'Example row. Delete before importing.', 'AE',
  'Dubai', 'Dubai', '25.204800', '55.270800', 'true',
];
const SHOWN_ISSUES = 200;

function issueTable(issues) {
  if (!issues.length) return null;
  return [
    table([
      { label: L('الصف', 'Row'), num: true, cell: (issue) => num(issue.row_number) },
      { label: L('العمود', 'Column'), cell: (issue) => (issue.field ? code(issue.field) : '—') },
      {
        label: L('النوع', 'Type'),
        cell: (issue) => (issue.severity === 'error' ? badge(L('خطأ', 'Error'), 'danger') : badge(L('تنبيه', 'Warning'), 'warning')),
      },
      { label: L('المشكلة', 'Problem'), cell: importIssueLabel },
    ], issues.slice(0, SHOWN_ISSUES), L('مشكلات الملف', 'File problems')),
    issues.length > SHOWN_ISSUES
      ? h('p', { class: 'field__hint' }, L(`تظهر أول ${num(SHOWN_ISSUES)} من ${num(issues.length)} مشكلة.`, `Showing the first ${num(SHOWN_ISSUES)} of ${num(issues.length)} problems.`))
      : null,
  ];
}

export function importPage(ctx) {
  const outcome = region();
  const input = h('input', {
    id: 'ccr-import-file', type: 'file', class: 'input',
    accept: '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    onChange: () => outcome.replaceChildren(),
  });

  const template = () => saveFile({
    filename: 'ccr-collateral-template.csv',
    blob: new Blob([`\ufeff${COLUMNS.join(',')}\r\n${EXAMPLE.join(',')}\r\n`], { type: 'text/csv' }),
  });

  const save = (file) => loadInto(outcome, () => collateralApi.importExecute(ctx.orgId, file), (report) => {
    input.value = '';
    return card(L('نتيجة الاستيراد', 'Import result'), h('div', { class: 'stack' },
      notice(L(
        `تم استيراد ${num(report.imported_rows)} من ${num(report.total_rows)} صفًا. تم تخطي ${num(report.skipped_rows)}.`,
        `Imported ${num(report.imported_rows)} of ${num(report.total_rows)} rows. Skipped ${num(report.skipped_rows)}.`,
      ), report.skipped_rows ? 'warning' : 'success'),
      h('div', { class: 'toolbar' },
        linkButton(L('عرض الضمانات', 'View collateral'), '#/collaterals'),
        linkButton(L('فحص المحفظة مناخيًا', 'Screen the portfolio'), '#/screening', 'primary')),
      issueTable(report.issues)));
  });

  const check = () => {
    const [file] = input.files;
    if (!file) {
      outcome.replaceChildren(notice(L('اختر ملفًا أولًا.', 'Choose a file first.'), 'warning'));
      return;
    }
    loadInto(outcome, () => collateralApi.importPreview(ctx.orgId, file), (preview) =>
      card(L('نتيجة التحقق', 'Check result'), h('div', { class: 'stack' },
        notice(L(
          `${num(preview.valid_rows)} صفًا جاهزًا للاستيراد من أصل ${num(preview.total_rows)}، و${num(preview.invalid_rows)} بها أخطاء ولن تُستورد. لم يُحفظ شيء بعد.`,
          `${num(preview.valid_rows)} of ${num(preview.total_rows)} rows are ready. ${num(preview.invalid_rows)} have errors and will not be imported. Nothing is saved yet.`,
        ), preview.invalid_rows ? 'warning' : 'success'),
        h('div', { class: 'toolbar' },
          button(L(`استيراد ${num(preview.valid_rows)} صفًا`, `Import ${num(preview.valid_rows)} rows`), (event) => {
            // Saving replaces this card, so a second click is not possible.
            event.currentTarget.disabled = true;
            outcome.replaceChildren();
            save(file);
          }, { variant: 'primary', disabled: preview.valid_rows === 0 })),
        issueTable(preview.issues))));
  };

  return page(
    pageHeader(L('استيراد الضمانات', 'Import collateral'), L('حمّل ملف CSV أو Excel ‏(xlsx) حتى 10 ميجابايت و10,000 صف.', 'Upload a CSV or Excel (.xlsx) file of up to 10 MB and 10,000 rows.'), [
      linkButton(L('كل الضمانات', 'All collateral'), '#/collaterals'),
    ]),
    card(L('الملف', 'File'), h('div', { class: 'stack' },
      field(L('ملف الضمانات', 'Collateral file'), input, L(
        'الأعمدة المطلوبة: external_ref وproperty_type وis_synthetic. يقرأ النظام أول ورقة في ملف Excel.',
        'Required columns: external_ref, property_type and is_synthetic. For Excel, the first sheet is read.',
      )),
      h('div', { class: 'toolbar' },
        busyButton(L('التحقق من الملف', 'Check file'), check, { variant: 'primary' }),
        button(L('تنزيل النموذج', 'Download template'), template)))),
    outcome,
  );
}
