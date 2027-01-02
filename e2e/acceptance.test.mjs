// CCR acceptance tests: the web app in Chromium against the real API.
//
//   DATABASE_URL=postgresql+psycopg://…/ccr_e2e python e2e/server.py &
//   node --test e2e/acceptance.test.mjs
//
// The steps form one story and run in order. Set SCREENSHOTS to a folder to
// save an image of every page, size, language and theme.

import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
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
    if (key === 'other') {
      // The first password was not used in time, so CCR issues a new one.
      const expired = await dialog().getByTestId('temporary-password').textContent();
      await page.keyboard.press('Escape');
      await fetch(`${WEB}/test/expire-temporary-passwords`, { method: 'POST' });
      const late = await open();
      await signIn(late, { email: 'other@ccr-e2e.com', password: expired });
      await late.getByRole('alert').filter({ hasText: 'has expired' }).waitFor();
      await late.context().close();
      await page.getByRole('row').filter({ hasText: name }).getByRole('button', { name: 'New password' }).click();
      await fillDialog({ email: 'other@ccr-e2e.com' });
      await submitDialog();
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/banks-renewed.png`, fullPage: true });
    }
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
  await page.getByRole('row', { name: /COL-001.*No remarks/ }).waitFor();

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

step('a written goal becomes a checked plan with a memo that can be approved once', async () => {
  await go('mizan', 'Mizan');
  await page.getByRole('button', { name: 'Run the demo' }).click();
  await page.getByRole('heading', { level: 1, name: 'Demo' }).waitFor();
  const goal = page.getByLabel('Your goal, in your own words');
  await goal.fill('Something else');
  await page.getByRole('button', { name: 'Fill the form' }).click();
  await page.getByText('The goal is not clear.').waitFor();
  await goal.fill('Bring it down by half with the fewest customers');
  await page.getByRole('button', { name: 'Fill the form' }).click();
  await page.getByText('Check the form, then calculate.').waitFor();
  assert.equal(await page.getByLabel('Number', { exact: true }).inputValue(), '50');
  await page.getByRole('button', { name: 'Calculate the plan' }).click();
  await page.getByText('AED 12,892,000.00').first().waitFor();
  await page.getByRole('button', { name: 'Save and draft the memo' }).click();

  await page.getByRole('heading', { level: 1, name: 'Coverage plan' }).waitFor();
  const memo = page.getByLabel('Memo text');
  assert.match(await memo.inputValue(), /DEMO-010: AED 7,600,000\.00/);
  await memo.fill('Not saved yet');
  await page.getByRole('button', { name: /^Review the loan/ }).first().click();
  await dialog().getByLabel('Action').selectOption({ label: 'Accept the risk' });
  await dialog().getByRole('button', { name: 'Save the review' }).click();
  await dialog().getByText('Write why the risk is accepted.').waitFor();
  await dialog().getByLabel('Is there a policy in force that covers this hazard?').selectOption({ label: 'Yes' });
  await dialog().getByLabel('Note').fill('Insured in full <img src=x onerror=alert(1)>');
  await dialog().getByRole('button', { name: 'Save the review' }).click();
  await page.getByText('Insured in full <img').waitFor();
  assert.equal(await memo.inputValue(), 'Not saved yet');
  await page.getByRole('button', { name: 'Let Climate Guard AI write it' }).click();
  await dialog().getByRole('button', { name: 'Write a new memo' }).click();
  await page.waitForFunction(() => document.querySelector('textarea').value.includes('Start with DEMO-010'));
  await memo.fill(`${await memo.inputValue()}\nReviewed.`);
  await page.getByRole('button', { name: 'Approve the plan' }).click();
  await dialog().getByText('Loans without a chosen action: 1.').waitFor();
  await dialog().getByRole('button', { name: 'Approve the plan' }).click();
  await page.getByText('Approved', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('Memo text').count(), 0);
  assert.equal(await page.getByRole('button', { name: /^(Review the loan|Edit)/ }).count(), 0);
  await page.getByText('Accept the risk').waitFor();
  await page.getByText('Reviewed.').waitFor();
});

step('every record says what it needs next, and the AI explains it on request', async () => {
  const explained = page.locator('.brief__lead', { hasText: 'Begin at the top. <img src=x' });
  await go('collaterals', 'Collateral');
  await page.getByRole('link', { name: 'COL-001' }).first().click();
  await page.getByRole('heading', { name: 'Next steps' }).waitFor();
  await page.getByRole('button', { name: 'Explain with Climate Guard AI' }).click();
  await explained.waitFor();
  assert.equal(await explained.locator('img').count(), 0);

  await go('audit', 'Audit log');
  await page.getByRole('heading', { name: 'The last 7 days' }).waitFor();
  await page.getByRole('button', { name: 'Summarize the week with Climate Guard AI' }).click();
  await explained.waitFor();
  assert.doesNotMatch(await explained.innerText(), /PERSON_/);

  await go('loans', 'Loans');
  await page.getByRole('link', { name: 'LN-001' }).first().click();
  await page.getByRole('heading', { name: 'Next steps' }).waitFor();

  await go('collaterals/import', 'Import collateral');
  await page.setInputFiles('input[type=file]', {
    name: 'problems.csv', mimeType: 'text/csv',
    buffer: Buffer.from('external_ref,property_type,region,latitude,longitude,is_synthetic\nBAD-1,villa,Dubai,999,55.2,true\nBAD-2,villa,Dubai,,,true\n'),
  });
  await page.getByRole('button', { name: 'How do I fix these problems?' }).click();
  await explained.waitFor();
});

step('the daily brief says what to do, and a task can be put aside and brought back', async () => {
  await go('overview', 'Overview');
  const brief = page.locator('.brief');
  await brief.getByText('Start with the first task. <img src=x').waitFor();
  assert.equal(await brief.locator('img').count(), 0);
  const task = brief.locator('.brief__task').filter({ hasText: 'Locations that do not match the written emirate' });
  await task.getByRole('button', { name: /^Later/ }).click();
  await brief.getByText('Put aside for now (1)').click();
  assert.equal(await task.count(), 0);
  await brief.getByRole('button', { name: /^Show/ }).click();
  await task.getByRole('link', { name: 'Check the locations' }).click();
  await page.getByRole('heading', { level: 1, name: 'Climate exposure' }).waitFor();
});

step('Mizan leaves out what it cannot calculate and explains every number', async () => {
  await go('mizan', 'Mizan');
  const zones = ['P-1,villa,Dubai,3000000,2026-09-01,2400000,AED,3', 'P-2,villa,Dubai,3000000,2026-09-01,2400000,AED,'];
  await page.getByLabel('Collateral data').selectOption('file');
  await page.setInputFiles('#ccr-mizan-collateral', {
    name: 'collateral.csv', mimeType: 'text/csv',
    buffer: Buffer.from(['reference,property_type,emirate,property_value,valuation_date,loan_amount,currency,storm_surge_zone', ...zones].join('\n')),
  });
  const kind = page.getByLabel('Is the data real or for a demo?');
  await kind.selectOption('real');
  await page.getByRole('button', { name: 'Check the data' }).click();
  await page.getByText('Demo rates are not used with real data.').waitFor();
  await page.setInputFiles('#ccr-mizan-rates', {
    name: 'rates.csv', mimeType: 'text/csv', buffer: Buffer.from('hazard,zone,property_type,shock_pct\nstorm surge,3,villa,33\n'),
  });
  await page.getByRole('button', { name: 'Check the data' }).click();
  await page.getByText('1 of 2 properties will be calculated.').waitFor();
  await page.getByRole('cell', { name: 'No flood zone.' }).first().waitFor();
  await page.getByLabel('Name of the test').fill('Q4');
  await page.getByRole('button', { name: 'Calculate and save' }).click();

  await page.getByRole('heading', { level: 1, name: 'Q4' }).waitFor();
  await page.locator('.stat').getByText('AED 990,000.00').waitFor();
  await page.locator('.stat').getByText('AED 390,000.00').first().waitFor();
  assert.equal(await page.getByText('not official').count(), 0);
  await page.getByRole('button', { name: 'How was P-1 calculated?' }).click();
  await dialog().getByText('from the bank’s rates file').waitFor();
  await page.keyboard.press('Escape');
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download Excel' }).click()]);
  assert.match(file.suggestedFilename(), /^mizan-.*\.xlsx$/);

  await go('mizan', 'Mizan');
  await page.getByRole('button', { name: 'Run the demo' }).click();
  await page.getByText('not official').waitFor();
  await page.getByText('Unchanged', { exact: true }).waitFor();

  // One loan on two properties is one line, with the whole amount.
  await page.getByLabel('View').selectOption('uncovered');
  const loan = page.getByRole('row').filter({ hasText: 'LN-23' });
  await loan.getByText('DEMO-023, DEMO-024').waitFor();
  await loan.getByText('AED 767,200.00').waitFor();
  assert.equal(await loan.count(), 1);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/mizan-loans.png`, fullPage: true });
  await page.getByLabel('View').selectOption('calculated');
  await page.getByRole('button', { name: 'How was DEMO-023 calculated?' }).click();
  await dialog().getByText('LN-23').waitFor();
  await page.keyboard.press('Escape');
});

step('Arabic reads before and after in the right order', async () => {
  const view = await open({ lang: 'ar' });
  await signIn(view, accounts.analyst);
  await view.waitForSelector('.stat');
  await view.goto(`${WEB}/#/mizan`);
  await view.getByRole('link', { name: 'Demo', exact: true }).first().click();
  await view.getByRole('button', { name: 'كيف حُسب DEMO-022؟' }).click();
  const cell = view.locator('dialog[open] tbody tr').last().locator('td').nth(1);
  // Where each number is drawn. In Arabic, the first one is on the right.
  const [before, after] = await cell.evaluate((node) => {
    const text = document.createTreeWalker(node, NodeFilter.SHOW_TEXT).nextNode();
    return ['68.28', '124.14'].map((value) => {
      const range = document.createRange();
      range.setStart(text, text.data.indexOf(value));
      range.setEnd(text, text.data.indexOf(value) + value.length);
      return range.getBoundingClientRect().left;
    });
  });
  assert.ok(before > after, 'the value before the shock comes first');
  if (SHOTS) await view.screenshot({ path: `${SHOTS}/mizan-explained-ar.png` });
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
  // The bank sees that CCR created it, but not who works at CCR.
  await page.getByLabel('Action').selectOption('organization.created');
  await page.getByRole('cell', { name: 'CCR platform administrator' }).waitFor();
  assert.equal(await page.getByText('Platform Operator').count(), 0);
  await page.getByLabel('Action').selectOption('collateral.updated');
  await page.getByRole('button', { name: 'View details' }).first().click();
  await dialog().getByText('Deira').waitFor();
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('button', { name: 'Download CSV' }).count(), 0);
  await signOut();

  await signIn(page, accounts.admin);
  await page.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  await go('audit', 'Audit log');
  await page.getByLabel('Action').selectOption('collateral.updated');
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download CSV' }).click()]);
  const lines = readFileSync(await file.path(), 'utf8').trim().split('\r\n');
  assert.equal(file.suggestedFilename(), 'ccr-audit-log.csv');
  assert.ok(lines.length > 1 && lines.slice(1).every((line) => line.includes('collateral.updated')));
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/audit-download.png`, fullPage: true });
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

step('signing out ends the session on the server too', async () => {
  const user = await open();
  await signIn(user, accounts.analyst);
  await user.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  const { token } = await user.evaluate(() => JSON.parse(Object.values(sessionStorage)[0]));
  const ended = user.waitForResponse((response) => response.url().endsWith('/auth/logout') && response.request().method() === 'POST');
  await user.click('.account summary');
  await user.getByRole('button', { name: 'Sign out' }).click();
  await user.waitForSelector('input[name=email]');
  assert.equal((await ended).status(), 204);
  assert.equal(await user.getByText('Your session has ended').count(), 0);
  const answer = await fetch('http://localhost:8700/api/v1/auth/me', { headers: { Authorization: `Bearer ${token}` } });
  assert.equal(answer.status, 401);
  await user.context().close();
});

step('the web app does not open inside another website', async () => {
  const user = await open();
  await user.route('**/trap', (route) => route.fulfill({ contentType: 'text/html', body: '<iframe src="/"></iframe>' }));
  await user.goto(`${WEB}/trap`);
  const frame = user.frameLocator('iframe');
  await frame.getByText('cannot be opened inside another page').waitFor();
  assert.equal(await frame.locator('input').count(), 0);
  await user.context().close();
});

/** The code that an authenticator app shows, by the same public standard. */
function phoneCode(secret, steps = 0) {
  const bits = [...secret].map((letter) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(letter).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map((byte) => parseInt(byte, 2)));
  const time = Buffer.alloc(8);
  time.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + steps));
  const digest = createHmac('sha1', key).update(time).digest();
  const number = digest.readUInt32BE(digest[19] & 15) & 0x7fffffff;
  return String(number % 1e6).padStart(6, '0');
}

step('a page that was open when two-step sign-in became required asks for it', async () => {
  const other = await open();
  await signIn(other, accounts.other);
  await other.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
  await fetch(`${WEB}/test/two-step/on`, { method: 'POST' });
  try {
    await other.goto(`${WEB}/#/loans`);
    await other.getByRole('heading', { name: 'Two-step sign-in' }).waitFor({ timeout: 5000 });
    assert.equal(await other.locator('.nav').count(), 0);
  } finally {
    await fetch(`${WEB}/test/two-step/off`, { method: 'POST' });
  }
  await other.context().close();
});

step('an administrator signs in with a code from the phone', async () => {
  await fetch(`${WEB}/test/two-step/on`, { method: 'POST' });
  try {
    const other = await open({ viewport: { width: 820, height: 1180 } });
    const shot = async (name) => { if (SHOTS) await other.screenshot({ path: `${SHOTS}/two-step-${name}.png`, fullPage: true }); };
    const submit = () => other.click('button[type=submit]');
    await signIn(other, accounts.other);
    await other.getByRole('heading', { name: 'Two-step sign-in' }).waitFor();
    assert.equal(await other.locator('.nav').count(), 0);
    await shot('password');
    await other.fill('input[name=password]', accounts.other.password);
    await submit();

    const secret = await other.getByTestId('two-step-secret').textContent();
    // The picture must really load under the content security policy.
    assert.equal(await other.locator('.two-step__qr').evaluate((image) => image.decode().then(() => image.naturalWidth > 0)), true);
    await shot('phone');
    await other.fill('input[name=code]', '000000x');
    await submit();
    await other.getByRole('alert').filter({ hasText: 'incorrect' }).waitFor();
    await other.fill('input[name=code]', phoneCode(secret));
    await submit();
    await other.getByTestId('recovery-codes').waitFor();
    const codes = await other.getByTestId('recovery-codes').locator('li').allTextContents();
    assert.equal(codes.length, 10);
    await shot('recovery');
    await other.getByRole('button', { name: 'I saved them' }).click();
    await other.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();

    const leave = async () => {
      await other.click('.account summary');
      await other.getByRole('button', { name: 'Sign out' }).click();
      await other.waitForSelector('input[name=email]');
    };
    // The password alone does not open the account. A used code does not either.
    const withCode = async (code) => {
      await signIn(other, accounts.other);
      await other.getByRole('heading', { name: 'Verification code' }).waitFor();
      await other.fill('input[name=code]', code);
      await submit();
    };
    await leave();
    await withCode(phoneCode(secret, -1));
    await other.getByRole('alert').filter({ hasText: 'already used' }).waitFor();
    await shot('code');
    await other.fill('input[name=code]', phoneCode(secret, 1));
    await submit();
    await other.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();

    await other.goto(`${WEB}/#/users`);
    await other.getByText('Required for administrators only').waitFor();
    await other.getByRole('button', { name: 'Require it for everyone' }).click();
    await other.locator('dialog[open]').getByRole('button', { name: 'Change policy' }).click();
    await other.getByText('Required for all users.').waitFor();
    await shot('users');

    // A lost phone: a recovery code opens the account, and a new phone is set up.
    await leave();
    await withCode(codes[0]);
    await other.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();
    await other.click('.account summary');
    await other.getByRole('button', { name: 'Two-step sign-in' }).click();
    await other.getByText('Recovery codes left: 9').waitFor();
    await shot('manage');
    await other.fill('input[name=password]', accounts.other.password);
    await other.fill('input[name=code]', codes[1]);
    await submit();
    await other.getByRole('button', { name: 'Continue' }).waitFor();
    await other.context().close();

    const arabic = await open({ lang: 'ar', theme: 'dark', viewport: { width: 390, height: 844 } });
    await signIn(arabic, accounts.other);
    await arabic.getByRole('heading', { name: 'التحقق بخطوتين' }).waitFor();
    await arabic.fill('input[name=password]', accounts.other.password);
    await arabic.getByRole('button', { name: 'متابعة' }).click();
    await arabic.getByTestId('two-step-secret').waitFor();
    assert.equal(await arabic.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    if (SHOTS) await arabic.screenshot({ path: `${SHOTS}/two-step-ar.png`, fullPage: true });
    await arabic.context().close();
  } finally {
    await fetch(`${WEB}/test/two-step/off`, { method: 'POST' });
  }
});

// It signs out at the end, which ends every session of the account. So it uses
// another account than the main page.
step('a server that is still starting does not end the session', async () => {
  const user = await open();
  await signIn(user, accounts.analyst);
  await user.getByRole('heading', { level: 1, name: 'Overview' }).waitFor();

  // The server answers 502 twice, then works again. The page waits for it.
  let refused = 0;
  await user.route('**/auth/me', (route) => (refused < 2
    ? (refused += 1, route.fulfill({ status: 502, headers: { 'access-control-allow-origin': '*' }, body: 'starting' }))
    : route.continue()));
  await user.reload();
  await user.getByText('not answering yet').waitFor();
  await user.getByRole('heading', { level: 1, name: 'Overview' }).waitFor({ timeout: 15000 });
  assert.equal(refused, 2);

  // A lost connection looks the same, and does not end the session either.
  await user.unroute('**/auth/me');
  await user.route('**/auth/me', (route) => route.abort());
  await user.reload();
  await user.getByText('not answering yet').waitFor();
  await user.unroute('**/auth/me');
  await user.getByRole('button', { name: 'Try now' }).click();
  await user.getByRole('heading', { level: 1, name: 'Overview' }).waitFor({ timeout: 3000 });

  // Somebody who does not want to wait can sign out.
  await user.route('**/auth/me', (route) => route.abort());
  await user.reload();
  await user.getByRole('button', { name: 'Sign out' }).click();
  await user.waitForSelector('input[name=email]');
  assert.equal(await user.evaluate(() => sessionStorage.length), 0);
  await user.context().close();
});

step('a busy server is asked again, but a change is never sent twice', async () => {
  const view = await open();
  await signIn(view, accounts.admin);
  await view.waitForSelector('.stat');
  let reads = 0;
  const busy = (route) => route.fulfill({
    status: 503,
    headers: { 'Access-Control-Allow-Origin': WEB, 'Access-Control-Expose-Headers': 'Retry-After', 'Retry-After': '1' },
    json: { detail: 'The server is busy. Try again in a few seconds.' },
  });
  await view.route('**/loans?**', (route) => {
    reads += 1;
    return reads === 1 ? busy(route) : route.continue();
  });
  await view.goto(`${WEB}/#/loans`);
  await view.getByRole('link', { name: 'LN-001' }).first().waitFor();
  assert.equal(reads, 2);

  let changes = 0;
  await view.route('**/climate-screening-runs', (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    changes += 1;
    return busy(route);
  });
  const result = await view.evaluate(async () => {
    const { request } = await import('/js/api/client.js');
    return request('climate-screening-runs', { method: 'POST', json: {} }).catch((error) => error.status);
  });
  assert.equal(result, 503);
  assert.equal(changes, 1);
  await view.context().close();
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

step('a map that is closed as soon as it opens leaves no error behind', async () => {
  const errors = [];
  const listen = (error) => errors.push(error.message);
  page.on('pageerror', listen);
  const left = await page.evaluate(async () => {
    const { mountCollateralMap } = await import('/js/maps/satellite-map.js');
    const frame = () => new Promise((resolve) => { requestAnimationFrame(resolve); });
    const box = document.createElement('div');
    box.style.height = '300px';
    document.body.append(box);
    const items = [1, 2, 3].map((n) => ({ external_reference: `MAP-${n}`, latitude: 25 + n / 10, longitude: 55 + n / 10, hazards: [] }));
    const close = mountCollateralMap(box, items, 'en');
    close();
    close();
    for (let i = 0; i < 5; i += 1) await frame();
    const panes = box.querySelectorAll('.leaflet-pane').length;
    box.remove();
    return panes;
  });
  page.off('pageerror', listen);
  assert.deepEqual(errors, []);
  assert.equal(left, 0);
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
  await view.context().close();
});

step('a coastal level is for the place, and every level says what it covers', async () => {
  const view = await open();
  await signIn(view, accounts.admin);
  await view.waitForSelector('.stat');
  const places = [
    ['COAST-DEEP', '25.1950', '55.2320', 'Very high', 'Water 1.7 m deep'],
    ['COAST-DRY', '25.1972', '55.2744', 'Low', 'Water does not reach this point'],
    // Land built after the survey: the level of the emirate stays.
    ['COAST-PALM', '25.1124', '55.1390', 'Low', null],
  ];
  for (const [reference, latitude, longitude, level, text] of places) {
    await view.goto(`${WEB}/#/collaterals`);
    await view.getByRole('button', { name: 'Add collateral' }).click();
    const values = { external_ref: reference, property_type: 'villa', city: 'Dubai', region: 'Dubai', latitude, longitude };
    for (const [name, value] of Object.entries(values)) await view.locator(`dialog[open] [name="${name}"]`).fill(value);
    await view.locator('dialog[open] button[type=submit]').click();
    await view.getByRole('heading', { level: 1, name: reference }).waitFor();
    await view.getByRole('button', { name: 'Run climate screening' }).click();
    const latest = view.locator('.card').filter({ has: view.getByRole('heading', { name: 'Latest climate screening' }) });
    const coastal = latest.locator('.hazards li').filter({ hasText: 'Coastal' });
    await coastal.getByText(level, { exact: true }).waitFor();
    if (text) {
      await coastal.getByText(text).waitFor();
      await coastal.getByText('about 90 m around the coordinates').waitFor();
      accounts.coastRecord = new URL(view.url()).hash;
    } else {
      await coastal.getByText('whole emirate of Dubai').waitFor();
    }
    const flood = latest.locator('.hazards li').filter({ hasText: 'Flooding' });
    await flood.getByText('Moderate', { exact: true }).waitFor();
    await flood.getByText('whole emirate of Dubai, not for this property. ThinkHazard! data published in 2020').waitFor();
    if (SHOTS) await view.screenshot({ path: `${SHOTS}/${reference.toLowerCase()}.png`, fullPage: true });
  }
  await view.context().close();
});

step('an analyst adds many loans from one file and sees every problem first', async () => {
  const view = await open();
  await signIn(view, accounts.analyst);
  await view.waitForSelector('.stat');
  await view.goto(`${WEB}/#/loans`);
  await view.getByRole('link', { name: 'Add from a file' }).click();
  await view.getByRole('heading', { level: 1, name: 'Add loans from a file' }).waitFor();
  const [template] = await Promise.all([
    view.waitForEvent('download'),
    view.getByRole('button', { name: 'Download template' }).click(),
  ]);
  assert.equal(template.suggestedFilename(), 'ccr-loans-template.csv');

  const rows = [
    'رقم القرض,Ceiling,الرصيد القائم,العملة,تاريخ المنح,الحالة,مرجع الضمان',
    'FILE-1,"1,000,000","750,000.50",AED,31/01/2024,نشط,COL-001',
    'FILE-2,500000,400000,AED,2024-02-01,,',
    'FILE-3,100,900,AED,2024-02-01,,',
    'FILE-4,100,90,AED,2024-02-01,,NO-SUCH',
  ];
  const upload = { name: 'loans.csv', mimeType: 'text/csv', buffer: Buffer.from(rows.join('\n')) };
  await view.setInputFiles('#ccr-loan-file', upload);
  await view.getByText('Say whether the data is real or for a demo.').waitFor();
  await view.getByLabel('Is the data in this file real or for a demo?').selectOption('demo');
  await view.getByText('Some columns were not recognized').waitFor();
  await view.getByRole('button', { name: 'Confirm the columns' }).click();
  await view.getByText('Choose the column for: Original amount.').waitFor();
  await view.getByLabel('Original amount').selectOption('Ceiling');
  await view.getByRole('button', { name: 'Confirm the columns' }).click();
  await view.getByText('Loans ready to add: 2 of 4. Rows with errors that will not be added: 2. Nothing is saved yet.').waitFor();
  await view.getByText('The outstanding balance is higher than the original amount.').waitFor();
  await view.getByText('No active collateral has this reference.').waitFor();
  await view.getByRole('cell', { name: 'AED 1,150,000.50' }).waitFor();
  for (const size of [{ width: 820, height: 1180 }, { width: 320, height: 640 }]) {
    await view.setViewportSize(size);
    const cut = await view.evaluate(() => [document.documentElement, ...document.querySelectorAll('.table-wrap')].some((node) => node.scrollWidth > node.clientWidth + 1));
    assert.equal(cut, false, `the check is too wide at ${size.width}`);
  }
  await view.getByRole('button', { name: 'Add the loans (2)' }).click();
  await view.getByText('Loans added: 2 of 4. Linked to their collateral: 1.').waitFor();
  await view.getByRole('link', { name: 'View the loans' }).click();
  await view.getByRole('link', { name: 'FILE-1' }).click();
  await view.getByRole('link', { name: 'COL-001' }).waitFor();

  await view.goto(`${WEB}/#/loans/import`);
  await view.getByLabel('Is the data in this file real or for a demo?').selectOption('demo');
  await view.setInputFiles('#ccr-loan-file', { ...upload, buffer: Buffer.from(rows.join('\n').replace('Ceiling', 'المبلغ الأصلي')) });
  await view.getByText('This loan is already recorded.').first().waitFor();
  assert.equal(await view.getByRole('button', { name: 'Add the loans (0)' }).isDisabled(), true);
  await view.context().close();
});

step('Mizan runs on the collateral and loans that are already recorded', async () => {
  const view = await open({ viewport: { width: 820, height: 1180 } });
  await signIn(view, accounts.analyst);
  await view.waitForSelector('.stat');
  const upload = (text) => ({ name: 'bank.csv', mimeType: 'text/csv', buffer: Buffer.from(text) });
  const saveCollateral = async (text, ready) => {
    await view.goto(`${WEB}/#/collaterals/import`);
    await view.setInputFiles('#ccr-import-file', upload(text));
    await view.getByLabel('Is the data in this file real or for a demo?').selectOption('demo');
    await view.getByRole('button', { name: 'Confirm and continue' }).click();
    await ready();
    await view.getByRole('button', { name: /^Import \d rows/ }).click();
    await view.getByText(/^Imported/).waitFor();
  };
  await saveCollateral([
    'property reference,property type,country,emirate,latitude,longitude,property value,valuation date,currency,storm surge zone',
    'MZ-1,villa,UAE,Dubai,25.2,55.27,"3,000,000",2026-09-01,AED,3',
    'MZ-2,villa,UAE,Dubai,25.2,55.27,abc,2026-09-01,AED,9',
  ].join('\n'), async () => {
    await view.getByText('1 of them are imported without the property value.').waitFor();
    await view.getByText('The flood zone is not a number from 1 to 5').waitFor();
  });
  await view.goto(`${WEB}/#/loans/import`);
  await view.setInputFiles('#ccr-loan-file', upload([
    'loan reference,original amount,outstanding balance,currency,origination date,collateral reference',
    'MZ-L1,3000000,2400000,AED,2024-02-01,MZ-1', 'MZ-L2,3000000,2400000,AED,2024-02-01,MZ-2',
  ].join('\n')));
  await view.getByLabel('Is the data in this file real or for a demo?').selectOption('demo');
  await view.getByRole('button', { name: 'Add the loans (2)' }).click();
  await view.getByText('Linked to their collateral: 2.').waitFor();

  const check = async () => {
    await view.goto(`${WEB}/#/mizan`);
    assert.equal(await view.getByLabel('Collateral file').isVisible(), false);
    await view.getByLabel('Is the data real or for a demo?').selectOption('demo');
    await view.getByRole('button', { name: 'Check the data' }).click();
  };
  await check();
  await view.getByText(/^1 of \d+ properties will be calculated/).waitFor();
  await view.getByText('Complete what is missing on the property’s page').waitFor();
  await view.getByRole('cell', { name: 'No open loan is linked to the property.' }).first().waitFor();

  // What was missing is added by hand, once, on the page of the property.
  await view.goto(`${WEB}/#/collaterals`);
  await view.fill('input[type=search]', 'MZ-2');
  await view.getByRole('link', { name: 'MZ-2' }).click();
  await view.getByRole('button', { name: 'Edit' }).click();
  await view.locator('dialog[open] [name=storm_surge_zone]').selectOption('1');
  await view.locator('dialog[open] .btn--primary').click();
  await view.locator('dialog[open]').waitFor({ state: 'detached' });
  await view.getByRole('button', { name: 'Add valuation' }).click();
  await view.locator('dialog[open] [name=value_amount]').fill('5000000');
  await view.locator('dialog[open] [name=valuation_date]').fill('2026-10-01');
  await view.locator('dialog[open] .btn--primary').click();
  await view.locator('dialog[open]').waitFor({ state: 'detached' });

  await check();
  await view.getByText(/^2 of \d+ properties will be calculated/).waitFor();
  if (SHOTS) await view.screenshot({ path: `${SHOTS}/mizan-records.png`, fullPage: true });
  await view.getByLabel('Name of the test').fill('From the records');
  await view.getByRole('button', { name: 'Calculate and save' }).click();
  await view.getByRole('heading', { level: 1, name: 'From the records' }).waitFor();
  await view.getByText('The records in CCR').waitFor();
  await view.locator('.stat').getByText('AED 390,000.00').first().waitFor();
  await view.getByRole('button', { name: 'How was MZ-1 calculated?' }).click();
  await view.locator('dialog[open]').getByText('Recorded in CCR').first().waitFor();
  await view.context().close();
});

step('without an AI key, the coverage plan shows only the form', async () => {
  const view = await open();
  await view.route(/\/mizan-tests\/[0-9a-f-]{36}$/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), can_read_goal: false } });
  });
  await signIn(view, accounts.analyst);
  await view.waitForSelector('.stat');
  await view.goto(`${WEB}/#/mizan`);
  await view.getByRole('link', { name: 'Demo', exact: true }).first().click();
  await view.getByRole('button', { name: 'Calculate the plan' }).waitFor();
  assert.equal(await view.getByRole('button', { name: 'Fill the form' }).count(), 0);
  assert.equal(await view.getByLabel('Your goal, in your own words').count(), 0);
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
      await view.goto(`${WEB}/#/mizan`);
      const test = (await view.getByRole('link', { name: 'Demo', exact: true }).first().getAttribute('href')).slice(2);
      // A draft in the language of the page, so that the memo can be edited.
      await view.goto(`${WEB}/#/${test}`);
      await view.locator('#ccr-plan-value').fill('50');
      await view.locator('.btn', { hasText: lang === 'ar' ? 'احسب الخطة' : 'Calculate the plan' }).click();
      await view.locator('.btn', { hasText: lang === 'ar' ? 'احفظ وجهّز المذكرة' : 'Save and draft the memo' }).click();
      await view.waitForURL(/\/plan\//);
      await view.locator('.review .btn').first().click();
      await view.locator('dialog select[name="action"]').selectOption('check_insurance');
      await view.locator('dialog .btn--primary').click();
      await view.locator('.review strong').waitFor();
      const planPath = new URL(view.url()).hash.slice(2);
      const pages = ['overview', 'collaterals', record, accounts.coastRecord.slice(2), 'collaterals/import', 'loans', 'loans/import', loan, 'screening', 'exposure', 'mizan', test, planPath, 'audit', 'users'];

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
        const name = path === planPath ? 'plan' : path.replace(/\/.*-.*/, '-detail').replace('/', '-');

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
