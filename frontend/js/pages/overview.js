// CCR — Portfolio overview.

import { auditApi, exposureApi, loanApi } from '../api/endpoints.js';
import { h } from '../core/dom.js';
import { getLanguage, t } from '../i18n/index.js';
import { mountCollateralMap } from '../maps/satellite-map.js';
import { dailyBrief } from '../ui/daily-brief.js';
import {
  button, card, emptyState, levelBar, levelLegend, linkButton, loadInto, page,
  pageHeader, region,
} from '../ui/components.js';
import {
  HAZARDS, L, actionLabel, currencyName, dateTime, entityLabel, hazardLabel, money, num, percent, personName,
} from '../ui/text.js';
import { integrityContent } from './loans.js';

const stat = (label, value, definition, link = null) =>
  h('div', { class: 'stat' },
    h('dt', { class: 'stat__label' }, label),
    h('dd', { class: 'stat__value' }, value),
    h('dd', { class: 'stat__note' }, definition),
    link ? h('dd', { class: 'stat__link' }, h('a', { href: link[1] }, link[0])) : null);

function countLevels(items, hazard) {
  const counts = {};
  for (const item of items) {
    const level = item.hazards.find((entry) => entry.hazard === hazard)?.level || 'not_screened';
    counts[level] = (counts[level] || 0) + 1;
  }
  return counts;
}

export function overviewPage(ctx) {
  const main = region();
  const exposureCard = region();
  const activity = region();
  const integrity = region();
  let unmountMap = null;

  loadInto(main, () => exposureApi.report(ctx.orgId), (report) => {
    unmountMap?.();
    unmountMap = null;
    const total = report.collateral_count;
    exposureCard.hidden = !total;
    if (!total) {
      return card(t('overview.empty.title'), emptyState(
        L('ابدأ بإضافة الضمانات', 'Start by adding collateral'),
        ctx.can.edit ? L('أضف سجلًا أو استورد ملفًا، ثم شغّل الفحص المناخي.', 'Add a record or import a file, then run climate screening.') : t('overview.empty.text'),
        ctx.can.edit ? linkButton(L('الانتقال إلى الضمانات', 'Go to collateral'), '#/collaterals', 'primary') : null,
      ));
    }

    const elevated = report.items.filter((item) => item.has_elevated_climate_hazard).length;
    const attention = report.items.filter((item) => item.needs_climate_screening || item.missing_hazards.length).length;
    const complete = report.complete_screening_count;
    const exposure = Object.entries(report.allocated_exposure_by_currency);
    const toReview = report.items.filter((item) => item.location_review).length;
    const unlocated = report.items.filter((item) => !item.location_available).length;

    const map = h('div', { class: 'ccr-map-container' });
    queueMicrotask(() => {
      if (map.isConnected) unmountMap = mountCollateralMap(map, report.items, getLanguage());
    });

    exposureCard.replaceChildren(card(t('overview.exposure.title'), exposure.length
      ? h('dl', { class: 'amounts' }, ...exposure.map(([currency, amount]) =>
        h('div', { class: 'amounts__row' }, h('dt', {}, currencyName(currency)), h('dd', {}, money(amount, currency)))))
      : emptyState(t('overview.exposure.empty'), null), { note: t('overview.exposure.def') }));

    return h('div', { class: 'stack' },
      h('dl', { class: 'stat-strip' },
        stat(t('overview.stat.needs'), num(attention), L('بلا فحص، أو فحصها قديم أو غير مكتمل.', 'Not screened, or the screening is expired or incomplete.'),
          attention ? [L('الانتقال إلى الفحص', 'Go to screening'), '#/screening'] : null),
        stat(t('overview.stat.elevated'), num(elevated), t('overview.stat.elevated.def'),
          elevated ? [L('عرض التعرّض', 'See exposure'), '#/exposure'] : null),
        stat(t('overview.coverage.title'), percent(complete / total), L(`${num(complete)} من ${num(total)} لديها نتيجة حديثة للأخطار الثلاثة.`, `${num(complete)} of ${num(total)} have a current result for all three hazards.`)),
        stat(t('overview.stat.collaterals'), num(total), t('overview.stat.collaterals.def'), [L('فتح السجل', 'Open the register'), '#/collaterals'])),

      h('div', { class: 'radar' },
        h('section', { class: 'card ccr-map-card' },
          h('div', { class: 'card__header' },
            h('h2', { class: 'card__title' }, L('مواقع الضمانات', 'Collateral locations')),
            h('p', { class: 'card__def' }, L('لون كل موقع هو أعلى مستوى خطر محفوظ له.', 'Each location shows its highest saved hazard level.'),
              unlocated ? L(` بلا إحداثيات ولا تظهر هنا: ${num(unlocated)}.`, ` Without coordinates, so not shown: ${num(unlocated)}.`) : '')),
          h('div', { class: 'card__body' }, map, levelLegend())),
        card(t('overview.hazards.title'), h('div', { class: 'dist' },
          ...HAZARDS.map((hazard) => levelBar(countLevels(report.items, hazard), hazardLabel(hazard))),
          h('p', { class: 'meter-note' }, t('overview.coverage.note')),
          toReview ? h('p', { class: 'meter-note' },
            L(`${num(toReview)} من المواقع تحتاج إلى مراجعة، لأن الإحداثيات لا تطابق الإمارة المكتوبة. `, `${num(toReview)} locations need a review, because the coordinates do not match the written emirate. `),
            h('a', { href: '#/exposure/location' }, L('عرض المواقع', 'See the locations'))) : null), { note: t('overview.hazards.def') })));
  });

  loadInto(integrity, () => loanApi.integrity(ctx.orgId), integrityContent);
  if (ctx.can.audit) {
    loadInto(activity, () => auditApi.list(ctx.orgId, { limit: 6 }), ({ items }) => (items.length
      ? h('ul', { class: 'activity' }, ...items.map((event) => h('li', { class: 'activity__item' },
        h('div', { class: 'activity__main' }, actionLabel(event.action)),
        h('div', { class: 'activity__meta' },
          h('bdi', {}, personName(event.actor_name) || entityLabel(event.entity_type)), L('، ', ', '), h('bdi', {}, dateTime(event.created_at))))))
      : emptyState(t('overview.activity.empty'), null)));
  }
  ctx.onLeave(() => unmountMap?.());

  return page(
    pageHeader(t('overview.title'), t('overview.subtitle'), [button(L('طباعة', 'Print'), () => window.print(), { class: 'btn btn--secondary desktop-only' })]),
    dailyBrief(ctx),
    main,
    h('div', { class: ctx.can.audit ? 'grid-2' : 'stack' },
      h('div', { class: 'stack' },
        exposureCard,
        card(L('سلامة الربط بين القروض والضمانات', 'Loan and collateral integrity'), integrity, { actions: [linkButton(L('القروض', 'Loans'), '#/loans')] })),
      ctx.can.audit ? card(t('overview.activity.title'), activity, { actions: [linkButton(L('سجل التدقيق', 'Audit log'), '#/audit')] }) : null),
    h('div', { class: 'notice' }, h('div', { class: 'notice__title' }, t('overview.notice.title')), t('overview.notice.text')),
  );
}
