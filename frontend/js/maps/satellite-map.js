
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
 * - Uses OpenStreetMap tiles for the initial demonstration.
 */

const UAE_DEFAULT_CENTER = [24.3, 54.4];
const UAE_DEFAULT_ZOOM = 6;

const TILE_URL =
  'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';

const TILE_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors';

const MARKER_COLORS = {
  elevated: '#C65B55',
  screened: '#C49A45',
  unassessed: '#718096',
};

function safeValue(value, fallback = '—') {
  if (value === null || value === undefined || value === '') {
    return fallback;
  }

  return String(value);
}

function validCoordinates(collateral) {
  const latitude = Number(collateral?.latitude);
  const longitude = Number(collateral?.longitude);

  return (
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    latitude >= -90 &&
    latitude <= 90 &&
    longitude >= -180 &&
    longitude <= 180
  );
}

function findReportItem(collateral, reportItems) {
  return reportItems.find(
    (item) => item.collateral_id === collateral.id,
  ) || null;
}

function markerStatus(reportItem) {
  if (!reportItem?.has_climate_screening) {
    return 'unassessed';
  }

  if (reportItem.has_elevated_climate_hazard) {
    return 'elevated';
  }

  return 'screened';
}

function statusLabel(status, language) {
  const labels = {
    elevated: {
      en: 'Elevated hazard indicator',
      ar: 'مؤشر مخاطر مرتفعة',
    },
    screened: {
      en: 'Screening saved',
      ar: 'تم حفظ الفحص',
    },
    unassessed: {
      en: 'Not screened',
      ar: 'لم يتم الفحص',
    },
  };

  return labels[status]?.[language] || labels[status]?.en;
}

function createPopupContent(collateral, reportItem, language) {
  const content = document.createElement('div');
  content.className = 'ccr-map-popup';

  const title = document.createElement('strong');
  title.textContent = safeValue(collateral.external_ref);
  content.append(title);

  const details = [
    [
      language === 'ar' ? 'نوع العقار' : 'Property type',
      collateral.property_type,
    ],
    [
      language === 'ar' ? 'المدينة' : 'City',
      collateral.city,
    ],
    [
      language === 'ar' ? 'المنطقة' : 'Region',
      collateral.region,
    ],
    [
      language === 'ar' ? 'حالة الفحص' : 'Screening status',
      statusLabel(markerStatus(reportItem), language),
    ],
  ];

  for (const [label, value] of details) {
    const line = document.createElement('p');
    const name = document.createElement('span');

    name.textContent = `${label}: `;
    line.append(name, document.createTextNode(safeValue(value)));
    content.append(line);
  }

  const hazards = Array.isArray(reportItem?.hazards)
    ? reportItem.hazards
    : [];

  if (hazards.length > 0) {
    const heading = document.createElement('strong');
    heading.textContent =
      language === 'ar' ? 'تصنيفات المخاطر المحفوظة' : 'Saved hazard classifications';

    content.append(heading);

    for (const hazard of hazards) {
      const line = document.createElement('p');

      line.textContent = [
        safeValue(hazard.hazard),
        safeValue(hazard.level),
        hazard.source ? `(${hazard.source})` : '',
      ].filter(Boolean).join(' — ');

      content.append(line);
    }
  }

  if (collateral.is_synthetic || reportItem?.is_synthetic) {
    const note = document.createElement('p');
    note.className = 'ccr-map-popup__notice';
    note.textContent =
      language === 'ar'
        ? 'هذا السجل تجريبي أو اصطناعي.'
        : 'This record is synthetic or for demonstration.';
    content.append(note);
  }

  return content;
}

/**
 * Mount the collateral map inside a supplied HTML element.
 *
 * @param {HTMLElement} container
 * @param {Array} collaterals
 * @param {Array} reportItems
 * @param {string} language "ar" or "en"
 *
 * @returns {Function} cleanup function
 */
export function mountCollateralMap(
  container,
  collaterals = [],
  reportItems = [],
  language = 'en',
) {
  if (!(container instanceof HTMLElement)) {
    throw new TypeError('A valid map container is required.');
  }

  if (!window.L) {
    container.textContent =
      language === 'ar'
        ? 'تعذر تحميل مكتبة الخرائط. يرجى تحديث الصفحة.'
        : 'The map library could not be loaded. Please refresh the page.';

    return () => {};
  }

  const L = window.L;

  const existingMap = container._ccrLeafletMap;

  if (existingMap) {
    existingMap.remove();
    container._ccrLeafletMap = null;
  }

  container.replaceChildren();

  const mapElement = document.createElement('div');
  mapElement.className = 'ccr-map-canvas';
  mapElement.setAttribute(
    'aria-label',
    language === 'ar'
      ? 'خريطة مواقع الضمانات العقارية'
      : 'Collateral property locations map',
  );

  container.append(mapElement);

  const map = L.map(mapElement, {
    scrollWheelZoom: false,
    preferCanvas: true,
  }).setView(UAE_DEFAULT_CENTER, UAE_DEFAULT_ZOOM);

  container._ccrLeafletMap = map;

  L.tileLayer(TILE_URL, {
    attribution: TILE_ATTRIBUTION,
    maxZoom: 18,
  }).addTo(map);

  const items = Array.isArray(collaterals)
    ? collaterals
    : [];

  const reports = Array.isArray(reportItems)
    ? reportItems
    : [];

  const locatedItems = items.filter(validCoordinates);

  const markers = [];

  for (const collateral of locatedItems) {
    const reportItem = findReportItem(collateral, reports);
    const status = markerStatus(reportItem);

    const marker = L.circleMarker(
      [
        Number(collateral.latitude),
        Number(collateral.longitude),
      ],
      {
        radius: 8,
        color: '#FFFFFF',
        weight: 2,
        fillColor: MARKER_COLORS[status],
        fillOpacity: 0.95,
      },
    );

    marker.bindPopup(
      createPopupContent(collateral, reportItem, language),
    );

    marker.addTo(map);
    markers.push(marker);
  }

  if (markers.length > 0) {
    const group = L.featureGroup(markers);
    map.fitBounds(group.getBounds().pad(0.15), {
      maxZoom: 11,
    });
  } else {
    const message = document.createElement('p');

    message.className = 'ccr-map-empty';
    message.textContent =
      language === 'ar'
        ? 'لا توجد ضمانات بإحداثيات صالحة لعرضها على الخريطة.'
        : 'No collateral records with valid coordinates are available.';

    container.append(message);
  }

  map.invalidateSize();

  return () => {
    if (container._ccrLeafletMap === map) {
      map.remove();
      container._ccrLeafletMap = null;
    }
  };
}
