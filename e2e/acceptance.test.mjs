// CCR acceptance tests: the web app in Chromium against the real API.
//
//   DATABASE_URL=postgresql+psycopg://…/ccr_e2e python e2e/server.py &
//   node --test e2e/acceptance.test.mjs
//
// The steps form one story and run in order. Set SCREENSHOTS to a folder to
// save an image of every page, size, language and theme.

import assert from 'node:assert/strict';
import { mkdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { after, before, describe, test } from 'node:test';

const { chromium } = createRequire(import.meta.url)('playwright');

const WEB = 'http://localhost:8701';
const SHOTS = process.env.SCREENSHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const PLATFORM = { email: 'platform@ccr-e2e.com', password: 'Acceptance-Platform-7291' };
const accounts = {};
const NEW_PASSWORD = 'Orchard-Lantern-5530';

let browser;
let context;
let page;
const problems = [];

/** A fresh browser profile. Console errors and failed scripts fail the run. */
async function open({ lang = 'en', theme = 'light', viewport = { width: 1440, height: 900 }, ...options } = {}) {
  const ctx = await browser.newContext({ viewport, acceptDownloads: true, ...options });
  await ctx.addInitScript(([l, th]) => {
    if (!localStorage.getItem('ccr.lang')) localStorage.setItem('ccr.lang', l);
    if (!localStorage.getItem('ccr.theme')) localStorage.setItem('ccr.theme', th);
  }, [lang, theme]);
  // The map background is a public service. The tests do not depend on it.
  await ctx.route(/tile\.openstreetmap\.org/, (route) => route.abort());
  const created = await ctx.newPage();
  created.setDefaultTimeout(8000);
  created.on('pageerror', (error) => problems.push(`page error: ${error.message}`));
  created.on('dialog', (dialog) => { problems.push(`script dialog: ${dialog.message()}`); dialog.dismiss(); });
  created.on('console', (message) => {
    // The browser logs every 4xx response. Those are asserted where they matter.
    if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) problems.push(message.text());
  });
  return created;
}

async function signIn(target, { email, password }, path = '/') {
  await target.goto(`${WEB}${path}`);
  await target.fill('input[name=email]', email);
  await target.fill('input[name=password]', password);
  await target.click('button[type=submit]');
}

const signOut = async () => {
  await page.click('.account summary');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.waitForSelector('input[name=email]');
};

const go = async (path, heading) => {
  await page.goto(`${WEB}/#/${path}`);
  await page.getByRole('heading', { level: 1, name: heading }).waitFor();
};
const dialog = () => page.locator('dialog[open]');
const fillDialog = async (values) => {
  for (const [name, value] of Object.entries(values)) {
    const control = dialog().locator(`[name="${name}"]`);
    if (await control.evaluate((node) => node.tagName) === 'SELECT') await control.selectOption(value);
    else await control.fill(value);
  }
};
const submitDialog = () => dialog().locator('button[type=submit]').click();
const dialogClosed = () => page.waitForFunction(() => !document.querySelector('dialog[open]'));

/** Read the one-time password dialog, then complete the first sign-in. */
async function activate(email) {
  const password = await page.getByTestId('temporary-password').textContent();
  const first = await open();
  await signIn(first, { email, password });
  await first.getByRole('heading', { name: 'Change password' }).waitFor();
  await first.fill('input[name=current]', password);
  await first.fill('input[name=next]', NEW_PASSWORD);
  await first.fill('input[name=repeat]', NEW_PASSWORD);
  await first.click('button[type=submit]');
  await first.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  await first.context().close();
  await page.keyboard.press('Escape');
  await dialogClosed();
  return { email, password: NEW_PASSWORD };
}

// Later steps need the records of earlier ones. After a failure, they fail at
// once instead of each waiting for something that cannot appear.
let brokenStep = null;
const step = (name, run) => test(name, async () => {
  assert.equal(brokenStep, null, `not run, because this step failed: ${brokenStep}`);
  try {
    await run();
  } catch (error) {
    brokenStep = name;
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/failure.png` }).catch(() => {});
    throw error;
  }
});

before(async () => {
  browser = await chromium.launch();
  page = await open();
  context = page.context();
});
after(async () => { await browser.close(); });

step('a wrong password is refused with a clear message', async () => {
  await signIn(page, { ...PLATFORM, password: 'wrong-password' });
  await page.getByRole('alert').filter({ hasText: 'incorrect' }).waitFor();
});

step('a platform administrator onboards a bank', async () => {
  await signIn(page, PLATFORM);
  await page.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  assert.equal(await page.locator('[data-route=audit]').count(), 0);
  assert.equal(await page.locator('[data-route=users]').count(), 0);

  await go('banks', 'Banks');
  for (const [key, name] of [['admin', 'Falcon Bank'], ['other', 'Dhow Bank']]) {
    await page.getByRole('button', { name: 'Add bank' }).click();
    await fillDialog({ name, admin_full_name: `${name} Administrator`, admin_email: `${key}@ccr-e2e.com` });
    await submitDialog();
    accounts[key] = await activate(`${key}@ccr-e2e.com`);
  }
  await page.getByRole('cell', { name: 'Falcon Bank' }).waitFor();
});

step('a platform administrator tries the bank tools with demo data only', async () => {
  await go('collaterals', 'Real estate collateral');
  await page.getByText('Use demo data only').waitFor();
  await page.getByRole('link', { name: 'Import file' }).click();
  await page.setInputFiles('#ccr-import-file', {
    name: 'trial.csv', mimeType: 'text/csv',
    buffer: Buffer.from('external_ref,property_type,country_code,region,city,latitude,longitude\nTRY-1,villa,AE,Dubai,Dubai,25.2,55.27\n'),
  });
  const kind = page.getByLabel('Is the data in this file real or for a demo?');
  await kind.waitFor();
  assert.deepEqual(await kind.locator('option').allTextContents(), ['Choose', 'Demo data']);
  await kind.selectOption('demo');
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/platform-import.png`, fullPage: true });
  await page.getByRole('button', { name: 'Confirm and continue' }).click();
  await page.getByRole('button', { name: 'Import 1 rows' }).click();
  await page.getByText('Imported 1 of 1 rows').waitFor();
  await page.getByRole('button', { name: 'Start climate screening' }).click();
  await page.getByText('Screened: 1, Failed: 0').waitFor();

  await go('collaterals', 'Real estate collateral');
  await page.getByRole('link', { name: 'TRY-1' }).click();
  await page.getByRole('button', { name: 'Edit' }).click();
  assert.equal(await dialog().locator('[name=is_synthetic]').isDisabled(), true);
  await fillDialog({ city: 'Deira' });
  await submitDialog();
  await page.getByText('Deira').first().waitFor();
  await page.getByRole('button', { name: 'Archive' }).click();
  await dialog().getByRole('button', { name: 'Archive' }).click();
  await page.getByRole('button', { name: 'Restore' }).click();
  await page.getByRole('button', { name: 'Archive' }).waitFor();

  await go('loans', 'Loans');
  await page.getByRole('button', { name: 'Add loan' }).click();
  await fillDialog({ external_ref: 'TRY-LOAN', original_amount: '1000', outstanding_balance: '900', origination_date: '2025-01-01' });
  await submitDialog();
  await page.getByRole('heading', { level: 1, name: 'TRY-LOAN' }).waitFor();
  await signOut();
});

step('a bank administrator adds an analyst and a viewer', async () => {
  await signIn(page, accounts.admin);
  await page.getByText('Falcon Bank', { exact: true }).waitFor();
  await go('users', 'Users');
  for (const role of ['analyst', 'viewer']) {
    await page.getByRole('button', { name: 'Add user' }).click();
    await fillDialog({ full_name: `Falcon ${role}`, email: `${role}@ccr-e2e.com`, role });
    await submitDialog();
    accounts[role] = await activate(`${role}@ccr-e2e.com`);
  }
  await go('screening', 'Portfolio climate screening');
  await page.getByRole('button', { name: 'Change policy' }).click();
  await fillDialog({ days: '180' });
  await submitDialog();
  await page.getByText('expires after 180 days').waitFor();
  await signOut();
});

step('an analyst imports collateral and sees every problem first', async () => {
  await signIn(page, accounts.analyst);
  await page.getByText('Start by adding collateral').waitFor();
  assert.equal(await page.locator('[data-route=users]').count(), 0);

  await go('collaterals/import', 'Import collateral');
  const [template] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download template' }).click(),
  ]);
  assert.equal(template.suggestedFilename(), 'ccr-collateral-template.csv');

  // A bank's own file: a title, other column names, and a column that must not be imported.
  const header = 'Falcon Bank portfolio\nرقم العقار,نوع العقار,Country,الإمارة,Town or area,خط العرض,خط الطول,Owner name';
  const places = [['Dubai', 25.2, 55.27], ['Abu Dhabi', 24.45, 54.38], ['Ras Al Khaimah', 25.79, 55.94]];
  const rows = Array.from({ length: 24 }, (_, index) => {
    const [city, latitude, longitude] = places[index % 3];
    return `COL-${String(index + 1).padStart(3, '0')},${[index ? 'villa' : 'قصر', 'شقة', 'office'][index % 3]},UAE,${city},${city},${(latitude + index / 500).toFixed(6)},${(longitude + index / 700).toFixed(6)},Private Person`;
  });
  rows.push('COL-025,villa,UAE,Dubai,Dubai,,,Private Person');
  rows.push('COL-026,villa,UAE,Dubai,Dubai,55.27,25.2,Private Person');
  rows.push('COL-027,villa,AE,Dubai,Dubai,abc,55.2,true');
  await page.setInputFiles('#ccr-import-file', {
    name: 'portfolio.csv', mimeType: 'text/csv', buffer: Buffer.from([header, ...rows].join('\n')),
  });
  // The model was not certain about one column, and nobody said whether the data is real.
  const place = page.getByLabel('What does the column “Town or area” hold?');
  assert.equal(await place.inputValue(), 'city');
  assert.equal(await page.getByRole('button', { name: /^Import \d+ rows/ }).count(), 0);
  await page.getByRole('button', { name: 'Confirm and continue' }).click();
  await page.getByText('Say whether the data is real or for a demo.').waitFor();
  await page.getByLabel('Is the data in this file real or for a demo?').selectOption('demo');
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/import-questions.png`, fullPage: true });
  await page.getByRole('button', { name: 'Confirm and continue' }).click();
  await page.getByText('26 of 27 rows are ready').waitFor();
  await page.getByText('Nothing is saved yet').waitFor();
  await page.getByText('1 of them have coordinates outside the UAE').waitFor();
  await page.getByText('Review the columns (7 of 8 will be imported)').click();
  assert.equal(await page.getByLabel('Property type “قصر”').inputValue(), 'villa');
  assert.equal(await page.getByLabel('Content of the column “Owner name”').inputValue(), '');
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/import-review.png`, fullPage: true });
  await page.getByRole('button', { name: 'Import 26 rows' }).click();
  await page.getByText('Imported 26 of 27 rows').waitFor();
});

step('a workbook opens on the sheet that holds the collateral', async () => {
  await go('collaterals/import', 'Import collateral');
  const response = await fetch(`${WEB}/test/bank-file.xlsx`);
  await page.setInputFiles('#ccr-import-file', {
    name: 'bank.xlsx', mimeType: 'application/octet-stream', buffer: Buffer.from(await response.arrayBuffer()),
  });
  const sheet = page.getByLabel('Sheet that holds the collateral');
  await page.getByText('1 are not real estate').waitFor();
  await page.getByText('1 of 2 rows are ready. 0 have errors').waitFor();
  assert.equal(await sheet.locator('option:checked').textContent(), 'Main data');
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/import-sheet.png`, fullPage: true });

  await sheet.selectOption('Data guide');
  await page.getByLabel('Which column is: Collateral reference?').waitFor();
  assert.equal(await sheet.locator('option:checked').textContent(), 'Data guide');
});

step('an analyst adds, corrects and finds a collateral record', async () => {
  await go('collaterals', 'Real estate collateral');
  await page.getByRole('button', { name: 'Add collateral' }).click();
  await fillDialog({ external_ref: 'COL-100', property_type: 'villa', city: 'Dubai', region: 'Dubai', latitude: '55.27', longitude: '25.2' });
  await submitDialog();
  await dialog().getByText('look swapped').waitFor();
  await fillDialog({ latitude: '25.2', longitude: '55.27' });
  await submitDialog();
  await page.getByRole('heading', { level: 1, name: 'COL-100' }).waitFor();

  await page.getByRole('button', { name: 'Edit' }).click();
  await fillDialog({ city: 'Jumeirah' });
  await submitDialog();
  await page.getByText('Jumeirah').first().waitFor();

  await go('collaterals', 'Real estate collateral');
  await page.fill('input[type=search]', 'Jumeirah');
  await page.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1);
  await page.fill('input[type=search]', '');
});

step('an outdated edit is refused, not silently overwritten', async () => {
  await page.getByRole('link', { name: 'COL-100' }).click();
  await page.getByRole('button', { name: 'Edit' }).click();

  const other = await open();
  await signIn(other, accounts.admin);
  await other.getByText('Falcon Bank', { exact: true }).waitFor();
  await other.goto(page.url());
  await other.getByRole('button', { name: 'Edit' }).click();
  await other.locator('dialog[open] [name=city]').fill('Deira');
  await other.locator('dialog[open] button[type=submit]').click();
  await other.getByText('Deira').first().waitFor();
  await other.context().close();

  await fillDialog({ city: 'Lost update' });
  await submitDialog();
  await dialog().getByText('changed by someone else').waitFor();
  await page.keyboard.press('Escape');
});

step('an outage pauses screening, keeps results and can be continued', async () => {
  await fetch(`${WEB}/test/climate-source/off`, { method: 'POST' });
  await go('screening', 'Portfolio climate screening');
  await page.getByRole('button', { name: 'Screen what needs it' }).click();
  await page.getByText('is not responding').waitFor();

  await fetch(`${WEB}/test/climate-source/on`, { method: 'POST' });
  await page.reload();
  await page.getByText('This screening is not finished').waitFor();
  await page.getByRole('button', { name: 'Continue screening' }).click();
  // Work goes on while the user looks at another page.
  await go('loans', 'Loans');
  await go('screening', 'Portfolio climate screening');
  await page.getByRole('button', { name: 'Screen what needs it' }).waitFor();
  await page.getByText('27 of 27 collateral records').waitFor();

  await page.getByLabel('Filter by status').selectOption('skipped');
  await page.getByRole('link', { name: 'COL-025' }).waitFor();
});

step('coordinates outside the UAE use the written emirate, and every page says so', async () => {
  await go('screening', 'Portfolio climate screening');
  await page.getByText('1 of them have coordinates outside the UAE').waitFor();
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/stated-screening.png`, fullPage: true });
  await page.getByLabel('Filter by status').selectOption('succeeded');
  await page.getByRole('row', { name: /COL-026.*written emirate/ }).waitFor();

  await page.getByRole('link', { name: 'Review these locations' }).click();
  await page.getByRole('heading', { level: 1, name: 'Climate exposure' }).waitFor();
  const row = page.getByRole('region', { name: 'Exposure by collateral' }).locator('tbody tr');
  await row.getByText('Check location').waitFor();
  assert.equal(await row.count(), 1);
  assert.equal(await page.getByLabel('View').inputValue(), 'location');
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/stated-exposure.png`, fullPage: true });

  await row.getByRole('link', { name: 'COL-026' }).click();
  await page.getByText('this screening uses the emirate written in the record: Dubai').waitFor();
  await page.getByText('By the written emirate: Dubai').waitFor();
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/stated-record.png`, fullPage: true });

  await go('overview', 'Overview');
  await page.getByText('1 locations need a review').waitFor();
});

step('loan allocations can never exceed the outstanding balance', async () => {
  await go('loans', 'Loans');
  await page.getByRole('button', { name: 'Add loan' }).click();
  await fillDialog({ external_ref: 'LN-001', borrower_reference: 'CUS-9', original_amount: '2000000', outstanding_balance: '1500000', origination_date: '2024-03-01' });
  await submitDialog();
  await page.getByRole('heading', { level: 1, name: 'LN-001' }).waitFor();

  const link = async (reference, amount) => {
    await page.getByRole('button', { name: 'Link collateral' }).click();
    await fillDialog({ reference, amount });
    await submitDialog();
  };
  await link('COL-001', '900000');
  await dialogClosed();
  await link('COL-002', '700000');
  await dialog().getByRole('alert').filter({ hasText: 'exceed' }).waitFor();
  await fillDialog({ amount: '600000' });
  await submitDialog();
  await dialogClosed();
  await page.getByRole('link', { name: 'COL-002' }).waitFor();
  assert.ok(await page.getByRole('button', { name: 'Link collateral' }).isDisabled());

  await page.getByRole('button', { name: 'Edit' }).first().click();
  await fillDialog({ status: 'closed' });
  await submitDialog();
  await dialog().getByText('Release this loan').waitFor();
  await page.keyboard.press('Escape');

  await page.getByRole('row', { name: /COL-002/ }).getByRole('button', { name: 'Release' }).click();
  await dialog().getByRole('button', { name: 'Release allocation' }).click();
  await dialogClosed();
  await page.getByRole('link', { name: 'COL-002' }).waitFor({ state: 'detached' });

  await go('loans', 'Loans');
  await page.getByText('Loans checked: 1. Allocations checked: 1.').waitFor();
});

step('the collateral page links hazards, valuation and exposure, and AI text stays text', async () => {
  await go('collaterals', 'Real estate collateral');
  await page.fill('input[type=search]', 'COL-001');
  await page.getByRole('link', { name: 'COL-001' }).click();
  // The single marker is at the center of the map.
  const map = page.locator('.ccr-map-canvas');
  await map.scrollIntoViewIfNeeded();
  const box = await map.boundingBox();
  const layer = await map.locator('canvas').boundingBox();
  assert.ok(layer.width >= box.width, 'the marker layer covers the map');
  await page.mouse.click(layer.x + layer.width / 2, layer.y + layer.height / 2);
  await map.locator('.ccr-map-popup').getByText('Flooding: Moderate').waitFor();

  await page.getByRole('button', { name: 'Add valuation' }).click();
  await fillDialog({ value_amount: '1800000', valuation_date: '2026-01-15', source: 'Independent valuer' });
  await submitDialog();
  await page.getByText('50%', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Explain with AI' }).click();
  await dialog().getByText('<img src=x onerror=alert(1)>').waitFor();
  assert.equal(await dialog().locator('.analysis img').count(), 0);
  await page.keyboard.press('Escape');
});

step('exposure can be grouped, filtered and downloaded', async () => {
  await go('overview', 'Overview');
  await page.locator('.ccr-map-status').getByText('Outside the UAE, check their coordinates: 1').waitFor();

  await go('exposure', 'Climate exposure');
  await page.getByRole('region', { name: 'Exposure concentration' }).getByRole('cell', { name: 'Ras Al Khaimah', exact: true }).waitFor();
  await page.getByLabel('Group by').selectOption('property_type');
  await page.getByRole('columnheader', { name: 'Property type' }).waitFor();
  await page.getByLabel('View').selectOption('linked');
  await page.getByRole('link', { name: 'COL-001' }).waitFor();
  for (const [name, extension] of [['Download CSV', 'csv'], ['Download Excel', 'xlsx']]) {
    const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name }).click()]);
    assert.match(file.suggestedFilename(), new RegExp(`\\.${extension}$`));
  }
});

step('a level next to a property says that it describes the emirate', async () => {
  const view = await open();
  await signIn(view, accounts.analyst);
  const levels = view.locator('.hazards li');
  const openRecord = async (reference) => {
    await view.goto(`${WEB}/#/collaterals`);
    await view.fill('input[type=search]', reference);
    await view.getByRole('link', { name: reference, exact: true }).click();
    await view.getByRole('heading', { level: 1, name: reference }).waitFor();
    await levels.first().waitFor();
  };

  await openRecord('COL-001');
  assert.deepEqual(await levels.allInnerTexts().then((all) => all.map((text) => text.replace(/\s+/g, ' '))), [
    'Flooding Moderate for the emirate',
    'Coastal hazards Low for the emirate',
    'Extreme heat High for the emirate',
  ]);
  await view.getByText('Levels describe the whole emirate, not where rainwater collects locally. The risk at this property may be higher or lower.').waitFor();
  await view.getByRole('region', { name: 'Screening history' }).getByRole('columnheader', { name: 'Flooding (emirate level)' }).waitFor();
  const map = view.locator('.ccr-map-canvas');
  await map.scrollIntoViewIfNeeded();
  const layer = await map.locator('canvas').boundingBox();
  await view.mouse.click(layer.x + layer.width / 2, layer.y + layer.height / 2);
  await map.locator('.ccr-map-popup').getByText('Coastal hazards: Low for the emirate').waitFor();
  await map.locator('.ccr-map-popup').getByText('Not an assessment of this property.').waitFor();

  // The longest level stays inside its card on the narrowest phone.
  await openRecord('COL-002');
  await levels.getByText('Very high for the emirate').waitFor();
  await view.setViewportSize({ width: 320, height: 640 });
  assert.ok(await levels.evaluateAll((all) => all.every((item) => {
    const card = item.closest('.card__body').getBoundingClientRect();
    return [...item.children].every((child) => {
      const box = child.getBoundingClientRect();
      return box.left >= card.left && box.right <= card.right;
    });
  })), 'a level leaves its card');
  await view.setViewportSize({ width: 1440, height: 900 });

  // Without coordinates there is no result, so there is no emirate level.
  await openRecord('COL-025');
  assert.equal(await levels.filter({ hasText: 'Not screened' }).count(), 3);
  assert.equal(await levels.filter({ hasText: 'emirate' }).count(), 0);

  await view.goto(`${WEB}/#/exposure`);
  const table = view.getByRole('region', { name: 'Exposure by collateral' });
  for (const hazard of ['Flooding', 'Coastal hazards', 'Extreme heat']) {
    await table.getByRole('columnheader', { name: `${hazard} (emirate level)`, exact: true }).waitFor();
  }

  // No source gives these yet: an unknown level, and a level for the point itself.
  await view.route('**/collateral-climate-exposure/*-*', async (route) => {
    const response = await route.fetch();
    const report = await response.json();
    for (const hazard of report.hazards) {
      if (hazard.hazard === 'flood') hazard.level = 'unknown';
      if (hazard.hazard === 'coastal') hazard.assessment_scope = 'point';
    }
    await route.fulfill({ response, json: report });
  });
  await openRecord('COL-001');
  assert.deepEqual(await levels.allInnerTexts().then((all) => all.map((text) => text.replace(/\s+/g, ' '))), [
    'Flooding Unknown',
    'Coastal hazards Low',
    'Extreme heat High for the emirate',
  ]);
  await view.context().close();
});

step('a licensed key adds satellite imagery, and streets stay available', async () => {
  const view = await open();
  const pixel = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
  const tiles = [];
  await view.route('https://ibasemaps-api.arcgis.com/**', (route) => {
    tiles.push(route.request().url());
    return route.fulfill({ contentType: 'image/png', body: pixel });
  });
  await signIn(view, accounts.analyst, '/?map-key=test-key');
  await view.locator('.ccr-map-container img.leaflet-tile-loaded').first().waitFor();
  assert.match(tiles[0], /World_Imagery.*token=test-key/);
  await view.locator('.leaflet-control-layers').hover();
  await view.getByText('Streets').waitFor();
  await view.context().close();
});

step('the audit log shows who changed what', async () => {
  await go('audit', 'Audit log');
  await page.getByLabel('Action').selectOption('collateral.updated');
  await page.getByRole('button', { name: 'View details' }).first().click();
  await dialog().getByText('Deira').waitFor();
  await page.keyboard.press('Escape');
  await signOut();
});

step('a viewer can read everything and change nothing', async () => {
  await signIn(page, accounts.viewer);
  await page.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  await go('collaterals', 'Real estate collateral');
  await page.getByRole('link', { name: 'COL-001' }).waitFor();
  const url = await page.getByRole('link', { name: 'COL-001' }).getAttribute('href');
  accounts.falconRecord = url;
  for (const [path, heading] of [['collaterals', 'Real estate collateral'], ['loans', 'Loans'], [url.slice(2), 'COL-001'], ['screening', 'Portfolio climate screening']]) {
    await go(path, heading);
    await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('main .btn--primary, main .btn--danger').count(), 0, path);
    assert.equal(await page.getByRole('button', { name: /^(Edit|Add|Archive|Change|Explain|Release)/ }).count(), 0, path);
  }
  await page.goto(`${WEB}/#/users`);
  await page.getByText('You do not have access to this page').waitFor();
  await signOut();
});

step('another bank sees nothing of this bank', async () => {
  await signIn(page, accounts.other);
  await page.getByText('Start by adding collateral').waitFor();
  await page.goto(`${WEB}/${accounts.falconRecord}`);
  // One message, not one for each part of the page.
  await page.getByText('Data could not be loaded').waitFor();
  assert.equal(await page.getByText('COL-001').count(), 0);
  await signOut();
});

step('deactivating a user ends the open session', async () => {
  const analyst = await open();
  await signIn(analyst, accounts.analyst);
  await analyst.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  await signIn(page, accounts.admin);
  await page.getByText('Falcon Bank', { exact: true }).waitFor();

  // Only an administrator can bring an archived record back.
  await go('collaterals', 'Real estate collateral');
  await page.getByRole('link', { name: 'COL-100' }).click();
  await page.getByRole('button', { name: 'Archive' }).click();
  await dialog().getByRole('button', { name: 'Archive' }).click();
  await page.getByText('This collateral is archived').waitFor();
  await go('collaterals', 'Real estate collateral');
  await page.getByRole('link', { name: 'COL-001' }).waitFor();
  assert.equal(await page.getByRole('link', { name: 'COL-100' }).count(), 0);
  await page.getByLabel('Show archived').check();
  await page.getByRole('link', { name: 'COL-100' }).click();
  await page.getByRole('button', { name: 'Restore' }).click();
  await page.getByRole('button', { name: 'Archive' }).waitFor();

  await go('users', 'Users');
  const row = page.getByRole('row', { name: /analyst@ccr-e2e.com/ });
  await row.getByRole('button', { name: 'Deactivate' }).click();
  await dialog().getByRole('button', { name: 'Deactivate account' }).click();
  await row.getByText('Deactivated').waitFor();
  await analyst.click('[data-route=loans]');
  await analyst.waitForSelector('input[name=email]');
  await analyst.context().close();
  await row.getByRole('button', { name: 'Activate' }).click();
  await dialog().getByRole('button', { name: 'Activate account' }).click();
  await dialogClosed();
});

step('language and theme change without losing the page', async () => {
  await go('exposure', 'Climate exposure');
  await page.locator('.topbar .prefs button').first().click();
  await page.getByRole('heading', { level: 1, name: 'التعرّض المناخي' }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.dir), 'rtl');
  await page.locator('.topbar .prefs button').nth(1).click();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'dark');
  await page.reload();
  await page.getByRole('heading', { level: 1, name: 'التعرّض المناخي' }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'dark');
});

step('the map keeps every location in view when the screen turns', async () => {
  const view = await open();
  await signIn(view, accounts.admin);
  await view.goto(`${WEB}/#/loans`);
  await view.getByRole('heading', { level: 1, name: 'Loans' }).waitFor();
  await view.evaluate(() => {
    const create = window.L.map;
    window.L.map = (...args) => { window.testMap = create(...args); return window.testMap; };
  });
  await view.goto(`${WEB}/#/overview`);
  await view.locator('.ccr-map-canvas canvas').waitFor();
  const hidden = () => view.evaluate(() => {
    const count = [];
    window.testMap.eachLayer((layer) => {
      if (!layer.getLatLng || layer.getLatLng().lat > 27) return;
      const point = window.testMap.latLngToContainerPoint(layer.getLatLng());
      const size = window.testMap.getSize();
      if (point.x < 8 || point.y < 8 || point.x > size.x - 8 || point.y > size.y - 8) count.push(point);
    });
    return count.length;
  });
  for (const size of [{ width: 820, height: 1180 }, { width: 390, height: 844 }, { width: 320, height: 640 }]) {
    await view.setViewportSize(size);
    await view.waitForTimeout(300);
    assert.equal(await hidden(), 0, `locations outside the map at ${size.width}px`);
  }
  await view.context().close();
});

step('Arabic shows the emirates in Arabic, and finds them', async () => {
  const view = await open({ lang: 'ar' });
  await signIn(view, accounts.admin);
  await view.waitForSelector('.stat');
  await view.goto(`${WEB}/#/collaterals`);
  await view.getByRole('cell', { name: 'أبوظبي' }).first().waitFor();
  await view.fill('input[type=search]', 'رأس الخيمة');
  await view.waitForFunction(() => document.querySelectorAll('tbody tr').length === 8);

  await view.goto(`${WEB}/${accounts.falconRecord}`);
  await view.getByText('متوسط على مستوى الإمارة').waitFor();
  await view.getByText('يصف التصنيف الإمارة كلها، ولا يبيّن أين تتجمع مياه الأمطار محليًا. وقد يكون الخطر على هذا العقار أعلى أو أقل.').waitFor();
  await view.goto(`${WEB}/#/exposure`);
  await view.getByRole('columnheader', { name: 'الفيضانات (مستوى الإمارة)' }).waitFor();
  await view.context().close();
});

// Set AXE to the path of axe.min.js to check WCAG 2.1 A and AA as well.
const axeSource = process.env.AXE ? readFileSync(process.env.AXE, 'utf8') : '';
const accessibility = new Set();

const DEVICES = {
  desktop: { width: 1440, height: 900 },
  laptop: { width: 1280, height: 720 },
  ipad: { width: 820, height: 1180 },
  'ipad-landscape': { width: 1180, height: 820 },
  mobile: { width: 390, height: 844 },
  'small-mobile': { width: 320, height: 640 },
};

describe('layout', { concurrency: 4 }, () => {
for (const lang of ['ar', 'en']) {
  for (const theme of ['light', 'dark']) {
    step(`every page fits every screen (${lang}, ${theme})`, async () => {
      const view = await open({ lang, theme, deviceScaleFactor: SHOTS ? 2 : 1 });
      await signIn(view, accounts.admin);
      await view.waitForSelector('.stat');
      const record = accounts.falconRecord.slice(2);
      await view.goto(`${WEB}/#/loans`);
      const loan = (await view.getByRole('link', { name: 'LN-001' }).first().getAttribute('href')).slice(2);
      const pages = ['overview', 'collaterals', record, 'collaterals/import', 'loans', loan, 'screening', 'exposure', 'audit', 'users'];

      for (const path of pages) {
        await view.setViewportSize(DEVICES.desktop);
        await view.goto(`${WEB}/#/${path}`);
        await view.waitForLoadState('networkidle');
        await view.waitForFunction(() => !document.querySelector('.skeleton, [aria-busy=true]'));
        assert.equal(await view.locator('.state--error').count(), 0, path);
        if (process.env.AXE) {
          await view.evaluate(axeSource);
          const { violations } = await view.evaluate(() => window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] }));
          violations.forEach((v) => accessibility.add(`${v.id} (${v.impact}): ${v.nodes[0].html.slice(0, 160)} ${v.nodes[0].any?.[0]?.message ?? ''}`));
        }
        const name = path.replace(/\/.*-.*/, '-detail').replace('/', '-');

        for (const [device, size] of Object.entries(DEVICES)) {
          await view.setViewportSize(size);
          const wide = await view.evaluate(() => {
            const root = document.documentElement;
            if (root.scrollWidth <= root.clientWidth) return null;
            return [...document.querySelectorAll('main *, .topbar *')]
              .filter((node) => !node.closest('.table-wrap, .ccr-map-container'))
              .filter((node) => { const box = node.getBoundingClientRect(); return box.right > root.clientWidth + 1 || box.left < -1; })
              .slice(0, 3).map((node) => node.outerHTML.slice(0, 120));
          });
          assert.equal(wide, null, `${path} is too wide on ${device}: ${wide}`);
          // Nobody should have to scroll sideways to read a record.
          const cut = await view.evaluate(() => [...document.querySelectorAll('.table-wrap')]
            .filter((node) => node.scrollWidth > node.clientWidth + 1)
            .map((node) => `${node.getAttribute('aria-label')} (${node.scrollWidth} of ${node.clientWidth})`));
          assert.deepEqual(cut, [], `${path} cuts a table on ${device}`);
          // A heading may take a second line, but only between words.
          const broken = await view.evaluate(() => [...document.querySelectorAll('.table thead th')].flatMap((cell) => {
            const node = cell.firstChild;
            return [...(node?.textContent ?? '').matchAll(/\S+/g)].filter(({ 0: word, index }) => {
              const range = document.createRange();
              range.setStart(node, index);
              range.setEnd(node, index + word.length);
              return new Set([...range.getClientRects()].map((box) => Math.round(box.top))).size > 1;
            }).map(([word]) => word);
          }));
          assert.deepEqual(broken, [], `${path} breaks a heading inside a word on ${device}`);
          if (SHOTS && ['desktop', 'ipad', 'mobile'].includes(device)) {
            await view.screenshot({ path: `${SHOTS}/${name}-${device}-${lang}-${theme}.png`, fullPage: true });
          }
        }
      }

      if (lang === 'ar') {
        // Unfinished translations show up as English sentences.
        const english = await view.locator('main').innerText();
        assert.doesNotMatch(english, /\b[a-z]+ [a-z]+ [a-z]+ [a-z]+\b/);
      }

      // The menu works on a phone, also from the keyboard.
      await view.setViewportSize(DEVICES.mobile);
      await view.click('.topbar__menu');
      await view.locator('[data-route=screening]').click();
      await view.waitForFunction(() => !document.querySelector('.is-nav-open'));
      await view.context().close();
    });
  }
}
});

test('no accessibility rule is broken', { skip: !process.env.AXE }, () => {
  assert.deepEqual([...accessibility], []);
});

test('the browser reported no script errors or blocked resources', () => {
  assert.deepEqual(problems, []);
});
