/**
 * CCR — Collateral Climate Map
 *
 * Displays real collateral coordinates and saved climate
 * screening classifications.
 *
 * Important:
 * - Does not generate or simulate hazard boundaries.
 * - Does not trigger climate assessments.
 * - Uses only coordinates and screening data supplied by CCR.
 * - Satellite imagery needs a licensed ArcGIS key in index.html. Without
 *   one, the map says so and shows OpenStreetMap streets.
 */

import { hazardLabel, levelLabel, place, propertyLabel } from '../ui/text.js';

const UAE_DEFAULT_CENTER = [24.3, 54.4];
const UAE_DEFAULT_ZOOM = 6;

const STREETS = {
  url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
};
const IMAGERY = {
  url: 'https://ibasemaps-api.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
  attribution: 'Powered by <a href="https://www.esri.com" target="_blank" rel="noopener noreferrer">Esri</a>',
};

// The map background is light in both themes, so these colors are fixed.
// They match the light hazard ramp in design-system.css.
const LEVEL_COLORS = {
  very_high: '#64200F',
  high: '#A0471D',
  moderate: '#C67E43',
  low: '#DFAE7C',
  unknown: '#7D8990',
  not_screened: '#FFFFFF',
};
const BY_SEVERITY = ['very_high', 'high', 'moderate', 'low', 'unknown'];

const imageryKey = () =>
  document.querySelector('meta[name="ccr-map-api-key"]')?.content.trim() || '';

function hasCoordinates(item) {
  // Number(null) is 0, so check for missing values first.
  if (item.latitude === null || item.longitude === null) return false;
  const latitude = Number(item.latitude);
  const longitude = Number(item.longitude);
  return Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180;
}

/** The highest saved level, or "not_screened". */
function highestLevel(item) {
  const levels = new Set((item.hazards || []).map((hazard) => hazard.level));
  return BY_SEVERITY.find((level) => levels.has(level)) || 'not_screened';
}

function createPopup(item, language) {
  const ar = language === 'ar';
  const content = document.createElement('div');
  content.className = 'ccr-map-popup';
  content.dir = ar ? 'rtl' : 'ltr';

  const line = (tag, text) => {
    const element = document.createElement(tag);
    element.textContent = text;
    content.append(element);
    return element;
  };

  line('strong', item.external_reference);
  line('p', [propertyLabel(item.property_type), place(item)].filter(Boolean).join(ar ? '، ' : ', '));

  if (item.hazards?.length) {
    item.hazards.forEach((hazard) =>
      line('p', `${hazardLabel(hazard.hazard)}: ${levelLabel(hazard.level)}`));
  } else {
    line('p', ar ? 'لم يُفحص مناخيًا.' : 'Not screened.');
  }

  if (item.is_synthetic) {
    line('p', ar ? 'سجل اصطناعي للعرض.' : 'Synthetic demonstration record.').className = 'ccr-map-popup__notice';
  }

  if (item.collateral_id) {
    const link = line('a', ar ? 'فتح الضمان' : 'Open collateral');
    link.href = `#/collaterals/${encodeURIComponent(item.collateral_id)}`;
  }
  return content;
}

/**
 * Mount the collateral map inside a supplied HTML element.
 *
 * @param {HTMLElement} container
 * @param {Array} items report items with coordinates and hazards
 * @param {string} language "ar" or "en"
 * @returns {Function} cleanup function
 */
export function mountCollateralMap(container, items = [], language = 'en') {
  if (!(container instanceof HTMLElement)) {
    throw new TypeError('A valid map container is required.');
  }

  const ar = language === 'ar';
  const L = window.L;

  if (!L) {
    container.textContent = ar
      ? 'تعذر تحميل مكتبة الخرائط. يرجى تحديث الصفحة.'
      : 'The map library could not be loaded. Please refresh the page.';
    return () => {};
  }

  const mapElement = document.createElement('div');
  mapElement.className = 'ccr-map-canvas';
  mapElement.setAttribute('role', 'region');
  mapElement.setAttribute('aria-label', ar ? 'خريطة مواقع الضمانات العقارية' : 'Collateral property locations map');
  container.replaceChildren(mapElement);

  const map = L.map(mapElement, {
    scrollWheelZoom: false,
    preferCanvas: true,
    // Leaflet's zoom timer fails when the page is left during the animation.
    zoomAnimation: false,
  })
    .setView(UAE_DEFAULT_CENTER, UAE_DEFAULT_ZOOM);
  map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener noreferrer">Leaflet</a>');

  const uaeBounds = L.latLngBounds([22.4, 50.9], [26.6, 56.7]);
  const outside = items.filter(hasCoordinates).filter((item) =>
    !uaeBounds.contains([Number(item.latitude), Number(item.longitude)])).length;
  const outsideMessage = outside
    ? (ar ? ` خارج دولة الإمارات، راجع إحداثياتها: ${outside}.` : ` Outside the UAE, check their coordinates: ${outside}.`)
    : '';

  const message = document.createElement('p');
  message.className = 'ccr-map-status';
  message.setAttribute('role', 'status');
  container.append(message);
  const setMessage = (text) => {
    message.textContent = `${text}${outsideMessage}`.trim();
    message.hidden = !message.textContent;
  };

  const streets = L.tileLayer(STREETS.url, { attribution: STREETS.attribution, maxZoom: 18 });
  const key = imageryKey();
  const base = key
    ? L.tileLayer(`${IMAGERY.url}?token=${encodeURIComponent(key)}`, { attribution: IMAGERY.attribution, maxZoom: 19 })
    : streets;
  const normalMessage = key ? '' : (ar
    ? 'خريطة شوارع. صور الأقمار الصناعية تحتاج إلى مفتاح مرخّص.'
    : 'Street map. Satellite imagery needs a licensed key.');
  setMessage(normalMessage);

  let tilesLoaded = false;
  for (const layer of new Set([base, streets])) {
    layer.on('tileload', () => { tilesLoaded = true; setMessage(normalMessage); });
    layer.on('tileerror', () => {
      if (tilesLoaded) return;
      setMessage(ar
        ? 'تعذّر تحميل خلفية الخريطة. تبقى مواقع الضمانات صحيحة.'
        : 'The map background could not be loaded. The collateral positions are still correct.');
    });
  }

  base.addTo(map);
  if (key) {
    L.control.layers({
      [ar ? 'أقمار صناعية' : 'Satellite']: base,
      [ar ? 'شوارع' : 'Streets']: streets,
    }).addTo(map);
  }

  // Draw the most severe locations last, so that they stay on top.
  const order = ['not_screened', ...[...BY_SEVERITY].reverse()];
  const located = items.filter(hasCoordinates)
    .map((item) => ({ item, level: highestLevel(item) }))
    .sort((a, b) => order.indexOf(a.level) - order.indexOf(b.level));

  const markers = located.map(({ item, level }) =>
    L.circleMarker([Number(item.latitude), Number(item.longitude)], {
      radius: 8,
      color: level === 'not_screened' || level === 'low' ? '#4A5963' : '#FFFFFF',
      weight: 2,
      dashArray: level === 'not_screened' ? '3 3' : null,
      fillColor: LEVEL_COLORS[level],
      fillOpacity: 0.95,
    }).bindPopup(() => createPopup(item, language)).addTo(map));

  // One wrong coordinate must not shrink the whole portfolio to a dot, so
  // fit the map to the UAE locations and say how many are elsewhere.
  const domestic = markers.filter((marker) => uaeBounds.contains(marker.getLatLng()));
  const shown = domestic.length ? domestic : markers;
  const fit = () => {
    if (shown.length) map.fitBounds(L.featureGroup(shown).getBounds(), { padding: [28, 28], maxZoom: 13, animate: false });
  };
  fit();
  if (!shown.length) {
    const empty = document.createElement('p');
    empty.className = 'ccr-map-empty';
    empty.textContent = ar
      ? 'لا توجد ضمانات بإحداثيات صالحة لعرضها على الخريطة.'
      : 'No collateral records with valid coordinates are available.';
    container.append(empty);
  }

  // Turning a tablet changes the size. Fit again, unless the user moved the map.
  let moved = false;
  map.on('dragstart', () => { moved = true; });
  mapElement.querySelector('.leaflet-control-zoom')?.addEventListener('click', () => { moved = true; });
  mapElement.addEventListener('dblclick', () => { moved = true; });
  const observer = new ResizeObserver(() => {
    map.invalidateSize();
    if (!moved) fit();
  });
  observer.observe(container);

  let closed = false;
  return () => {
    // Leaving the page while it refreshes closes the map twice.
    if (closed) return;
    closed = true;
    observer.disconnect();
    // Leaflet can still have a drawing planned for the next frame. It fails
    // when the map is already gone, so let it run first.
    requestAnimationFrame(() => map.remove());
  };
}
