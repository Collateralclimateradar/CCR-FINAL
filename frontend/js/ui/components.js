// CCR — Shared interface building blocks.

import { h } from '../core/dom.js';
import { t } from '../i18n/index.js';
import { icon } from './icons.js';
import {
  L, HAZARDS, LEVELS, describesArea, errorMessage, hazardLabel, levelLabel, num, resultLabel,
} from './text.js';

export function button(text, onClick, { variant = 'secondary', ...props } = {}) {
  return h(
    'button',
    { type: 'button', class: `btn btn--${variant}`, onClick, ...props },
    text,
  );
}

export const linkButton = (text, href, variant = 'secondary') =>
  h('a', { href, class: `btn btn--${variant}` }, text);

/** Run an async action from a button, blocking repeated clicks. */
export function busyButton(text, action, options = {}) {
  const element = button(text, async () => {
    element.disabled = true;
    element.setAttribute('aria-busy', 'true');
    try {
      await action();
    } catch (error) {
      notify(errorMessage(error), 'error');
    } finally {
      element.disabled = false;
      element.removeAttribute('aria-busy');
    }
  }, options);
  return element;
}

export const page = (...children) => h('div', { class: 'page stack' }, ...children);

/** back: [label, href] of the list this record belongs to. */
export function pageHeader(title, description, actions = [], back = null) {
  return h('header', { class: 'page-header' },
    h('div', {},
      back ? h('a', { class: 'back-link no-print', href: back[1] }, icon('back'), back[0]) : null,
      h('h1', {}, title),
      description ? h('p', { class: 'page-header__desc' }, description) : null,
    ),
    h('div', { class: 'page-header__actions no-print' }, ...actions),
  );
}

export function card(title, content, { note = null, actions = [], id } = {}) {
  return h('section', { class: 'card', id },
    h('div', { class: 'card__header' },
      h('div', { class: 'card__heading' },
        h('h2', { class: 'card__title' }, title),
        actions.length ? h('div', { class: 'toolbar no-print' }, ...actions) : null,
      ),
      note ? h('p', { class: 'card__def' }, note) : null,
    ),
    h('div', { class: 'card__body' }, content),
  );
}

export function emptyState(title, description, action = null) {
  return h('div', { class: 'state' },
    h('div', { class: 'state__title' }, title),
    description ? h('p', { class: 'state__text' }, description) : null,
    action,
  );
}

export const badge = (text, type) =>
  h('span', { class: `badge${type ? ` badge--${type}` : ''}` }, text);

export const syntheticBadge = (isSynthetic) =>
  isSynthetic ? badge(L('اصطناعي', 'Synthetic'), 'warning') : null;

export const notice = (text, type) =>
  h('div', { class: `notice${type ? ` notice--${type}` : ''}` }, text);

export const code = (value) => h('span', { class: 'code' }, value ?? '—');

export const field = (label, control, hint = null) =>
  h('div', { class: 'field' },
    h('label', { class: 'field__label', for: control.id }, label),
    control,
    hint ? h('p', { class: 'field__hint' }, hint) : null,
  );

/** Label/value pairs. */
export const facts = (entries) =>
  h('dl', { class: 'facts' },
    ...entries.map(([label, value]) =>
      h('div', { class: 'facts__item' }, h('dt', {}, label), h('dd', {}, value ?? '—')),
    ),
  );

/**
 * columns: [{ label, cell(row), num, actions }]
 * Where the columns do not fit, every row becomes a block of labeled values.
 * That removes the table layout, so the roles are set explicitly.
 */
export function table(columns, rows, caption, { wide = false } = {}) {
  const type = (column) => [column.num && 'num', column.actions && 'actions'].filter(Boolean).join(' ') || null;
  return h('div', { class: `table-wrap table-wrap--full${wide ? ' table-wrap--wide' : ''}`, role: 'region', 'aria-label': caption },
    h('table', { class: 'table', role: 'table' },
      h('thead', { role: 'rowgroup' }, h('tr', { role: 'row' }, ...columns.map((column) =>
        h('th', { scope: 'col', role: 'columnheader', class: type(column) }, column.label)))),
      h('tbody', { role: 'rowgroup' }, ...rows.map((row) =>
        h('tr', { role: 'row' }, ...columns.map((column) =>
          h('td', { role: 'cell', class: type(column), dataset: { label: column.label } }, column.cell(row)))))),
    ),
  );
}

export function pager({ offset, limit, total, onChange }) {
  if (total <= limit && offset === 0) return null;
  const last = Math.min(offset + limit, total);
  return h('nav', { class: 'pager no-print', 'aria-label': L('الصفحات', 'Pages') },
    button(L('السابق', 'Previous'), () => onChange(Math.max(0, offset - limit)), { disabled: offset === 0 }),
    h('span', {}, L(
      `${num(offset + 1)}–${num(last)} من ${num(total)}`,
      `${num(offset + 1)}–${num(last)} of ${num(total)}`,
    )),
    button(L('التالي', 'Next'), () => onChange(offset + limit), { disabled: last >= total }),
  );
}

// ---------- Climate hazards ----------

export const swatch = (level) =>
  h('span', { class: `swatch seg--${level}`, 'aria-hidden': 'true' });

export const levelText = (level, label = levelLabel(level)) =>
  h('span', { class: 'level' }, swatch(level), label);

/**
 * One table column for each hazard, so that levels compare down the page.
 * The heading says once when the levels in these rows describe the emirate.
 */
export const hazardColumns = (hazardsOf, rows) => HAZARDS.map((hazard) => {
  const resultOf = (row) => (hazardsOf(row) || []).find((item) => item.hazard === hazard);
  const name = hazardLabel(hazard);
  return {
    label: rows.map(resultOf).some((result) => result && describesArea(result))
      // The space inside the parentheses does not break.
      ? L(`${name} (مستوى\u00a0الإمارة)`, `${name} (emirate\u00a0level)`) : name,
    cell: (row) => levelText(resultOf(row)?.level || 'not_screened'),
  };
});

/** One entry for every required hazard, even when there is no result. */
export function hazardList(hazards) {
  const saved = Object.fromEntries((hazards || []).map((item) => [item.hazard, item]));
  return h('ul', { class: 'hazards' }, ...HAZARDS.map((hazard) =>
    h('li', {},
      h('span', { class: 'hazards__name' }, hazardLabel(hazard)),
      saved[hazard] ? levelText(saved[hazard].level, resultLabel(saved[hazard])) : levelText('not_screened'),
    )));
}

export const levelLegend = () =>
  h('ul', { class: 'legend' }, ...LEVELS.map((level) =>
    h('li', {}, swatch(level), levelLabel(level))));

/** A stacked bar of collateral counts per level, with the counts in words. */
export function levelBar(counts, label) {
  const parts = LEVELS.filter((level) => counts[level] > 0);
  const summary = parts.map((level) => `${levelLabel(level)}: ${num(counts[level])}`);
  return h('div', { class: 'dist__row' },
    h('div', { class: 'dist__label' }, label),
    h('div', { class: 'dist__bar', role: 'img', 'aria-label': `${label}. ${summary.join(L('، ', ', '))}` },
      ...parts.map((level) => h('span', {
        class: `seg seg--${level}`,
        style: { flexGrow: String(counts[level]) },
        title: `${levelLabel(level)}: ${num(counts[level])}`,
      }))),
    h('div', { class: 'dist__summary' }, summary.join(L('، ', ', '))),
  );
}

// ---------- Loading ----------

const skeleton = () =>
  h('div', { class: 'skeleton', role: 'status', 'aria-label': t('common.loading') },
    ...[70, 100, 90, 95].map((width) =>
      h('span', { class: 'skeleton__line', style: { width: `${width}%` } })));

/**
 * Load data into a container, and show failures with a way to retry.
 * Returns a refresh function. The current content stays while it refreshes.
 */
export function loadInto(container, load, draw) {
  let version = 0;

  async function refresh() {
    const current = ++version;
    if (container.childElementCount) container.setAttribute('aria-busy', 'true');
    else container.replaceChildren(skeleton());

    let content;
    try {
      const data = await load();
      if (current !== version) return;
      content = draw(data, refresh);
    } catch (error) {
      if (current !== version) return;
      if (!error?.kind) console.error('CCR view failed:', error);
      content = h('div', { class: 'state state--error', role: 'alert' },
        h('div', { class: 'state__title' }, L('تعذّر تحميل البيانات', 'Data could not be loaded')),
        h('p', { class: 'state__text' }, errorMessage(error)),
        button(t('common.retry'), refresh),
      );
    }
    container.removeAttribute('aria-busy');
    container.replaceChildren(...[content].flat().filter(Boolean));
  }

  refresh();
  return refresh;
}

export const region = () => h('div', { class: 'region' });

export function debounce(callback, delay = 300) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => callback(...args), delay);
  };
}

// ---------- Notifications ----------

export function notify(message, type = 'info') {
  const toastRegion = document.getElementById('toast-region');
  const toast = h('div', { class: `toast toast--${type}`, role: type === 'error' ? 'alert' : 'status' },
    h('span', {}, message),
    h('button', {
      type: 'button', class: 'icon-btn', 'aria-label': t('common.close'), onClick: () => toast.remove(),
    }, icon('close')),
  );
  toastRegion?.replaceChildren(toast);
  // Errors stay until they are read and closed.
  if (type !== 'error') setTimeout(() => toast.remove(), 6000);
}

export function saveFile({ blob, filename }) {
  const url = URL.createObjectURL(blob);
  const link = h('a', { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
