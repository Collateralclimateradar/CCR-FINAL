
// Single HTTP gateway for CCR.
// Handles API requests, bearer authentication, timeouts,
// cancellation and consistent error normalisation.

import { API_BASE_URL, REQUEST_TIMEOUT_MS } from '../config.js';

export class ApiError extends Error {
  constructor(kind, { status = 0, detail = null, cause = undefined } = {}) {
    super(kind, cause ? { cause } : undefined);

    this.name = 'ApiError';
    this.kind = kind;
    this.status = status;
    this.detail = detail;
  }
}

// The server refuses everything else until the user has set up their phone.
const SETUP_REQUIRED = 'Two-step sign-in setup required.';

let hooks = {
  getToken: () => null,
  onUnauthorized: () => {},
  onSetupRequired: () => {},
};

export function setAuthHooks(next = {}) {
  if (typeof next.getToken === 'function') {
    hooks.getToken = next.getToken;
  }

  if (typeof next.onUnauthorized === 'function') {
    hooks.onUnauthorized = next.onUnauthorized;
  }

  if (typeof next.onSetupRequired === 'function') {
    hooks.onSetupRequired = next.onSetupRequired;
  }
}

function kindFromStatus(status) {
  if (status === 400) return 'badRequest';
  if (status === 401) return 'unauthorized';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'notFound';
  if (status === 408) return 'timeout';
  if (status === 409) return 'conflict';
  if (status === 413 || status === 422) return 'validation';
  if (status === 429) return 'rateLimited';

  if ([502, 503, 504].includes(status)) {
    return 'unavailable';
  }

  if (status >= 500) return 'server';

  return 'unknown';
}

function extractDetail(data) {
  if (!data || typeof data !== 'object') {
    return null;
  }

  const { detail } = data;

  if (typeof detail === 'string') {
    return detail;
  }

  if (Array.isArray(detail)) {
    return (
      detail
        .filter((item) => typeof item?.msg === 'string')
        .map((item) => {
          const field = Array.isArray(item.loc) ? item.loc.at(-1) : null;
          const message = item.msg.replace(/^Value error, /, '');
          return typeof field === 'string' && field !== 'body'
            ? `${field}: ${message}`
            : message;
        })
        .join('; ') || null
    );
  }

  return null;
}

function buildUrl(path, query) {
  if (typeof path !== 'string' || !path.trim()) {
    throw new ApiError('unknown', {
      detail: 'A valid API path is required.',
    });
  }

  const base = API_BASE_URL.endsWith('/')
    ? API_BASE_URL
    : `${API_BASE_URL}/`;

  const relativePath = path.replace(/^\/+/, '');
  const url = new URL(relativePath, base);

  if (query && typeof query === 'object') {
    for (const [key, value] of Object.entries(query)) {
      if (
        value !== undefined &&
        value !== null &&
        value !== ''
      ) {
        url.searchParams.set(key, String(value));
      }
    }
  }

  return url.toString();
}

function parseResponse(text) {
  if (!text) return null;

  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function readFilename(response) {
  const header = response.headers.get('Content-Disposition') || '';
  return /filename="([^"]+)"/.exec(header)?.[1] || 'ccr-download';
}

// as: 'json' returns the body, 'page' returns { items, total } for a list,
// and 'file' returns { blob, filename }.
export async function request(path, {
  method = 'GET',
  query,
  json,
  form,
  auth = true,
  timeoutMs = REQUEST_TIMEOUT_MS,
  signal,
  as = 'json',
} = {}) {
  if (
    !Number.isFinite(timeoutMs) ||
    timeoutMs <= 0
  ) {
    throw new ApiError('unknown', {
      detail: 'Invalid request timeout.',
    });
  }

  if (json !== undefined && form !== undefined) {
    throw new ApiError('unknown', {
      detail: 'A request cannot contain both JSON and FormData.',
    });
  }

  const url = buildUrl(path, query);

  const headers = {
    Accept: 'application/json',
  };

  let body;
  let token = null;

  if (auth) {

    try {
      token = hooks.getToken();
    } catch (error) {
      throw new ApiError('unknown', { cause: error });
    }

    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  if (json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  } else if (form !== undefined) {
    body = form;
  }

  const controller = new AbortController();

  let timedOut = false;
  let externallyAborted = false;

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const handleExternalAbort = () => {
    externallyAborted = true;
    controller.abort();
  };

  if (signal) {
    if (signal.aborted) {
      handleExternalAbort();
    } else {
      signal.addEventListener(
        'abort',
        handleExternalAbort,
        { once: true },
      );
    }
  }

  let response;
  let responseText;
  let blob;

  try {
    response = await fetch(url, {
      method,
      headers,
      body,
      signal: controller.signal,
      credentials: 'omit',
      cache: 'no-store',
    });

    if (as === 'file' && response.ok) {
      blob = await response.blob();
    } else {
      responseText = await response.text();
    }
  } catch (error) {
    if (timedOut) {
      throw new ApiError('timeout', { cause: error });
    }

    if (externallyAborted || signal?.aborted) {
      throw new ApiError('aborted', { cause: error });
    }

    throw new ApiError('network', { cause: error });
  } finally {
    clearTimeout(timer);

    if (signal) {
      signal.removeEventListener(
        'abort',
        handleExternalAbort,
      );
    }
  }

  const data = parseResponse(responseText);

  if (!response.ok) {
    const kind = kindFromStatus(response.status);

    const error = new ApiError(kind, {
      status: response.status,
      detail: extractDetail(data),
    });

    // A late answer for an earlier session must not end the current one.
    if (kind === 'unauthorized' && auth && hooks.getToken() === token) {
      try {
        hooks.onUnauthorized();
      } catch {
        // Authentication callback errors must not hide
        // the original HTTP authentication error.
      }
    }

    if (error.detail === SETUP_REQUIRED && auth && hooks.getToken() === token) {
      hooks.onSetupRequired();
    }

    throw error;
  }

  if (as === 'file') {
    return { blob, filename: readFilename(response) };
  }

  if (as === 'page') {
    const items = Array.isArray(data) ? data : [];
    const total = Number(response.headers.get('X-Total-Count') ?? NaN);
    return { items, total: Number.isFinite(total) ? total : items.length };
  }

  return data;
}
