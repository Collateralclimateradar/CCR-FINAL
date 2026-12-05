
// CCR — Safe DOM Utilities
//
// Creates HTML and SVG elements without parsing untrusted
// strings as HTML.
//
// Public API:
//   h(tag, props, ...children)
//   svg(tag, props, ...children)

const SVG_NS = 'http://www.w3.org/2000/svg';

const PROPERTY_KEYS = new Set([
  'value',
  'checked',
  'disabled',
  'selected',
  'hidden',
  'indeterminate',
]);

const BOOLEAN_PROPERTY_KEYS = new Set([
  'checked',
  'disabled',
  'selected',
  'hidden',
  'indeterminate',
]);

function isObject(value) {
  return value !== null && typeof value === 'object';
}

function isDomNode(value) {
  return (
    isObject(value) &&
    typeof value.nodeType === 'number' &&
    typeof value.nodeName === 'string'
  );
}

function applyProps(el, props) {
  if (props === null || props === undefined) {
    return;
  }

  if (!isObject(props) || Array.isArray(props)) {
    throw new TypeError('DOM properties must be an object.');
  }

  for (const [key, value] of Object.entries(props)) {
    if (!key || value === null || value === undefined) {
      continue;
    }

    // Event handlers must always be functions.
    // Never create inline event-handler HTML attributes.
    if (key.toLowerCase().startsWith('on')) {
      if (typeof value === 'function') {
        const eventName = key.slice(2).toLowerCase();

        if (eventName) {
          el.addEventListener(eventName, value);
        }
      }

      continue;
    }

    // Handle explicitly supported DOM properties.
    if (PROPERTY_KEYS.has(key)) {
      if (
        BOOLEAN_PROPERTY_KEYS.has(key) &&
        typeof value !== 'boolean'
      ) {
        continue;
      }

      el[key] = value;
      continue;
    }

    if (key === 'class') {
      if (
        typeof value === 'string' ||
        typeof value === 'number'
      ) {
        el.setAttribute('class', String(value));
      }

      continue;
    }

    if (key === 'dataset') {
      if (!isObject(value) || Array.isArray(value)) {
        continue;
      }

      for (const [dataKey, dataValue] of Object.entries(value)) {
        if (
          dataValue !== null &&
          dataValue !== undefined
        ) {
          el.dataset[dataKey] = String(dataValue);
        }
      }

      continue;
    }

    if (key === 'style') {
      if (isObject(value) && !Array.isArray(value)) {
        Object.assign(el.style, value);
      }

      continue;
    }

    // Avoid assigning arbitrary object values to attributes.
    if (typeof value === 'object' || typeof value === 'function') {
      continue;
    }

    // Boolean HTML attributes are represented by presence.
    if (typeof value === 'boolean') {
      if (value) {
        el.setAttribute(key, '');
      }

      continue;
    }

    el.setAttribute(key, String(value));
  }
}

function appendChildren(parent, children) {
  for (const child of children) {
    if (
      child === null ||
      child === undefined ||
      typeof child === 'boolean'
    ) {
      continue;
    }

    if (Array.isArray(child)) {
      appendChildren(parent, child);
      continue;
    }

    if (isDomNode(child)) {
      parent.append(child);
      continue;
    }

    // Strings and numbers are always inserted as text.
    parent.append(
      document.createTextNode(String(child)),
    );
  }
}

function validateTag(tag) {
  if (
    typeof tag !== 'string' ||
    !tag.trim()
  ) {
    throw new TypeError('Element tag must be a non-empty string.');
  }

  return tag.trim();
}

export function h(tag, props, ...children) {
  const element = document.createElement(
    validateTag(tag),
  );

  applyProps(element, props);
  appendChildren(element, children);

  return element;
}

export function svg(tag, props, ...children) {
  const element = document.createElementNS(
    SVG_NS,
    validateTag(tag),
  );

  applyProps(element, props);
  appendChildren(element, children);

  return element;
}
