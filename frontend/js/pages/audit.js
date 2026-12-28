// CCR — Audit log.

import { auditApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import en from '../i18n/en.js';
import {
  busyButton, button, card, code, emptyState, facts, loadInto, page, pageHeader, pager, region, saveFile, table,
} from '../ui/components.js';
import { auditWeekCard } from '../ui/guidance.js';
import { openDialog } from '../ui/dialog.js';
import { L, actionLabel, dateTime, entityLabel, personName } from '../ui/text.js';

const LIMIT = 50;
const ACTIONS = Object.keys(en)
  .filter((key) => key.startsWith('audit.action.'))
  .map((key) => key.slice('audit.action.'.length));

const show = (value) => {
  if (value === null || value === undefined) return '—';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
};

function openDetails(event) {
  const before = event.before_data || {};
  const after = event.after_data || {};
  const names = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  openDialog({
    title: actionLabel(event.action), wide: true,
    content: h('div', { class: 'stack' },
      facts([
        [L('المستخدم', 'User'), personName(event.actor_name) || L('حساب محذوف أو النظام', 'Removed account or system')],
        [L('الوقت', 'Time'), dateTime(event.created_at)],
        [entityLabel(event.entity_type), code(event.entity_id)],
      ]),
      names.length ? table([
        { label: L('الحقل', 'Field'), cell: (name) => code(name) },
        ...(event.before_data ? [{ label: L('قبل', 'Before'), cell: (name) => show(before[name]) }] : []),
        { label: event.before_data ? L('بعد', 'After') : L('القيمة', 'Value'), cell: (name) => (event.before_data && show(before[name]) !== show(after[name]) ? h('strong', {}, show(after[name])) : show(after[name])) },
      ], names, L('تفاصيل التغيير', 'Change details')) : null),
  });
}

export function auditPage(ctx) {
  const results = region();
  const filters = { action: '', from: '', to: '', offset: 0 };
  const change = (name, value) => { filters[name] = value; filters.offset = 0; refresh(); };

  // The bank's day starts at midnight in the UAE.
  const midnight = (value, addDays = 0) => {
    if (!value) return undefined;
    const start = new Date(`${value}T00:00:00+04:00`);
    start.setUTCDate(start.getUTCDate() + addDays);
    return start.toISOString();
  };

  const chosen = () => ({ action: filters.action, from: midnight(filters.from), to: midnight(filters.to, 1) });
  const refresh = loadInto(results, () => auditApi.list(ctx.orgId, {
    limit: LIMIT, offset: filters.offset, ...chosen(),
  }), ({ items, total }) => (items.length ? [
    table([
      { label: L('الوقت', 'Time'), cell: (event) => dateTime(event.created_at) },
      { label: L('المستخدم', 'User'), cell: (event) => personName(event.actor_name) || '—' },
      { label: L('الإجراء', 'Action'), cell: (event) => actionLabel(event.action) },
      { label: L('السجل', 'Record'), cell: (event) => entityLabel(event.entity_type) },
      { label: L('التفاصيل', 'Details'), actions: true, cell: (event) => button(L('عرض التفاصيل', 'View details'), () => openDetails(event)) },
    ], items, L('سجل التدقيق', 'Audit log')),
    pager({ offset: filters.offset, limit: LIMIT, total, onChange: (offset) => { filters.offset = offset; refresh(); } }),
  ] : emptyState(L('لا توجد أحداث', 'No events'), L('غيّر عوامل التصفية لعرض أحداث أخرى.', 'Change the filters to see other events.'))));

  const action = h('select', { class: 'input toolbar__select', 'aria-label': L('الإجراء', 'Action'), onChange: () => change('action', action.value) },
    h('option', { value: '' }, L('كل الإجراءات', 'All actions')),
    ...ACTIONS.map((value) => h('option', { value }, actionLabel(value))));
  const dateInput = (name, label) => {
    const input = h('input', { type: 'date', class: 'input', dir: 'ltr', onChange: () => change(name, input.value) });
    return h('label', { class: 'inline-field' }, h('span', {}, label), input);
  };

  return page(
    pageHeader(L('سجل التدقيق', 'Audit log'), L('كل تغيير على سجلات مؤسستك. لا يمكن تعديل هذا السجل أو حذفه.', 'Every change to your institution’s records. This log cannot be edited or deleted.')),
    auditWeekCard(ctx),
    card(L('الأحداث', 'Events'), [
      h('div', { class: 'toolbar filters no-print' }, action, dateInput('from', L('من', 'From')), dateInput('to', L('إلى', 'To'))),
      results,
    ], ctx.role === 'admin' ? {
      actions: [busyButton(L('تنزيل CSV', 'Download CSV'), async () => {
        saveFile(await auditApi.download(ctx.orgId, chosen()));
      })],
    } : {}),
  );
}
