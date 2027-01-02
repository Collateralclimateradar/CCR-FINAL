// CCR — API Endpoint Registry
// Centralises frontend access to backend API routes.
// Keep route definitions aligned with the FastAPI backend.

import { request } from './client.js';
import { AI_TIMEOUT_MS, BATCH_TIMEOUT_MS } from '../config.js';

function id(value, name) {
  if (value === undefined || value === null || String(value).trim() === '') {
    throw new TypeError(`${name} is required.`);
  }
  return encodeURIComponent(String(value));
}

const org = (orgId) => `/organizations/${id(orgId, 'Organization ID')}`;
const col = (orgId, collateralId) =>
  `${org(orgId)}/collaterals/${id(collateralId, 'Collateral ID')}`;
const loan = (orgId, loanId) => `${org(orgId)}/loans/${id(loanId, 'Loan ID')}`;
const run = (orgId, runId) =>
  `${org(orgId)}/climate-screening-runs/${id(runId, 'Run ID')}`;

const post = (path, json, options) =>
  request(path, { method: 'POST', json, ...options });
const patch = (path, json) => request(path, { method: 'PATCH', json });

export const authApi = {
  login: (email, password, code) =>
    post('/auth/login', { email, password, ...(code ? { code } : {}) }, { auth: false }),
  me: () => request('/auth/me'),
  signOut: () => request('/auth/logout', { method: 'POST' }),
  changePassword: (currentPassword, newPassword) =>
    post('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  setUpTwoStep: (password) => post('/auth/two-step/setup', { current_password: password }),
  enableTwoStep: (code) => post('/auth/two-step/enable', { code }),
  disableTwoStep: (password, code) =>
    post('/auth/two-step/disable', { current_password: password, code }),
};

export const exposureApi = {
  report: (orgId) =>
    request(`${org(orgId)}/collateral-climate-exposure`, { timeoutMs: BATCH_TIMEOUT_MS }),
  one: (orgId, collateralId) =>
    request(`${org(orgId)}/collateral-climate-exposure/${id(collateralId, 'Collateral ID')}`),
  concentration: (orgId, groupBy) =>
    request(`${org(orgId)}/collateral-climate-exposure/concentration`, {
      query: { group_by: groupBy },
      timeoutMs: BATCH_TIMEOUT_MS,
    }),
  download: (orgId, format) =>
    request(`${org(orgId)}/collateral-climate-exposure/export`, {
      query: { format },
      as: 'file',
      timeoutMs: BATCH_TIMEOUT_MS,
    }),
};

const mizan = (orgId, testId) => `${org(orgId)}/mizan-tests/${id(testId, 'Test ID')}`;

function mizanForm({ portfolio, fromRecords, rates, hazard, isSynthetic, name }) {
  const form = new FormData();
  if (portfolio) form.append('portfolio', portfolio);
  if (fromRecords) form.append('from_records', 'true');
  if (rates) form.append('rates', rates);
  form.append('hazard', hazard);
  form.append('is_synthetic', String(isSynthetic));
  if (name) form.append('name', name);
  return form;
}

export const mizanApi = {
  demoFile: (orgId, name) =>
    request(`${org(orgId)}/mizan-tests/demo-files/${id(name, 'File name')}`, { as: 'file' }),
  preview: (orgId, test) =>
    request(`${org(orgId)}/mizan-tests/preview`, {
      method: 'POST', form: mizanForm(test), timeoutMs: BATCH_TIMEOUT_MS,
    }),
  create: (orgId, test) =>
    request(`${org(orgId)}/mizan-tests`, {
      method: 'POST', form: mizanForm(test), timeoutMs: BATCH_TIMEOUT_MS,
    }),
  list: (orgId, { limit, offset }) =>
    request(`${org(orgId)}/mizan-tests`, { query: { limit, offset }, as: 'page' }),
  get: (orgId, testId) => request(mizan(orgId, testId)),
  items: (orgId, testId, { view, limit, offset }) =>
    request(`${mizan(orgId, testId)}/items`, { query: { view, limit, offset }, as: 'page' }),
  uncoveredLoans: (orgId, testId, { limit, offset }) =>
    request(`${mizan(orgId, testId)}/uncovered-loans`, { query: { limit, offset }, as: 'page' }),
  download: (orgId, testId) =>
    request(`${mizan(orgId, testId)}/export`, { as: 'file', timeoutMs: BATCH_TIMEOUT_MS }),
};

const plans = (orgId, testId, planId) =>
  `${mizan(orgId, testId)}/coverage-plans${planId ? `/${id(planId, 'Plan')}` : ''}`;

export const planApi = {
  /** Let Climate Guard AI turn a written goal into the form. */
  readGoal: (orgId, testId, text) =>
    request(`${mizan(orgId, testId)}/coverage-goal`, {
      method: 'POST', json: { text }, timeoutMs: AI_TIMEOUT_MS,
    }),
  preview: (orgId, testId, goal) => post(`${plans(orgId, testId)}/preview`, goal),
  create: (orgId, testId, goal, language) =>
    request(plans(orgId, testId), { method: 'POST', json: goal, query: { language } }),
  list: (orgId, testId) => request(plans(orgId, testId)),
  get: (orgId, testId, planId) => request(plans(orgId, testId, planId)),
  writeMemo: (orgId, testId, planId, language) =>
    request(`${plans(orgId, testId, planId)}/ai-memo`, {
      method: 'POST', query: { language }, timeoutMs: AI_TIMEOUT_MS,
    }),
  saveMemo: (orgId, testId, planId, memo) =>
    request(`${plans(orgId, testId, planId)}/memo`, { method: 'PUT', json: { memo } }),
  reviewLoan: (orgId, testId, planId, rank, review) =>
    request(`${plans(orgId, testId, planId)}/reviews/${Number(rank)}`, { method: 'PUT', json: review }),
  approve: (orgId, testId, planId, memo) =>
    post(`${plans(orgId, testId, planId)}/approve`, { memo }),
};

const guidance = (orgId, path) => `${org(orgId)}/guidance/${path}`;

export const guidanceApi = {
  get: (orgId, kind, recordId) => request(guidance(orgId, `${kind}/${id(recordId, 'Record')}`)),
  auditWeek: (orgId) => request(guidance(orgId, 'audit-week')),
  explain: (orgId, path, language, json) =>
    post(guidance(orgId, path), json, { query: { language }, timeoutMs: AI_TIMEOUT_MS }),
};

export const briefApi = {
  get: (orgId, language) =>
    request(`${org(orgId)}/daily-brief`, { query: { language }, timeoutMs: BATCH_TIMEOUT_MS }),
  /** Ask Climate Guard AI to explain the brief. Returns the whole brief. */
  write: (orgId, language) =>
    request(`${org(orgId)}/daily-brief/narrative`, {
      method: 'POST', query: { language }, timeoutMs: AI_TIMEOUT_MS,
    }),
  /** action: done, later or show */
  update: (orgId, code, action) =>
    post(`${org(orgId)}/daily-brief/tasks/${id(code, 'Task')}`, { action }),
};

export const auditApi = {
  list: (orgId, { limit = 50, offset = 0, action, entityType, from, to } = {}) =>
    request(`${org(orgId)}/audit-logs`, {
      query: { limit, offset, action, entity_type: entityType, created_from: from, created_to: to },
      as: 'page',
    }),
  download: (orgId, { action, from, to } = {}) =>
    request(`${org(orgId)}/audit-logs/export`, {
      query: { action, created_from: from, created_to: to }, as: 'file', timeoutMs: BATCH_TIMEOUT_MS,
    }),
};

function uploadForm(file, { mapping, sheet } = {}) {
  const form = new FormData();
  form.append('file', file);
  if (mapping) form.append('mapping', JSON.stringify(mapping));
  if (sheet !== undefined) form.append('sheet', String(sheet));
  return form;
}

export const collateralApi = {
  list: (orgId, { limit = 50, offset = 0, q, includeArchived = false } = {}) =>
    request(`${org(orgId)}/collaterals`, {
      query: { limit, offset, q, include_archived: includeArchived ? 'true' : undefined },
      as: 'page',
    }),
  create: (orgId, payload) => post(`${org(orgId)}/collaterals`, payload),
  get: (orgId, collateralId) =>
    request(col(orgId, collateralId), { query: { include_archived: 'true' } }),
  update: (orgId, collateralId, changes) => patch(col(orgId, collateralId), changes),
  archive: (orgId, collateralId) =>
    request(col(orgId, collateralId), { method: 'DELETE' }),
  restore: (orgId, collateralId) => post(`${col(orgId, collateralId)}/restore`),
  valuations: (orgId, collateralId) =>
    request(`${col(orgId, collateralId)}/valuations`, { query: { include_archived: 'true' } }),
  addValuation: (orgId, collateralId, payload) =>
    post(`${col(orgId, collateralId)}/valuations`, payload),
  screeningHistory: (orgId, collateralId, { page = 1, pageSize = 5 } = {}) =>
    request(`${col(orgId, collateralId)}/climate-location-screenings`, {
      query: { page, page_size: pageSize },
    }),
  screen: (orgId, collateralId) =>
    post(`${col(orgId, collateralId)}/climate-location-screening`, {}, { timeoutMs: BATCH_TIMEOUT_MS }),
  analyze: (orgId, collateralId, screeningId, language) =>
    request(
      `${col(orgId, collateralId)}/climate-location-screenings/${id(screeningId, 'Screening ID')}/ai-analysis`,
      { method: 'POST', query: { language }, timeoutMs: AI_TIMEOUT_MS },
    ),
  /** Without a mapping, the server works out the sheet and the columns. */
  importAnalyze: (orgId, file, choices) =>
    request(`${org(orgId)}/collaterals/import/analyze`, {
      method: 'POST', form: uploadForm(file, choices), timeoutMs: BATCH_TIMEOUT_MS,
    }),
  importExecute: (orgId, file, mapping) =>
    request(`${org(orgId)}/collaterals/import`, {
      method: 'POST', form: uploadForm(file, { mapping }), timeoutMs: BATCH_TIMEOUT_MS,
    }),
};

function loanForm({ file, isSynthetic, columns }) {
  const form = new FormData();
  form.append('file', file);
  form.append('is_synthetic', String(isSynthetic));
  if (columns) form.append('columns', JSON.stringify(columns));
  return form;
}

export const loanApi = {
  importPreview: (orgId, upload) =>
    request(`${org(orgId)}/loans/import/preview`, {
      method: 'POST', form: loanForm(upload), timeoutMs: BATCH_TIMEOUT_MS,
    }),
  importExecute: (orgId, upload) =>
    request(`${org(orgId)}/loans/import`, {
      method: 'POST', form: loanForm(upload), timeoutMs: BATCH_TIMEOUT_MS,
    }),
  list: (orgId, { limit = 50, offset = 0, q, status } = {}) =>
    request(`${org(orgId)}/loans`, { query: { limit, offset, q, status }, as: 'page' }),
  get: (orgId, loanId) => request(loan(orgId, loanId)),
  create: (orgId, payload) => post(`${org(orgId)}/loans`, payload),
  update: (orgId, loanId, changes) => patch(loan(orgId, loanId), changes),
  integrity: (orgId) => request(`${org(orgId)}/loan-collateral-integrity`),
  allocations: (orgId, loanId) => request(`${loan(orgId, loanId)}/collateral-allocations`),
  allocate: (orgId, loanId, payload) =>
    post(`${loan(orgId, loanId)}/collateral-allocations`, payload),
  changeAllocation: (orgId, loanId, allocationId, amount) =>
    patch(`${loan(orgId, loanId)}/collateral-allocations/${id(allocationId, 'Allocation ID')}`, {
      allocated_exposure_amount: amount,
    }),
  releaseAllocation: (orgId, loanId, allocationId) =>
    request(`${loan(orgId, loanId)}/collateral-allocations/${id(allocationId, 'Allocation ID')}`, {
      method: 'DELETE',
    }),
};

export const screeningApi = {
  policy: (orgId) => request(`${org(orgId)}/climate-screening-policy`),
  setPolicy: (orgId, maxAgeDays) =>
    patch(`${org(orgId)}/climate-screening-policy`, { max_age_days: maxAgeDays }),
  runs: (orgId) => request(`${org(orgId)}/climate-screening-runs`),
  start: (orgId, scope) => post(`${org(orgId)}/climate-screening-runs`, { scope }),
  items: (orgId, runId, { status, limit = 50, offset = 0 } = {}) =>
    request(`${run(orgId, runId)}/items`, { query: { status, limit, offset }, as: 'page' }),
  process: (orgId, runId, signal) =>
    request(`${run(orgId, runId)}/process`, {
      method: 'POST', query: { limit: 10 }, timeoutMs: BATCH_TIMEOUT_MS, signal,
    }),
  cancel: (orgId, runId) => post(`${run(orgId, runId)}/cancel`),
  retry: (orgId, runId) => post(`${run(orgId, runId)}/retry`),
};

export const userApi = {
  list: (orgId) => request(`${org(orgId)}/users`),
  create: (orgId, payload) => post(`${org(orgId)}/users`, payload),
  update: (orgId, userId, changes) =>
    patch(`${org(orgId)}/users/${id(userId, 'User ID')}`, changes),
  resetPassword: (orgId, userId) =>
    post(`${org(orgId)}/users/${id(userId, 'User ID')}/reset-password`),
  resetTwoStep: (orgId, userId) =>
    post(`${org(orgId)}/users/${id(userId, 'User ID')}/reset-two-step`),
  policy: (orgId) => request(`${org(orgId)}/sign-in-policy`),
  setPolicy: (orgId, requireTwoStep) =>
    patch(`${org(orgId)}/sign-in-policy`, { require_two_step: requireTwoStep }),
};

export const platformApi = {
  banks: () => request('/platform-admin/organizations'),
  onboard: (payload) => post('/platform-admin/organizations', payload),
  setActive: (bankId, isActive) =>
    patch(`/platform-admin/organizations/${id(bankId, 'Organization ID')}`, { is_active: isActive }),
  addAdmin: (bankId, payload) =>
    post(`/platform-admin/organizations/${id(bankId, 'Organization ID')}/admins`, payload),
  renewAdminPassword: (bankId, payload) =>
    post(`/platform-admin/organizations/${id(bankId, 'Organization ID')}/admins/renew-temporary-password`, payload),
  resetAdminTwoStep: (bankId, payload) =>
    post(`/platform-admin/organizations/${id(bankId, 'Organization ID')}/admins/reset-two-step`, payload),
};
