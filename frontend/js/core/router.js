// CCR — Hash Router
//
// Supports routes such as:
//   #/overview
//   #/collaterals
//   #/collaterals/<id>
//
// Only registered routes are accepted. Later segments are route parameters.

function readSegments() {
  if (typeof window === 'undefined') return [];

  return (window.location.hash || '')
    .replace(/^#\/?/, '')
    .split(/[?#]/)[0]
    .split('/')
    .map((segment) => {
      try {
        return decodeURIComponent(segment.trim());
      } catch {
        return '';
      }
    })
    .filter(Boolean);
}

/** Return { name, params } and fall back to the first registered route. */
export function currentRoute(routes) {
  const names = Object.keys(routes);
  const [name, ...params] = readSegments();

  return name && Object.hasOwn(routes, name)
    ? { name, params }
    : { name: names[0], params: [] };
}

export function startRouter(onChange) {
  if (typeof onChange !== 'function') {
    throw new TypeError('Router onChange must be a function.');
  }

  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

export const navigate = (path) => {
  window.location.hash = `#/${path}`;
};
