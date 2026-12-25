// CCR — What a record needs next. CCR finds the steps with fixed rules.
// Climate Guard AI explains them only when somebody asks.

import { guidanceApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { getLanguage } from '../i18n/index.js';
import { renderAnalysis } from './analysis.js';
import { busyButton, card, loadInto, region } from './components.js';
import { L, actionLabel, guidanceStep, num, personName } from './text.js';

/** A button that is replaced by the explanation. */
export function explainButton(label, ask) {
  const target = region();
  target.append(busyButton(label, async () => {
    const { text } = await ask(getLanguage());
    target.replaceChildren(h('div', { class: 'brief__lead', role: 'status' }, renderAnalysis(text),
      h('p', { class: 'field__hint' }, L('كتبه Climate Guard AI من السجلات. الأرقام من CCR. راجعه قبل استخدامه.', 'Written by Climate Guard AI from the records. The numbers are from CCR. Review it before use.'))));
  }));
  return h('div', { class: 'no-print' }, target);
}

/** kind: 'collaterals' or 'loans' */
export function guidanceCard(ctx, kind, recordId) {
  const target = region();
  loadInto(target, () => guidanceApi.get(ctx.orgId, kind, recordId), ({ steps, can_explain: canExplain }) =>
    card(L('الخطوات التالية', 'Next steps'), h('div', { class: 'stack' },
      steps.length
        ? h('ol', { class: 'steps' }, ...steps.map((step) => h('li', {}, guidanceStep(kind, step))))
        : h('p', {}, L('لا يوجد شيء يحتاج إلى متابعة الآن.', 'Nothing needs follow-up right now.')),
      canExplain && ctx.can.edit && steps.length
        ? explainButton(L('اشرح بالذكاء الاصطناعي', 'Explain with Climate Guard AI'), (language) => guidanceApi.explain(ctx.orgId, `${kind}/${recordId}`, language))
        : null)));
  return target;
}

/** Only the kinds of problems and their numbers are sent. Never a cell. */
export function importHelp(ctx, { total_rows: total, valid_rows: valid, issues }) {
  if (!issues.length) return null;
  const groups = new Map();
  issues.forEach(({ code, field, severity }) => {
    const key = `${code}|${field}|${severity}`;
    const group = groups.get(key) || { code, field: field || null, severity, count: 0 };
    group.count += 1;
    groups.set(key, group);
  });
  const problems = [...groups.values()].sort((a, b) => b.count - a.count).slice(0, 60);
  return explainButton(L('كيف أصلح هذه المشكلات؟', 'How do I fix these problems?'), (language) =>
    guidanceApi.explain(ctx.orgId, 'import', language, { total_rows: total, valid_rows: valid, problems }));
}

export function auditWeekCard(ctx) {
  const target = region();
  loadInto(target, () => guidanceApi.auditWeek(ctx.orgId), ({ count, people, can_explain: canExplain }) =>
    card(L('آخر 7 أيام', 'The last 7 days'), h('div', { class: 'stack' },
      count ? h('ul', { class: 'steps' }, ...people.slice(0, 5).map((person) => h('li', {},
        h('strong', {}, h('bdi', {}, personName(person.name) || L('حساب محذوف أو النظام', 'Removed account or system'))),
        `: ${Object.entries(person.actions).slice(0, 4).map(([action, times]) => `\u2068${actionLabel(action)}\u2069 (${num(times)})`).join(L('، ', ', '))}`))) : h('p', {}, L('لا توجد تغييرات.', 'No changes.')),
      canExplain && ctx.can.edit
        ? explainButton(L('لخّص الأسبوع بالذكاء الاصطناعي', 'Summarize the week with Climate Guard AI'), (language) => guidanceApi.explain(ctx.orgId, 'audit-week', language))
        : null), { note: L(`عدد التغييرات: ${num(count)}.`, `Changes: ${num(count)}.`) }));
  return target;
}
