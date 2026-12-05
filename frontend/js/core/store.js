
// CCR — Central Application Store
//
// Minimal observable state store with persisted user preferences.

import {
  STORAGE,
  DEFAULT_LANG,
  DEFAULT_THEME,
} from '../config.js';

// ---------- Supported values ----------

const SUPPORTED_LANGUAGES = ['ar', 'en'];
const SUPPORTED_THEMES = ['light', 'dark'];

const STATE_KEYS = new Set([
  'lang',
  'theme',
  'session',
  'user',
  'route',
  'cache',
  'authNotice',
]);

// ---------- Preference persistence ----------

function readPref(key, allowed, fallback) {
  try {
    if (typeof localStorage === 'undefined') {
      return fallback;
    }

    const value = localStorage.getItem(key);

    return allowed.includes(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

function writePref(key, value) {
  try {
    if (typeof localStorage === 'undefined') {
      return false;
    }

    localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

// ---------- Initial application state ----------

const state = {
  lang: readPref(
    STORAGE.lang,
    SUPPORTED_LANGUAGES,
    DEFAULT_LANG,
  ),

  theme: readPref(
    STORAGE.theme,
    SUPPORTED_THEMES,
    DEFAULT_THEME,
  ),

  session: null,
  user: null,

  route: 'overview',

  cache: {},

  authNotice: null,
};

// ---------- Subscribers ----------

const listeners = new Set();

export const getState = () => state;

export function subscribe(listener) {
  if (typeof listener !== 'function') {
    throw new TypeError(
      'Store subscriber must be a function.',
    );
  }

  listeners.add(listener);

  return () => {
    listeners.delete(listener);
  };
}

// ---------- State updates ----------

export function setState(patch) {
  if (
    !patch ||
    typeof patch !== 'object' ||
    Array.isArray(patch)
  ) {
    throw new TypeError(
      'Store update must be an object.',
    );
  }

  const changed = Object.keys(patch);

  if (changed.length === 0) {
    return;
  }

  for (const key of changed) {
    if (!STATE_KEYS.has(key)) {
      throw new TypeError(
        `Unknown application state key: ${key}`,
      );
    }
  }

  if (
    Object.hasOwn(patch, 'lang') &&
    !SUPPORTED_LANGUAGES.includes(patch.lang)
  ) {
    throw new TypeError('Unsupported application language.');
  }

  if (
    Object.hasOwn(patch, 'theme') &&
    !SUPPORTED_THEMES.includes(patch.theme)
  ) {
    throw new TypeError('Unsupported application theme.');
  }

  if (
    Object.hasOwn(patch, 'cache') &&
    (
      !patch.cache ||
      typeof patch.cache !== 'object' ||
      Array.isArray(patch.cache)
    )
  ) {
    throw new TypeError('Application cache must be an object.');
  }

  for (const key of changed) {
    state[key] = patch[key];
  }

  // Notify every subscriber, even if one subscriber fails.
  for (const listener of [...listeners]) {
    try {
      listener(state, changed);
    } catch (error) {
      console.error(
        'CCR store subscriber failed:',
        error,
      );
    }
  }
}

// ---------- Page cache ----------

export function setCache(key, value) {
  if (
    typeof key !== 'string' ||
    key.trim().length === 0
  ) {
    throw new TypeError(
      'Cache key must be a non-empty string.',
    );
  }

  setState({
    cache: {
      ...state.cache,
      [key]: value,
    },
  });
}

// ---------- User preferences ----------

export function setLang(lang) {
  if (!SUPPORTED_LANGUAGES.includes(lang)) {
    throw new TypeError(
      `Unsupported language: ${lang}`,
    );
  }

  writePref(STORAGE.lang, lang);

  setState({ lang });
}

export function setTheme(theme) {
  if (!SUPPORTED_THEMES.includes(theme)) {
    throw new TypeError(
      `Unsupported theme: ${theme}`,
    );
  }

  writePref(STORAGE.theme, theme);

  setState({ theme });
}
