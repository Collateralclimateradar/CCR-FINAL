
// CCR — Hash Router
//
// Supports routes such as:
//   #/overview
//   #/collaterals
//   #/exposure
//
// Only registered routes are accepted.

function getRouteNames(routes) {
  if (
    !routes ||
    typeof routes !== 'object' ||
    Array.isArray(routes)
  ) {
    return [];
  }

  return Object.keys(routes);
}

function readRouteName() {
  if (typeof window === 'undefined') {
    return '';
  }

  const hash = window.location.hash || '';

  return hash
    .replace(/^#\/?/, '')
    .split(/[/?#]/)[0]
    .trim();
}

export function currentRoute(routes) {
  const names = getRouteNames(routes);

  if (names.length === 0) {
    return null;
  }

  const requestedName = readRouteName();

  if (
    requestedName &&
    Object.hasOwn(routes, requestedName)
  ) {
    return requestedName;
  }

  return names[0];
}

export function startRouter(routes, onChange) {
  if (
    !routes ||
    typeof routes !== 'object' ||
    Array.isArray(routes) ||
    Object.keys(routes).length === 0
  ) {
    throw new TypeError(
      'Router requires a non-empty routes object.',
    );
  }

  if (typeof onChange !== 'function') {
    throw new TypeError(
      'Router onChange must be a function.',
    );
  }

  let lastRoute = null;

  function handleRouteChange() {
    const nextRoute = currentRoute(routes);

    if (!nextRoute || nextRoute === lastRoute) {
      return;
    }

    lastRoute = nextRoute;
    onChange(nextRoute);
  }

  window.addEventListener(
    'hashchange',
    handleRouteChange,
  );

  // Resolve the initial route immediately.
  handleRouteChange();

  // Return cleanup function to prevent duplicate listeners.
  return function stopRouter() {
    window.removeEventListener(
      'hashchange',
      handleRouteChange,
    );
  };
}
