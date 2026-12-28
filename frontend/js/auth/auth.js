
// CCR — Authentication and Session Management
//
// Backend bearer-token authentication.
// No refresh tokens and no authentication cookies.
// Session storage is tab-scoped.
//
// Security:
// - Never render untrusted backend content using innerHTML.
// - Keep session data minimal.
// - Clear credentials when authentication expires.
// - Prevent stale concurrent login/restore operations.

import { STORAGE } from '../config.js';
import { authApi } from '../api/endpoints.js';
import { setAuthHooks } from '../api/client.js';
import { getState, setState } from '../core/store.js';

const MAX_TIMEOUT = 2147483647;

// A server that slept needs up to a minute to answer again.
const RETRY_DELAY_MS = 4000;

// The server did not judge the session, so the session may still be good.
// While the server starts, browsers can report a lost connection.
const TEMPORARY = new Set(['network', 'timeout', 'unavailable', 'server', 'rateLimited']);

let expiryTimer = null;
let authOperationId = 0;

// ---------- Authentication hooks ----------

setAuthHooks({
  getToken: () => getState().session?.token ?? null,
  onUnauthorized: () => endSession('expired'),
  // Two-step sign-in became required while the page was open.
  onSetupRequired: () => {
    const { user } = getState();
    if (user && !user.mfa_setup_required) setState({ user: { ...user, mfa_setup_required: true } });
  },
});

// ---------- Session storage ----------

function persist(session) {
  try {
    sessionStorage.setItem(
      STORAGE.session,
      JSON.stringify(session),
    );

    return true;
  } catch {
    // The current tab can still use the in-memory session.
    return false;
  }
}

function forget() {
  try {
    sessionStorage.removeItem(STORAGE.session);
  } catch {
    // Storage may be unavailable.
  }
}

function isValidSession(session) {
  return Boolean(
    session &&
    typeof session.token === 'string' &&
    session.token.trim() &&
    typeof session.expiresAt === 'number' &&
    Number.isFinite(session.expiresAt) &&
    session.expiresAt > Date.now()
  );
}

function readStored() {
  try {
    const raw = sessionStorage.getItem(STORAGE.session);

    if (!raw) return null;

    const session = JSON.parse(raw);

    if (!isValidSession(session)) {
      forget();
      return null;
    }

    return {
      token: session.token,
      expiresAt: session.expiresAt,
    };
  } catch {
    forget();
    return null;
  }
}

// ---------- Expiry management ----------

function clearExpiryTimer() {
  if (expiryTimer !== null) {
    clearTimeout(expiryTimer);
    expiryTimer = null;
  }
}

function scheduleExpiry() {
  clearExpiryTimer();

  const session = getState().session;

  if (!isValidSession(session)) {
    if (session) endSession('expired');
    return;
  }

  const remaining = session.expiresAt - Date.now();

  expiryTimer = setTimeout(() => {
    const currentSession = getState().session;

    if (!currentSession) return;

    if (currentSession.expiresAt <= Date.now()) {
      endSession('expired');
      return;
    }

    // Re-schedule if the remaining duration exceeded
    // the maximum browser timeout value.
    scheduleExpiry();
  }, Math.min(remaining, MAX_TIMEOUT));
}

// ---------- Internal session cleanup ----------

// Clears credentials without setting a login notice.
// Used when an authentication operation fails.
function dropSession() {
  clearExpiryTimer();
  forget();

  setState({
    session: null,
    user: null,
    cache: {},
  });
}

// ---------- Public session operations ----------

export function endSession(reason = null) {
  // Invalidate any login or restore operation still in flight.
  authOperationId += 1;

  const { session, user } = getState();

  if (!session && !user) {
    clearExpiryTimer();
    forget();

    if (reason) {
      setState({ authNotice: reason });
    }

    return;
  }

  clearExpiryTimer();
  forget();

  setState({
    session: null,
    user: null,
    cache: {},
    authNotice: reason,
  });
}

export function signOut() {
  // The token is read before the session is forgotten here. Without an answer,
  // it still stops working at the end of its short life.
  if (getState().session) authApi.signOut().catch(() => {});
  endSession(null);
}

// ---------- Sign in ----------

export async function signIn(email, password, code) {
  const operationId = ++authOperationId;

  // Remove any previous credentials before starting a new login.
  dropSession();

  setState({
    authNotice: null,
  });

  let result;

  try {
    result = await authApi.login(email, password, code);
  } catch (error) {
    if (operationId === authOperationId) {
      dropSession();
    }

    throw error;
  }

  if (operationId !== authOperationId) {
    return;
  }

  await adoptToken(result, operationId);
}

/** Start a session from a token response, then load the user. */
export async function adoptToken(result, operationId = ++authOperationId) {
  const expiresIn = Number(result?.expires_in);
  const token = result?.access_token;

  if (
    typeof token !== 'string' ||
    !token.trim() ||
    !Number.isFinite(expiresIn) ||
    expiresIn <= 0
  ) {
    throw new Error('Invalid authentication response from server.');
  }

  const session = {
    token,
    expiresAt: Date.now() + expiresIn * 1000,
  };

  if (!Number.isFinite(session.expiresAt)) {
    throw new Error('Invalid session expiration.');
  }

  persist(session);

  setState({
    session,
    user: null,
    cache: {},
    authNotice: null,
  });

  scheduleExpiry();

  try {
    const user = await authApi.me();

    if (operationId !== authOperationId) {
      return;
    }

    if (getState().session?.expiresAt <= Date.now()) {
      endSession('expired');
      return;
    }

    setState({ user });
  } catch (error) {
    if (operationId === authOperationId) {
      dropSession();
    }

    throw error;
  }
}

// ---------- Restore existing session ----------

async function loadUser(isCurrent, onWaiting) {
  for (;;) {
    try {
      return await authApi.me();
    } catch (error) {
      if (!isCurrent() || !TEMPORARY.has(error?.kind)) throw error;
    }

    await new Promise((resolve) => {
      setTimeout(resolve, RETRY_DELAY_MS);
      onWaiting(resolve);
    });

    // The user signed out, or the session ran out, during the pause.
    if (!isCurrent()) return null;
  }
}

// onWaiting(retry) is called each time the server gives no answer. The session
// is kept and tried again after a pause, or at once when retry() is called.
export async function restoreSession({ onWaiting = () => {} } = {}) {
  const operationId = ++authOperationId;
  const session = readStored();

  if (!session) {
    dropSession();
    return false;
  }

  setState({
    session,
    user: null,
  });

  scheduleExpiry();

  try {
    const user = await loadUser(() => operationId === authOperationId, onWaiting);

    if (operationId !== authOperationId) {
      return false;
    }

    const currentSession = getState().session;

    if (
      !isValidSession(currentSession) ||
      currentSession.expiresAt <= Date.now()
    ) {
      endSession('expired');
      return false;
    }

    setState({
      user,
      authNotice: null,
    });

    return true;
  } catch (error) {
    if (operationId !== authOperationId) {
      return false;
    }

    dropSession();

    setState({
      authNotice: 'expired',
    });

    return false;
  }
}

// ---------- Visibility and expiry re-check ----------

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return;

    const session = getState().session;

    if (!session) return;

    if (session.expiresAt <= Date.now()) {
      endSession('expired');
    } else {
      scheduleExpiry();
    }
  });
}
