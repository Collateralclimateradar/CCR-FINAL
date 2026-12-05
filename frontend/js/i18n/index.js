
// CCR — Internationalization (i18n)
//
// Central translation manager for Arabic and English.
// Supports RTL/LTR document direction and interpolation.

import en from './en.js';
import ar from './ar.js';

import { DEFAULT_LANG } from '../config.js';

const dictionaries = Object.freeze({
  en,
  ar,
});

const FALLBACK_LANGUAGE = 'en';

let current = dictionaries[DEFAULT_LANG]
  ? DEFAULT_LANG
  : FALLBACK_LANGUAGE;

// ---------- Language helpers ----------

function isSupportedLanguage(lang) {
  return (
    typeof lang === 'string' &&
    Object.hasOwn(dictionaries, lang)
  );
}

function applyDocumentLanguage(lang) {
  if (typeof document === 'undefined') {
    return;
  }

  document.documentElement.lang = lang;

  document.documentElement.dir =
    lang === 'ar' ? 'rtl' : 'ltr';
}

// ---------- Language selection ----------

export function setLanguage(lang) {
  current = isSupportedLanguage(lang)
    ? lang
    : FALLBACK_LANGUAGE;

  applyDocumentLanguage(current);

  return current;
}

export const getLanguage = () => current;

// Apply the initial language when the module loads.
applyDocumentLanguage(current);

// ---------- Translation lookup ----------

export function hasKey(key) {
  if (typeof key !== 'string') {
    return false;
  }

  return (
    Object.hasOwn(dictionaries[current], key) ||
    Object.hasOwn(dictionaries.en, key)
  );
}

export function t(key, params) {
  if (typeof key !== 'string') {
    return '';
  }

  const currentDictionary = dictionaries[current];

  const template =
    currentDictionary[key] ??
    dictionaries.en[key] ??
    key;

  if (typeof template !== 'string') {
    return key;
  }

  if (
    params === null ||
    params === undefined ||
    typeof params !== 'object'
  ) {
    return template;
  }

  return template.replace(
    /\{(\w+)\}/g,
    (match, name) => {
      if (!Object.hasOwn(params, name)) {
        return match;
      }

      const value = params[name];

      return value === null || value === undefined
        ? match
        : String(value);
    },
  );
}
