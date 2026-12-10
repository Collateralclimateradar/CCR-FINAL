// CCR — API Endpoint Registry
// Centralises frontend access to backend API routes.
// Keep route definitions aligned with the FastAPI backend.

import { request } from './client.js';
import { AI_TIMEOUT_MS } from '../config.js';

// ---------- Shared path helpers ----------

function requireId(value, name) {
  if (
    value === undefined ||
    value === null ||
    String(value).trim() === ''
  ) {
    throw new TypeError(`${name} is required.`);
  }

  return encodeURIComponent(String(value));
}

const org = (orgId) =>
  `/organizations/${requireId(orgId, 'Organization ID')}`;

const col = (orgId, collateralId) =>
  `${org(orgId)}/collaterals/${requireId(collateralId, 'Collateral ID')}`;

const loan = (orgId, loanId) =>
  `${org(orgId)}/loans/${requireId(loanId, 'Loan ID')}`;

const screening = (orgId, collateralId, screeningId) =>
  `${col(orgId, collateralId)}/climate-location-screenings/${requireId(screeningId, 'Screening ID')}`;

// ---------- Authentication ----------

export const authApi = {
  login: (email, password) =>
    request('/auth/login', {
      method: 'POST',
      json: { email, password },
      auth: false,
    }),

  me: () =>
    request('/auth/me'),
};

// ---------- Climate exposure ----------

export const exposureApi = {
  report: (orgId) =>
    request(`${org(orgId)}/collateral-climate-exposure`),
};

// ---------- Audit logs ----------

export const auditApi = {
  list: (
    orgId,
    {
      limit = 100,
      offset = 0,
      action,
      entityType,
    } = {},
  ) =>
    request(`${org(orgId)}/audit-logs`, {
      query: {
        limit,
        offset,
        action,
        entity_type: entityType,
      },
    }),
};

// ---------- Collateral management ----------

export const collateralApi = {
  list: (
    orgId,
    {
      limit = 100,
      offset = 0,
      includeArchived = false,
    } = {},
  ) =>
    request(`${org(orgId)}/collaterals`, {
      query: {
        limit,
        offset,
        include_archived: includeArchived ? 'true' : undefined,
      },
    }),

  // Create a collateral record.
  create: (orgId, payload) =>
    request(`${org(orgId)}/collaterals`, {
      method: 'POST',
      json: payload,
    }),

  get: (orgId, collateralId) =>
    request(col(orgId, collateralId)),

  valuations: (
    orgId,
    collateralId,
    { limit = 100, offset = 0 } = {},
  ) =>
    request(`${col(orgId, collateralId)}/valuations`, {
      query: { limit, offset },
    }),

  screeningStatus: (orgId, collateralId) =>
    request(`${col(orgId, collateralId)}/climate-location-screening-status`),

  screeningHistory: (
    orgId,
    collateralId,
    { page = 1, pageSize = 20 } = {},
  ) =>
    request(`${col(orgId, collateralId)}/climate-location-screenings`, {
      query: {
        page,
        page_size: pageSize,
      },
    }),

  screen: (orgId, collateralId, hazards) =>
    request(`${col(orgId, collateralId)}/climate-location-screening`, {
      method: 'POST',
      json: hazards ? { hazards } : {},
    }),

  analyze: (orgId, collateralId, screeningId) =>
    request(`${screening(orgId, collateralId, screeningId)}/ai-analysis`, {
      method: 'POST',
      timeoutMs: AI_TIMEOUT_MS,
    }),

  importPreview: (orgId, file) => {
    if (!(file instanceof File)) {
      throw new TypeError('A valid import file is required.');
    }

    const form = new FormData();
    form.append('file', file);

    return request(`${org(orgId)}/collaterals/import/preview`, {
      method: 'POST',
      form,
    });
  },

  importExecute: (orgId, file) => {
    if (!(file instanceof File)) {
      throw new TypeError('A valid import file is required.');
    }

    const form = new FormData();
    form.append('file', file);

    return request(`${org(orgId)}/collaterals/import`, {
      method: 'POST',
      form,
      timeoutMs: 120000,
    });
  },
};

// ---------- Climate assessments ----------

export const assessmentApi = {
  list: (
    orgId,
    {
      limit = 100,
      offset = 0,
      hazardType,
      collateralId,
    } = {},
  ) =>
    request(`${org(orgId)}/climate-assessments`, {
      query: {
        limit,
        offset,
        hazard_type: hazardType,
        collateral_id: collateralId,
      },
    }),
};

// ---------- Loan and collateral allocations ----------

export const loanApi = {
  allocations: (orgId, loanId) =>
    request(`${loan(orgId, loanId)}/collateral-allocations`),
};
