// CCR — Dialogs and forms.
//
// Dialogs live outside #app, so a page refresh never discards typed input.

import { h } from '../core/dom.js';
import { t } from '../i18n/index.js';
import { button, field } from './components.js';
import { icon } from './icons.js';
import { L, errorMessage } from './text.js';

let sequence = 0;

export function closeAllDialogs() {
  document.querySelectorAll('dialog.dialog').forEach((dialog) => dialog.close());
}

export function openDialog({ title, content, actions = [], wide = false, onClose }) {
  const titleId = `ccr-dialog-${++sequence}`;
  const dialog = h('dialog', {
    class: `dialog${wide ? ' dialog--wide' : ''}`,
    'aria-labelledby': titleId,
  },
    h('div', { class: 'dialog__header' },
      h('h2', { id: titleId }, title),
      h('button', {
        type: 'button', class: 'icon-btn', 'aria-label': t('common.close'), onClick: () => dialog.close(),
      }, icon('close')),
    ),
    h('div', { class: 'dialog__body' }, content),
    actions.length ? h('div', { class: 'dialog__actions' }, ...actions) : null,
  );
  const opener = document.activeElement;
  dialog.addEventListener('close', () => {
    dialog.remove();
    onClose?.();
    if (opener?.isConnected) opener.focus();
  });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

const errorBox = () => h('div', { class: 'form-error', role: 'alert', hidden: true });

function showError(box, message) {
  box.textContent = message;
  box.hidden = false;
  box.scrollIntoView({ block: 'nearest' });
}

export function confirmDialog({ title, message, confirmLabel, danger = false, onConfirm }) {
  const failure = errorBox();
  const confirm = button(confirmLabel, async () => {
    confirm.disabled = true;
    try {
      await onConfirm();
      dialog.close();
    } catch (error) {
      showError(failure, errorMessage(error));
      confirm.disabled = false;
    }
  }, { variant: danger ? 'danger' : 'primary' });

  const dialog = openDialog({
    title,
    content: h('div', {}, failure, h('p', {}, message)),
    actions: [button(L('إلغاء', 'Cancel'), () => dialog.close()), confirm],
  });
  return dialog;
}

/** Build a control from a field description. */
export function createControl(spec) {
  const id = `ccr-field-${++sequence}`;
  const common = {
    id, name: spec.name, class: 'input', required: Boolean(spec.required),
    disabled: Boolean(spec.disabled),
  };

  if (spec.type === 'checkbox') {
    const input = h('input', {
      id, name: spec.name, type: 'checkbox',
      checked: Boolean(spec.value), disabled: Boolean(spec.disabled),
    });
    return {
      input,
      element: h('div', { class: 'field field--wide' },
        h('label', { class: 'checkbox', for: id }, input, h('span', {}, spec.label)),
        spec.hint ? h('p', { class: 'field__hint' }, spec.hint) : null),
      read: () => input.checked,
    };
  }

  let input;
  let extra = null;
  if (spec.type === 'select') {
    input = h('select', common, ...spec.options.map(([value, label]) =>
      h('option', { value, selected: value === spec.value }, label)));
  } else if (spec.type === 'textarea') {
    input = h('textarea', { ...common, rows: 3, maxlength: spec.maxlength, value: spec.value ?? '' });
  } else {
    if (spec.suggestions) {
      extra = h('datalist', { id: `${id}-list` }, ...spec.suggestions.map(([value, label]) =>
        h('option', { value, label })));
    }
    input = h('input', {
      ...common,
      type: spec.type || 'text',
      maxlength: spec.maxlength, minlength: spec.minlength, pattern: spec.pattern,
      min: spec.min, max: spec.max, step: spec.step,
      autocomplete: spec.autocomplete || 'off',
      list: extra ? extra.id : null,
      dir: spec.ltr || ['number', 'email', 'password', 'date'].includes(spec.type) ? 'ltr' : null,
      value: spec.value ?? '',
    });
  }
  if (spec.onInput) input.addEventListener('input', () => spec.onInput(input, extra));

  const element = field(spec.required ? `${spec.label} *` : spec.label, input, spec.hint);
  if (extra) element.append(extra);
  if (spec.wide || spec.type === 'textarea') element.classList.add('field--wide');
  return {
    input,
    element,
    // Empty optional values are sent as null.
    read: () => (spec.type === 'password' ? input.value : input.value.trim()) || null,
  };
}

/**
 * fields: descriptions for createControl.
 * onSubmit(values) may throw an ApiError, or an Error with a userMessage.
 */
export function formDialog({ title, intro, fields, submitLabel, onSubmit, wide = true }) {
  const controls = fields.map((spec) => [spec.name, createControl(spec)]);
  const failure = errorBox();
  const submit = h('button', { type: 'submit', class: 'btn btn--primary' }, submitLabel);

  const form = h('form', {
    onSubmit: async (event) => {
      event.preventDefault();
      failure.hidden = true;
      submit.disabled = true;
      try {
        await onSubmit(Object.fromEntries(controls.map(([name, control]) => [name, control.read()])));
        dialog.close();
      } catch (error) {
        showError(failure, error?.userMessage || errorMessage(error));
        if (!error?.kind && !error?.userMessage) console.error('CCR form failed:', error);
      } finally {
        submit.disabled = false;
      }
    },
  },
    intro ? h('p', { class: 'dialog__intro' }, intro) : null,
    failure,
    h('div', { class: 'form-grid' }, ...controls.map(([, control]) => control.element)),
    h('div', { class: 'dialog__actions' },
      button(L('إلغاء', 'Cancel'), () => dialog.close()), submit),
  );

  const dialog = openDialog({ title, content: form, wide });
  controls.find(([, control]) => !control.input.disabled)?.[1].input.focus();
  return dialog;
}

export class FormError extends Error {
  constructor(message) {
    super(message);
    this.userMessage = message;
  }
}

/** Show a temporary password. The API never returns it a second time. */
export function showTemporaryPassword({ user, temporary_password: password }) {
  const copied = h('span', { role: 'status' });
  openDialog({
    title: L('كلمة المرور المؤقتة', 'Temporary password'),
    content: h('div', {},
      h('p', {}, L(
        'سلّمها إلى المستخدم عبر قناة آمنة. تنتهي بعد 3 أيام ولن تظهر مرة أخرى، وسيُطلب منه تغييرها عند أول دخول.',
        'Give it to the user through a secure channel. It works for 3 days and will not be shown again. They must change it when they first sign in.',
      )),
      h('dl', { class: 'facts' },
        h('div', { class: 'facts__item' }, h('dt', {}, t('login.email')), h('dd', {}, h('span', { class: 'code' }, user.email))),
        h('div', { class: 'facts__item' }, h('dt', {}, t('login.password')), h('dd', {}, h('span', { class: 'code', dataset: { testid: 'temporary-password' } }, password))),
      ),
      h('div', { class: 'toolbar' },
        button(L('نسخ كلمة المرور', 'Copy password'), async () => {
          try {
            await navigator.clipboard.writeText(password);
            copied.textContent = L('تم النسخ', 'Copied');
          } catch {
            copied.textContent = L('تعذّر النسخ. انسخها يدويًا.', 'Copy failed. Select and copy it manually.');
          }
        }), copied),
    ),
  });
}
