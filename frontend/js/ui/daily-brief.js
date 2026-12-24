// CCR — The daily brief: what to do today, most important first.
// The server finds the tasks. Climate Guard AI only explains them.

import { briefApi, screeningApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { navigate } from '../core/router.js';
import { getLanguage } from '../i18n/index.js';
import { continueRun } from '../services/screening-runner.js';
import { badge, busyButton, card, linkButton, loadInto, region } from './components.js';
import { L, briefTaskText, day, money, num, placeName } from './text.js';

const LINKS = {
  loans_not_covered: ({ details: { test_id: test, plan_id: plan } }) => (plan
    ? [L('فتح خطة التغطية', 'Open the coverage plan'), `#/mizan/${test}/plan/${plan}`]
    : [L('إعداد خطة التغطية', 'Make a coverage plan'), `#/mizan/${test}`]),
  loan_above_value: () => [L('عرض العقارات', 'See the properties'), '#/exposure/above-value'],
  record_errors: () => [L('عرض التعارضات', 'See the conflicts'), '#/loans'],
  location_review: () => [L('مراجعة المواقع', 'Check the locations'), '#/exposure/location'],
  screening_needed: () => [L('فتح الفحص', 'Open screening'), '#/screening'],
  location_missing: () => [L('عرض العقارات', 'See the properties'), '#/exposure/no-location'],
  valuation_needed: () => [L('عرض العقارات', 'See the properties'), '#/exposure/valuation'],
  loans_without_collateral: () => [L('عرض القروض', 'See the loans'), '#/loans'],
  stress_test_due: () => [L('فتح ميزان', 'Open Mizan'), '#/mizan'],
};
const RECORD_PAGE = { record_errors: 'loans', loans_without_collateral: 'loans' };

function greeting(name) {
  const hour = Number(new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hour12: false, timeZone: 'Asia/Dubai' }).format(new Date()));
  const words = hour < 12 ? L('صباح الخير', 'Good morning') : L('مساء الخير', hour < 18 ? 'Good afternoon' : 'Good evening');
  return h('span', {}, words, L('، ', ', '), h('bdi', {}, name));
}

const details = ({ code, count, details: values }) => {
  if (code !== 'loans_not_covered') return null;
  const amount = money(values.amount, values.currency);
  // Worth saying only when a few loans hold most of the amount.
  return values.first_loans < count ? L(
    `المبلغ غير المغطى ${amount}. عدد القروض التي تحمل ${num(values.first_loans_pct)}% منه على الأقل: ${num(values.first_loans)}.`,
    `${amount} is not covered. Loans that hold at least ${num(values.first_loans_pct)}% of it: ${num(values.first_loans)}.`,
  ) : L(`المبلغ غير المغطى ${amount}.`, `${amount} is not covered.`);
};

/** The first records, so that work can start with one tap. */
const examples = ({ code, examples: records }) => (records.length ? h('div', { class: 'brief__records' },
  h('span', {}, L('ابدأ بـ:', 'Start with:')),
  ...records.map((record) => {
    const name = h('bdi', { class: 'code' }, record.reference || record.loan_reference);
    return h('span', {},
      record.id ? h('a', { href: `#/${RECORD_PAGE[code] || 'collaterals'}/${record.id}` }, name) : name,
      record.emirate ? ` (${placeName(record.emirate)})` : null);
  })) : null);

export function dailyBrief(ctx) {
  const target = region();
  const language = getLanguage();
  // The explanation can arrive while somebody is using the brief.
  let version = 0;
  let showHidden = false;

  const draw = (brief, refresh) => {
    const current = ++version;
    if (!brief.collateral_count && !brief.tasks.length) return null;
    const { narrative } = brief;
    const writes = brief.can_write_narrative && ctx.can.edit;
    const put = (task, action, label) => busyButton(label, async () => {
      await briefApi.update(ctx.orgId, task.code, action);
      await refresh();
    }, { variant: 'ghost', 'aria-label': `${label}: ${briefTaskText(task).title}` });

    if (writes) {
      // The tasks are already on the screen. The explanation joins them.
      briefApi.write(ctx.orgId, language).then((written) => {
        if (target.isConnected && current === version) target.replaceChildren(draw({ ...written, can_write_narrative: false }, refresh));
      }).catch(() => target.querySelector('.brief__writing')?.remove());
    }

    return card(greeting(ctx.user.full_name), h('div', { class: 'stack brief' },
      narrative ? h('div', { class: 'brief__lead' },
        h('p', { dir: 'auto' }, narrative.headline),
        h('p', { class: 'field__hint' }, L('كتبه Climate Guard AI من سجلات البنك. الأرقام من CCR.', 'Written by Climate Guard AI from the bank’s records. The numbers are from CCR.'))) : null,
      writes ? h('p', { class: 'field__hint brief__writing', role: 'status' }, L('يكتب Climate Guard AI ملخص اليوم…', 'Climate Guard AI is writing today’s summary…')) : null,
      brief.tasks.length ? h('ol', { class: 'brief__tasks' }, ...brief.tasks.map((task) => {
        const words = briefTaskText(task);
        return h('li', { class: 'brief__task' },
          h('div', { class: 'brief__text' },
            h('h3', {}, words.title, ' ',
              task.priority === 'urgent' ? badge(L('عاجل', 'Urgent'), 'danger') : null, ' ',
              task.is_demo ? badge(L('تجريبي', 'Demo'), 'warning') : null),
            h('p', { dir: 'auto' }, narrative?.reasons[task.code] || words.reason),
            details(task) ? h('p', {}, details(task)) : null,
            examples(task)),
          h('div', { class: 'brief__actions no-print' },
            task.code === 'screening_needed' && ctx.can.edit
              ? busyButton(L('افحصها الآن', 'Screen them now'), async () => {
                const run = await screeningApi.start(ctx.orgId, 'needing');
                continueRun(ctx.orgId, run.id);
                navigate('screening');
              }, { variant: 'primary' })
              : linkButton(...LINKS[task.code](task), task.priority === 'urgent' ? 'primary' : 'secondary'),
            ctx.can.edit ? put(task, 'done', L('تم', 'Done')) : null,
            ctx.can.edit ? put(task, 'later', L('لاحقًا', 'Later')) : null));
      })) : h('p', {}, L('لا توجد مهام تحتاج إليك الآن.', 'Nothing needs you right now.')),
      changes(brief.changes),
      brief.hidden.length ? h('details', { class: 'disclosure no-print', open: showHidden || null, onToggle: (event) => { showHidden = event.target.open; } },
        h('summary', {}, L(`مهام مخفية مؤقتًا (${num(brief.hidden.length)})`, `Put aside for now (${num(brief.hidden.length)})`)),
        h('ul', { class: 'brief__hidden' }, ...brief.hidden.map((task) => h('li', {},
          h('span', {}, briefTaskText(task).title, L(`، تعود في ${day(task.hidden_until)}`, `, back on ${day(task.hidden_until)}`)), ' ',
          ctx.can.edit ? put(task, 'show', L('إظهار', 'Show')) : null)))) : null,
    ), {
      note: L(
        `موجز ${day(brief.brief_date)}. «تم» تخفي المهمة حتى الغد و«لاحقًا» لمدة 7 أيام، وتعود إن بقيت المشكلة.`,
        `Brief for ${day(brief.brief_date)}. “Done” hides a task until tomorrow and “Later” for 7 days. It returns if the problem is still there.`,
      ),
    });
  };

  loadInto(target, () => briefApi.get(ctx.orgId, language), draw);
  return target;
}

function changes(change) {
  if (!change) return null;
  const since = day(change.since);
  if (!change.lines.length) return h('p', { class: 'field__hint' }, L(`لا تغيير منذ موجز ${since}.`, `No change since the brief of ${since}.`));
  return h('div', { class: 'brief__changes' },
    h('h3', {}, L(`تغيّر منذ ${since}`, `Changed since ${since}`)),
    h('ul', {}, ...change.lines.map(({ code, added, removed }) => h('li', {}, briefTaskText({ code }).name, ': ',
      [added ? L(`${num(added)} جديد`, `${num(added)} new`) : null, removed ? L(`${num(removed)} خرج من القائمة`, `${num(removed)} no longer listed`) : null].filter(Boolean).join(L('، ', ', '))))));
}
