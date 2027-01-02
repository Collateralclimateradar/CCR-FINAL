// CCR — Import a bank's collateral file: understand it, check it, then save it.

import { collateralApi, screeningApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { navigate } from '../core/router.js';
import { continueRun } from '../services/screening-runner.js';
import {
  badge, busyButton, button, card, field, linkButton, loadInto, notice, page,
  pageHeader, region, saveFile, table,
} from '../ui/components.js';
import {
  L, PROPERTY_TYPES, demoOnlyNote, importFieldLabel, importIssueLabel, num, propertyLabel,
} from '../ui/text.js';
import { importHelp } from '../ui/guidance.js';

const TEMPLATE_COLUMNS = [
  'external_ref', 'owner_reference', 'property_type', 'description', 'country_code',
  'region', 'city', 'latitude', 'longitude', 'is_synthetic',
  'value_amount', 'value_date', 'value_currency', 'storm_surge_zone', 'rainfall_flood_zone',
];
const EXAMPLE = [
  'COL-0001', 'OWN-0001', 'villa', 'Example row. Delete before importing.', 'AE',
  'Dubai', 'Dubai', '25.204800', '55.270800', 'true',
  '3000000', '2026-09-01', 'AED', '3', '2',
];
const FIELDS = [
  'external_ref', 'property_type', 'region', 'city', 'latitude', 'longitude',
  'coordinates', 'country_code', 'owner_reference', 'description', 'collateral_kind', 'is_synthetic',
  'value_amount', 'value_date', 'value_currency', 'storm_surge_zone', 'rainfall_flood_zone',
];
const COORDINATES = ['latitude', 'longitude'];
const SHOWN_ISSUES = 200;
const NOT_IN_FILE = 'none';

export function issueTable(issues, fieldLabel = importFieldLabel) {
  if (!issues.length) return null;
  return [
    table([
      { label: L('الصف', 'Row'), num: true, cell: (issue) => num(issue.row_number) },
      { label: L('البيان', 'Field'), cell: (issue) => (issue.field ? fieldLabel(issue.field) : '—') },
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

let sequence = 0;
const select = (options, value = '', attrs = {}) =>
  h('select', { id: `ccr-import-choice-${++sequence}`, class: 'input', ...attrs },
    ...options.map(([key, label]) => h('option', { value: key, selected: key === value }, label)));

const fieldOptions = () => [
  ['', L('لا يُستورد', 'Do not import')],
  ...FIELDS.map((name) => [name, importFieldLabel(name)]),
];

/** The file has a problem that the person can fix here. */
class ChoiceError extends Error {}

export function importPage(ctx) {
  const outcome = region();
  const input = h('input', {
    id: 'ccr-import-file', type: 'file', class: 'input',
    accept: '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    onChange: () => { if (input.files.length) read(input.files[0]); },
  });

  /** Every request draws in its own region, so a late answer cannot replace a newer one. */
  const show = (load, draw) => {
    const target = region();
    outcome.replaceChildren(target);
    loadInto(target, load, draw);
  };

  const template = () => saveFile({
    filename: 'ccr-collateral-template.csv',
    blob: new Blob([`\ufeff${TEMPLATE_COLUMNS.join(',')}\r\n${EXAMPLE.join(',')}\r\n`], { type: 'text/csv' }),
  });

  const read = (file, { mapping, first, sheet } = {}) => show(
    () => collateralApi.importAnalyze(ctx.orgId, file, { mapping, sheet }),
    (analysis) => drawAnalysis(file, analysis, first || analysis),
  );

  const save = (file, mapping) => show(
    () => collateralApi.importExecute(ctx.orgId, file, mapping),
    (report) => {
      input.value = '';
      return card(L('نتيجة الاستيراد', 'Import result'), h('div', { class: 'stack' },
        notice(L(
          `تم استيراد ${num(report.imported_rows)} من ${num(report.total_rows)} صفًا. تم تخطي ${num(report.skipped_rows)}.`,
          `Imported ${num(report.imported_rows)} of ${num(report.total_rows)} rows. Skipped ${num(report.skipped_rows)}.`,
        ), report.skipped_rows ? 'warning' : 'success'),
        h('div', { class: 'toolbar' },
          report.imported_rows && ctx.can.edit ? busyButton(L('بدء الفحص المناخي', 'Start climate screening'), async () => {
            const run = await screeningApi.start(ctx.orgId, 'needing');
            continueRun(ctx.orgId, run.id);
            navigate('screening');
          }, { variant: 'primary' }) : null,
          linkButton(L('عرض الضمانات', 'View collateral'), '#/collaterals')),
        issueTable(report.issues)));
    },
  );

  function drawAnalysis(file, analysis, first) {
    const { mapping, columns, missing, preview } = analysis;
    const failure = h('div', { class: 'form-error', role: 'alert', hidden: true });

    /** Send the changed choices back, so that the rows are checked again. */
    const apply = (change) => {
      try {
        const fields = new Map(mapping.columns.map((column) => [column.index, column.field]));
        const next = { ...mapping, ...change(fields) };
        const chosen = [...fields].filter(([, name]) => name);
        const names = chosen.map(([, name]) => name);
        const repeated = names.find((name, index) => names.indexOf(name) !== index);
        if (repeated) {
          throw new ChoiceError(L(`اخترت «${importFieldLabel(repeated)}» لأكثر من عمود. اختر عمودًا واحدًا.`, `You chose “${importFieldLabel(repeated)}” for more than one column. Choose one.`));
        }
        if (names.includes('coordinates') && COORDINATES.some((name) => names.includes(name))) {
          throw new ChoiceError(L('اختر عمود الإحداثيات، أو عمودي خط العرض وخط الطول، وليس الاثنين معًا.', 'Choose the coordinates column, or latitude and longitude, but not both.'));
        }
        const typeColumn = (list) => list.find(([, name]) => name === 'property_type')?.[0];
        if (typeColumn(chosen) !== typeColumn(mapping.columns.map((column) => [column.index, column.field]))) {
          next.property_types = null;
        }
        next.columns = chosen.map(([index, name]) => ({ index, field: name }));
        read(file, { mapping: next, first });
      } catch (error) {
        if (!(error instanceof ChoiceError)) throw error;
        failure.textContent = error.message;
        failure.hidden = false;
        failure.scrollIntoView({ block: 'center' });
      }
    };

    const unsure = columns.filter((column) => column.needs_review);
    const asks = unsure.length > 0 || missing.length > 0;

    return card(L('نتيجة قراءة الملف', 'File check'), h('div', { class: 'stack' },
      analysis.sheets.length ? sheetChoice(file, analysis) : null,
      preview ? summary(preview, mapping) : null,
      failure,
      asks ? questions({ analysis, unsure, apply }) : h('div', { class: 'toolbar' },
        button(L(`استيراد ${num(preview.valid_rows)} صفًا`, `Import ${num(preview.valid_rows)} rows`), (event) => {
          // Saving replaces this card, so a second click is not possible.
          event.currentTarget.disabled = true;
          save(file, mapping);
        }, { variant: 'primary', disabled: preview.valid_rows === 0 })),
      review({ analysis, first, apply }),
      preview ? importHelp(ctx, preview) : null,
      preview ? issueTable(preview.issues) : null));
  }

  /** Another sheet has other columns, so it is read from the start. */
  function sheetChoice(file, { sheets, mapping }) {
    const control = select(sheets.map((name, index) => [String(index), name]), String(mapping.sheet), {
      onChange: () => read(file, { sheet: Number(control.value) }),
    });
    return field(L('الورقة التي تحتوي على الضمانات', 'Sheet that holds the collateral'), control);
  }

  function summary(preview, mapping) {
    const names = mapping.columns.map((column) => column.field);
    const located = names.includes('coordinates') || names.includes('latitude');
    const unlocated = preview.issues.filter((issue) => issue.code === 'MISSING_COORDINATES').length;
    const outside = preview.issues.filter((issue) => ['COORDINATES_OUTSIDE_COUNTRY', 'COORDINATES_POSSIBLY_SWAPPED'].includes(issue.code)).length;
    const unvalued = preview.issues.filter((issue) => ['VALUE_NOT_IMPORTED', 'VALUE_DATE_MONTH_FIRST'].includes(issue.code)).length;
    const others = preview.issues.filter((issue) => issue.code === 'NOT_REAL_ESTATE').length;
    const invalid = preview.invalid_rows - others;
    return [
      notice(L(
        `${num(preview.valid_rows)} صفًا جاهزًا للاستيراد من أصل ${num(preview.total_rows)}، و${num(invalid)} بها أخطاء ولن تُستورد. لم يُحفظ شيء بعد.`,
        `${num(preview.valid_rows)} of ${num(preview.total_rows)} rows are ready. ${num(invalid)} have errors and will not be imported. Nothing is saved yet.`,
      ), invalid ? 'warning' : 'success'),
      others ? notice(L(
        `${num(others)} ليست عقارات، مثل المعدات والنقد، ولن تُستورد. لاستيرادها أيضًا، اختر «لا يُستورد» لعمود تصنيف الضمان في مراجعة الأعمدة.`,
        `${num(others)} are not real estate, such as equipment and cash, and will not be imported. To import them too, choose “Do not import” for the collateral class column in the column review.`,
      )) : null,
      !unlocated ? null : notice(located
        ? L(`${num(unlocated)} منها بلا إحداثيات. يمكن استيرادها، لكن لا يمكن فحصها مناخيًا حتى تُضاف.`, `${num(unlocated)} of them have no coordinates. They can be imported, but not screened until coordinates are added.`)
        : L('لا يوجد في الملف عمود للإحداثيات. يمكن استيراد الضمانات، لكن لا يمكن فحصها مناخيًا حتى تُضاف.', 'The file has no coordinates column. The collateral can be imported, but not screened until coordinates are added.'), 'warning'),
      unvalued ? notice(L(
        `${num(unvalued)} منها تُستورد دون قيمة العقار. السبب مكتوب في جدول المشكلات.`,
        `${num(unvalued)} of them are imported without the property value. The table of problems says why.`,
      ), 'warning') : null,
      outside ? notice(L(
        `${num(outside)} منها إحداثياتها خارج دولة الإمارات. الأفضل تصحيحها في الملف. إن استوردتها كما هي، فسيعتمد الفحص المناخي على الإمارة المكتوبة وتظهر علامة مراجعة.`,
        `${num(outside)} of them have coordinates outside the UAE. It is best to correct the file. If you import them as they are, climate screening uses the written emirate and marks them for review.`,
      ), 'warning') : null,
    ];
  }

  /** Only what CCR could not work out with certainty. */
  function questions({ analysis, unsure, apply }) {
    const { columns, missing, ai } = analysis;
    const free = columns.filter((column) => !column.field && column.name);
    const doubts = unsure.map((column) => [column.index, column.name, select(fieldOptions(), column.field)]);
    const gaps = missing.filter((name) => name !== 'is_synthetic').map((name) => [name, select([
      ['', L('اختر العمود', 'Choose the column')],
      ...free.map((column) => [String(column.index), column.name]),
      ...(COORDINATES.includes(name) ? [[NOT_IN_FILE, L('غير موجود في الملف', 'Not in the file')]] : []),
    ])]);
    const kind = missing.includes('is_synthetic') ? select([
      ['', L('اختر', 'Choose')],
      ...(ctx.can.platform ? [] : [['real', L('بيانات حقيقية', 'Real data')]]),
      ['demo', L('بيانات تجريبية', 'Demo data')],
    ]) : null;

    return h('section', { class: 'stack' },
      h('h3', {}, L('أكمل هذه البيانات للمتابعة', 'Complete these details to continue')),
      ai === 'unavailable' && gaps.length
        ? notice(L('Climate Guard AI غير متاح الآن. اختر الأعمدة بنفسك.', 'Climate Guard AI is not available now. Choose the columns yourself.')) : null,
      h('div', { class: 'form-grid' },
        ...doubts.map(([, name, control]) => field(L(`ما الذي يحتويه العمود «${name}»؟`, `What does the column “${name}” hold?`), control, L('لم نتأكد منه. راجع الاقتراح.', 'We are not certain. Check the suggestion.'))),
        ...gaps.map(([name, control]) => field(L(`أي عمود هو: ${importFieldLabel(name)}؟`, `Which column is: ${importFieldLabel(name)}?`), control)),
        kind ? field(L('هل بيانات الملف حقيقية أم تجريبية؟', 'Is the data in this file real or for a demo?'), kind) : null),
      h('div', { class: 'toolbar' }, button(L('تأكيد ومتابعة', 'Confirm and continue'), () => apply((fields) => {
        doubts.forEach(([index, , control]) => fields.set(index, control.value));
        gaps.forEach(([name, control]) => {
          if (control.value === NOT_IN_FILE) {
            // One coordinate alone cannot locate a property.
            fields.forEach((value, index) => { if (COORDINATES.includes(value)) fields.delete(index); });
          } else if (control.value) {
            fields.set(Number(control.value), name);
          } else {
            throw new ChoiceError(L(`اختر عمود: ${importFieldLabel(name)}.`, `Choose the column for: ${importFieldLabel(name)}.`));
          }
        });
        if (kind && !kind.value) {
          throw new ChoiceError(L('حدد هل البيانات حقيقية أم تجريبية.', 'Say whether the data is real or for a demo.'));
        }
        return kind ? { is_synthetic: kind.value === 'demo' } : {};
      }), { variant: 'primary' })));
  }

  /** What every column was understood to be. Closed, because it is optional. */
  function review({ analysis, first, apply }) {
    const { columns, mapping } = analysis;
    const named = columns.filter((column) => column.name);
    const choices = new Map(named.map((column) => [column.index, select(fieldOptions(), column.field || '', {
      'aria-label': L(`محتوى العمود «${column.name}»`, `Content of the column “${column.name}”`),
    })]));
    const types = Object.entries(mapping.property_types || {}).map(([name, type]) => [name, select([
      ['', L('كما هو في الملف', 'As written in the file')],
      ...Object.keys(PROPERTY_TYPES).map((key) => [key, propertyLabel(key)]),
    ], type, { 'aria-label': L(`نوع العقار «${name}»`, `Property type “${name}”`) })]);
    const source = (column) => {
      if (!column.field) return '—';
      const original = first.columns[column.index];
      if (original.field !== column.field) return L('اختيارك', 'Your choice');
      return original.matched_by === 'ai' ? 'Climate Guard AI' : L('اسم معروف', 'Known name');
    };
    // The collateral class only decides which rows are imported.
    const used = named.filter((column) => column.field && column.field !== 'collateral_kind').length;

    return h('details', { class: 'disclosure' },
      h('summary', {}, L(`مراجعة الأعمدة (${num(used)} من ${num(named.length)} ستُستورد)`, `Review the columns (${num(used)} of ${num(named.length)} will be imported)`)),
      h('div', { class: 'stack' },
        table([
          { label: L('العمود في الملف', 'Column in the file'), cell: (column) => h('bdi', {}, column.name) },
          { label: L('يُستورد على أنه', 'Imported as'), cell: (column) => choices.get(column.index) },
          { label: L('المصدر', 'Matched by'), cell: source },
        ], named, L('أعمدة الملف', 'File columns')),
        types.length ? table([
          { label: L('النوع في الملف', 'Type in the file'), cell: ([name]) => h('bdi', {}, name) },
          { label: L('اقتراح Climate Guard AI', 'Suggested by Climate Guard AI'), cell: ([, control]) => control },
        ], types, L('أنواع العقارات', 'Property types')) : null,
        h('div', { class: 'toolbar' }, button(L('تطبيق التغييرات', 'Apply changes'), () => apply((fields) => {
          choices.forEach((control, index) => fields.set(index, control.value));
          return {
            property_types: Object.fromEntries(types.filter(([, control]) => control.value).map(([name, control]) => [name, control.value])),
          };
        })))));
  }

  return page(
    pageHeader(L('استيراد الضمانات', 'Import collateral'), L('ارفع ملف البنك كما هو: Excel ‏(xlsx) أو CSV، حتى 10 ميجابايت و10,000 صف.', 'Upload the bank’s file as it is: Excel (.xlsx) or CSV, up to 10 MB and 10,000 rows.'), [], [L('كل الضمانات', 'All collateral'), '#/collaterals']),
    ctx.can.platform ? notice(demoOnlyNote()) : null,
    card(L('الملف', 'File'), h('div', { class: 'stack' },
      field(L('ملف الضمانات', 'Collateral file'), input, L(
        'يتعرف النظام على ورقة الضمانات وأعمدتها العربية والإنجليزية. يرسل إلى Climate Guard AI أسماء الأعمدة وأنواع العقارات فقط، وعدد المشكلات ونوعها إذا طلبت المساعدة، ولا يرسل بيانات الملاك أو المراجع أو المواقع أو القيم.',
        'CCR finds the collateral sheet and recognizes its Arabic and English columns. It sends only column names and property types to Climate Guard AI, and the kinds and number of problems if you ask for help, never owners, references, locations or values.',
      )),
      h('div', { class: 'toolbar' }, button(L('تنزيل نموذج', 'Download template'), template)))),
    outcome,
  );
}
